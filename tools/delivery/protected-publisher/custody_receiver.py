"""One Foo-local enrolled publisher fence and original-effect journal.

This is a credential-side library, not an authorization transport. A trusted
process must bind the authenticated caller to Token. No scheduling happens here.
"""
from bisect import bisect_right
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import time


@dataclass(frozen=True)
class Token:
    epoch: int
    actor: str


class CustodyError(RuntimeError):
    pass


_OPENED_PR_APPEND_FAMILY = "github-opened-pr-append-"
OPENED_PR_APPEND_OPERATION = _OPENED_PR_APPEND_FAMILY + "v1"


def operation_key(parts):
    if not isinstance(parts, tuple) or not parts or not all(
        type(item) is str and item and "\x00" not in item for item in parts
    ):
        raise ValueError("invalid original operation identity")
    serial = json.dumps(parts, ensure_ascii=True, separators=(",", ":"))
    if len(serial) > 8192:
        raise ValueError("original operation identity is too large")
    return serial


class Authority:
    """Stable kernel lock serializes lease changes and bounded external egress."""
    def __init__(self, receipt_dir, *, clock=time.monotonic, boot_id=None):
        self.root = Path(receipt_dir)
        self.clock = clock
        self.boot_id = boot_id or Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if not self.root.is_absolute() or not self.boot_id:
            raise ValueError("receipt directory and boot identity required")
        self._private(self.root, directory=True)
        self.lock = self.root / "custody.lock"
        self.db_path = self.root / "custody.sqlite"
        fd = self._open(self.db_path)
        os.close(fd)
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS lease(slot INTEGER PRIMARY KEY CHECK(slot=1),
                    epoch INTEGER NOT NULL, actor TEXT, boot TEXT, expires REAL NOT NULL);
                INSERT OR IGNORE INTO lease VALUES(1,0,NULL,NULL,0);
                CREATE TABLE IF NOT EXISTS recovery_cursor(lane TEXT PRIMARY KEY, last TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS intent(op TEXT PRIMARY KEY,
                    phase TEXT NOT NULL CHECK(phase IN ('unsent','sending','settled')),
                    sender_epoch INTEGER, receipt TEXT);
            """)

    @staticmethod
    def _private(path, *, directory=False):
        item = path.stat(follow_symlinks=False)
        expected = stat.S_ISDIR if directory else stat.S_ISREG
        if item.st_uid != os.geteuid() or not expected(item.st_mode) or item.st_mode & 0o077:
            raise CustodyError("publisher custody is not private")
        if not directory and item.st_nlink != 1:
            raise CustodyError("publisher custody has multiple filesystem links")

    @staticmethod
    def _open(path):
        fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDWR, 0o600)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            os.close(fd)
            raise CustodyError("publisher custody file is not private")
        return fd

    @contextmanager
    def transaction(self):
        # Remain locked over send/readback; it is never acceptable for an
        # elected successor to race this single credential-owning egress.
        fd = self._open(self.lock)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self._private(self.db_path)
            db = sqlite3.connect(self.db_path, timeout=5)
            try:
                db.execute("PRAGMA synchronous=FULL")
                with db:
                    yield db
            finally:
                db.close()
        finally:
            os.close(fd)

    def _present(self, db, token):
        row = db.execute("SELECT epoch,actor,boot,expires FROM lease WHERE slot=1").fetchone()
        return (isinstance(token, Token) and row[:3] == (token.epoch, token.actor, self.boot_id)
                and self.clock() < row[3])

    @staticmethod
    def _parameters(actor, duration):
        if not re.fullmatch(r"[A-Za-z0-9_.:@/-]{1,120}", actor or ""):
            raise ValueError("invalid elected identity")
        if type(duration) not in (float, int) or not math.isfinite(duration) or duration <= 0:
            raise ValueError("invalid owner lease duration")

    def acquire(self, actor, *, eligible, ttl_seconds):
        self._parameters(actor, ttl_seconds)
        if eligible is not True:
            return None
        with self.transaction() as db:
            now = self.clock()
            row = db.execute("SELECT epoch,boot,expires FROM lease WHERE slot=1").fetchone()
            if row[1] == self.boot_id and now < row[2]:
                return None
            epoch = row[0] + 1
            db.execute("UPDATE lease SET epoch=?,actor=?,boot=?,expires=? WHERE slot=1",
                       (epoch, actor, self.boot_id, now + ttl_seconds))
            return Token(epoch, actor)

    def renew(self, token, *, eligible, ttl_seconds):
        if not isinstance(token, Token) or eligible is not True:
            return False
        self._parameters(token.actor, ttl_seconds)
        with self.transaction() as db:
            if not self._present(db, token):
                return False
            db.execute("UPDATE lease SET expires=? WHERE slot=1",
                       (self.clock() + ttl_seconds,))
            return True

    def release(self, token):
        with self.transaction() as db:
            if not self._present(db, token):
                return False
            db.execute("UPDATE lease SET expires=0 WHERE slot=1")
            return True

    def current(self, token):
        with self.transaction() as db:
            return self._present(db, token)

    @contextmanager
    def egress(self, token, *, authorize=None):
        with self.transaction() as db:
            if not self._present(db, token):
                raise CustodyError("stale owner epoch")
            if authorize is not None:
                authorize()
            if not self._present(db, token):
                raise CustodyError("owner expired before actuation")
            yield db

    @contextmanager
    def enrolled_effect(self, actor, *, ttl_seconds, authorize=None):
        """Elect the current trusted systemd invocation for one protected effect.

        Only an enrolled credential-side process may call this method. Do not
        pass a caller-supplied identity or expose this method over an untrusted
        service. A crash retains any previous sending intent and current lease.
        """
        self._parameters(actor, ttl_seconds)
        with self.transaction() as db:
            now = self.clock()
            old = db.execute("SELECT epoch,boot,expires FROM lease WHERE slot=1").fetchone()
            if old[1] == self.boot_id and now < old[2]:
                raise CustodyError("existing owner lease still current")
            token = Token(old[0] + 1, actor)
            db.execute("UPDATE lease SET epoch=?,actor=?,boot=?,expires=? WHERE slot=1",
                       (token.epoch, actor, self.boot_id, now + ttl_seconds))
            db.commit()  # No crash or exception can roll back a used epoch.
            try:
                if authorize is not None:
                    authorize()
                if not self._present(db, token):
                    raise CustodyError("owner expired before actuation")
                yield db, token
            finally:
                # A committed sending phase survives even if transport raises.
                db.execute("UPDATE lease SET expires=0 WHERE slot=1 AND epoch=? AND actor=?",
                           (token.epoch, token.actor))
                db.commit()


class Receiver:
    def __init__(self, authority, token):
        self.authority, self.token = authority, token

    @contextmanager
    def _guard(self, authorize=None):
        with self.authority.egress(self.token, authorize=authorize) as db:
            yield db, self.token

    @contextmanager
    def egress(self, *, authorize=None):
        with self._guard(authorize):
            yield

    def inspect(self, key):
        with self._guard() as (db, _):
            row = db.execute("SELECT phase FROM intent WHERE op=?", (operation_key(key),)).fetchone()
            return row[0] if row else None

    def reserve(self, key):
        with self._guard() as (db, _):
            return db.execute("INSERT OR IGNORE INTO intent VALUES (?,'unsent',NULL,NULL)",
                              (operation_key(key),)).rowcount == 1

    @staticmethod
    def _verified_receipt(encoded, evidence):
        return json.dumps({"operation":encoded,"evidence":evidence},
                          ensure_ascii=True,separators=(",",":"))

    @classmethod
    def _retained_receipt(cls, encoded, receipt):
        return receipt in (encoded, cls._verified_receipt(encoded,"observed"),
                           cls._verified_receipt(encoded,"acknowledged"))

    @classmethod
    def _observe(cls, db, key, encoded, verify):
        if verify is None:
            return None
        result = verify(key)
        if result == key:
            receipt = encoded  # Existing fixtures preserve their prior tagless record.
        elif result == (key,"observed"):
            receipt = cls._verified_receipt(encoded,"observed")
        elif result == (key,"acknowledged"):
            receipt = cls._verified_receipt(encoded,"acknowledged")
        else:
            return None
        db.execute("UPDATE intent SET phase='settled',receipt=? WHERE op=? AND phase='sending'",
                   (receipt, encoded))
        return key

    def reconcile(self, key, verify, *, authorize=None):
        encoded = operation_key(key)
        with self._guard(authorize) as (db, _):
            row = db.execute("SELECT phase,receipt FROM intent WHERE op=?", (encoded,)).fetchone()
            if not row or row[0] == "unsent":
                return None
            if row[0] == "settled":
                if not self._retained_receipt(encoded,row[1]):
                    raise CustodyError("original receipt changed")
                return key
            return self._observe(db, key, encoded, verify)

    @staticmethod
    def _require_no_conflicting_send(db, encoded, conflicts_with):
        # Check and reserve under the same custody lock. An external snapshot
        # cannot establish that another writer has not entered sending since.
        if encoded is None:
            rows = db.execute("SELECT op FROM intent WHERE phase='sending'")
        else:
            rows = db.execute("SELECT op FROM intent WHERE phase='sending' AND op!=?", (encoded,))
        for serialized, in rows:
            try:
                parts = json.loads(serialized)
                if type(parts) is not list or operation_key(tuple(parts)) != serialized:
                    raise ValueError("pending operation identity changed")
            except (TypeError, ValueError) as error:
                raise CustodyError("invalid pending original operation identity") from error
            try:
                disjoint = conflicts_with(tuple(parts))
            except Exception as error:
                raise CustodyError("pending original operation cannot be classified") from error
            if disjoint is not False:
                raise CustodyError("conflicting original operation remains uncertain")

    @contextmanager
    def readonly_preflight(self, *, authorize=None, conflicts_with):
        """Hold custody while qualifying a prospective effect without recording one.

        ``conflicts_with`` must return ``False`` only for a proved-disjoint
        operation.  Unknown or malformed pending records therefore hold the
        preflight instead of becoming implicit authorization to proceed.
        """
        if not callable(conflicts_with):
            raise ValueError("conflict predicate required")
        with self._guard(authorize) as (db, token):
            self._require_no_conflicting_send(db, None, conflicts_with)
            def require_current():
                if not self.authority._present(db, token):
                    raise CustodyError("owner expired during read-only qualification")
            yield require_current

    def perform(self, key, send, *, verify=None, authorize=None, conflicts_with=None, before_send=None):
        encoded = operation_key(key)
        with self._guard(authorize) as (db, token):
            db.execute("INSERT OR IGNORE INTO intent VALUES (?,'unsent',NULL,NULL)", (encoded,))
            phase, receipt = db.execute("SELECT phase,receipt FROM intent WHERE op=?", (encoded,)).fetchone()
            if phase == "settled":
                if not self._retained_receipt(encoded,receipt):
                    raise CustodyError("original receipt changed")
                return key
            if phase == "unsent":
                if conflicts_with is not None:
                    self._require_no_conflicting_send(db, encoded, conflicts_with)
                if before_send is not None:
                    before_send()
                if not self.authority._present(db, token):
                    raise CustodyError("owner expired before actuation")
                db.execute("UPDATE intent SET phase='sending',sender_epoch=? WHERE op=?",
                           (token.epoch, encoded))
                db.commit()  # The kernel lock still spans the external request.
                send()
            # An exception leaves sending durable. A successor may only verify,
            # never invoke send again, including when destination still looks empty.
            return self._observe(db, key, encoded, verify)


class EnrolledInvocationReceiver(Receiver):
    """Per-effect writer for an already authenticated protected invocation."""

    def __init__(self, authority, actor, *, ttl_seconds):
        self.authority, self.actor, self.ttl_seconds = authority, actor, ttl_seconds

    @contextmanager
    def _guard(self, authorize=None):
        with self.authority.enrolled_effect(
            self.actor, ttl_seconds=self.ttl_seconds, authorize=authorize
        ) as receipt:
            yield receipt

    def inspect(self, key):
        # A read of this protected local record does not elect a writer.
        with self.authority.transaction() as db:
            row = db.execute("SELECT phase FROM intent WHERE op=?", (operation_key(key),)).fetchone()
            return row[0] if row else None

    def pending_originals(self, *, limit=64, after=0):
        """Bounded snapshot of already-recorded uncertain sends; no dispatch."""
        if type(limit) is not int or not 1 <= limit <= 64 or type(after) is not int or after < 0:
            raise ValueError("invalid original readback page")
        with self.authority.transaction() as db:
            rows = db.execute("SELECT op FROM intent WHERE phase='sending' ORDER BY rowid LIMIT ? OFFSET ?",
                              (limit, after)).fetchall()
        results = []
        for (serialized,) in rows:
            try:
                key = tuple(json.loads(serialized))
                if operation_key(key) == serialized:
                    results.append(key)
            except (TypeError, ValueError):
                # Preserve malformed records, do not allow them to actuate.
                continue
        return tuple(results)


    @contextmanager
    def source_observation(self, repository, identity, issue_id, head, branch, ref):
        """Serialize an affirmative readback against all original source intents."""
        operation_key(("github", repository, identity, head, branch, "create-ref", ref, head))
        operation_key(("linear-publication", issue_id))
        with self._guard() as (db, _):
            for (serialized,) in db.execute("SELECT op FROM intent"):
                try:
                    parts = json.loads(serialized)
                    if type(parts) is not list or operation_key(tuple(parts)) != serialized:
                        raise ValueError("noncanonical operation identity")
                    original = tuple(parts)
                except (TypeError, ValueError) as error:
                    raise CustodyError("original source intent cannot be authenticated") from error

                related = original[:2] == ("linear-publication", issue_id)
                if original[:2] == ("github", repository):
                    related = (len(original) < 6 or original[2] == identity
                               or any(value in original[3:] for value in (head, branch, ref)))
                if original[0].startswith(_OPENED_PR_APPEND_FAMILY):
                    if original[0] != OPENED_PR_APPEND_OPERATION or len(original) != 18:
                        raise CustodyError("opened pull request intent cannot be authenticated")
                    _, repo, issue, prior_identity, _, _, _, public_branch, _, _, prior_head, *_ = original
                    related = issue == issue_id or (repo == repository and (
                        prior_identity == identity or prior_head == head
                        or public_branch == branch or "refs/heads/" + public_branch == ref
                    ))
                if related:
                    raise CustodyError("original source effect already has protected custody")
            yield

    def pending_originals_snapshot(self):
        """Stable snapshot for one wake; concurrent settlements cannot shift pages."""
        results = []
        with self.authority.transaction() as db:
            cursor = db.execute("SELECT op FROM intent WHERE phase='sending' ORDER BY rowid")
            while rows := cursor.fetchmany(64):
                for (serialized,) in rows:
                    try:
                        key = tuple(json.loads(serialized))
                        if operation_key(key) == serialized:
                            results.append(key)
                    except (TypeError, ValueError):
                        continue
        return tuple(results)


    def next_recovery_batch(self, keys, *, lane, size):
        selector=r"(?:anqr|anqr-1586|anqr-1527|cix-public|cloud-source|original-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})"
        if (type(lane) is not str or
            (lane not in ("effects","merge-sidecars","reserved-wakes","public-recovery-originals")
             and not re.fullmatch(selector+r"-(?:merge-sidecars|reserved-wakes)",lane))
            or type(size) is not int or not 1<=size<=64):
            raise ValueError("invalid durable recovery lane")
        indexed={}
        for key in keys:
            if lane=="effects":
                identity=operation_key(key)
            elif lane=="public-recovery-originals" and type(key) is str and re.fullmatch(selector,key):
                identity=key
            elif lane!="public-recovery-originals" and type(key) is str and re.fullmatch(r"merge-[1-9][0-9]*[.]json",key):
                identity=key
            else:
                raise ValueError("invalid original recovery marker")
            indexed[identity] = key
        ordered = sorted(indexed)
        if not ordered:
            return ()
        with self.authority.transaction() as db:
            prior = db.execute("SELECT last FROM recovery_cursor WHERE lane=?", (lane,)).fetchone()
            start = (bisect_right(ordered, prior[0]) % len(ordered)) if prior else 0
            batch = [ordered[(start+i) % len(ordered)] for i in range(min(size,len(ordered)))]
            # Commit selection before remote reads. If a bounded recovery wake
            # times out, the next wake starts after this batch, not page one.
            db.execute("INSERT INTO recovery_cursor VALUES (?,?) ON CONFLICT(lane) DO UPDATE SET last=excluded.last",
                       (lane,batch[-1]))
        return tuple(indexed[item] for item in batch)
