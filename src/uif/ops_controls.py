"""Private, durable operations proposals. Transport never holds the executor."""

import fcntl
import json
import os
import re
import sqlite3
import stat
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from time import time
from uuid import uuid4

_CONSEQUENCES = {
    "prepare_issue": "A new native Linear issue may become eligible for immediate delivery.",
    "prepare_configuration_change": "Enable bounded diagnostic logging in the running coordinator.",
    "prepare_repair": "Resume only the original operation at its first verified unaccepted stage.",
    "request_reconciliation": "Read the original destination and record its observed outcome.",
    "drain_delivery": "Close new admission while accepted active delivery finishes.",
    "pause_delivery": "Close further scheduling and submissions, retaining outstanding effects.",
    "resume_authorized_delivery": "Reverify admission authority before resuming eligible delivery.",
    "restart_uif": "Replace the drained coordinator and verify the successor under original custody.",
    "shutdown_uif": "Stop the drained coordinator and verify that its writer has exited.",
}
CONFIRMATIONS = {
    **dict.fromkeys(_CONSEQUENCES, "confirm_action"),
    "prepare_issue": "submit_confirmed_issue",
    "prepare_configuration_change": "apply_confirmed_configuration",
    "prepare_repair": "execute_confirmed_repair",
}
_OPERATION_ACTIONS = {"prepare_repair", "request_reconciliation"}
_LIFECYCLE_ACTIONS = {
    "drain_delivery",
    "pause_delivery",
    "resume_authorized_delivery",
    "restart_uif",
    "shutdown_uif",
}
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+ -]{0,255}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_ISSUE_LIMITS = {
    "project": 256,
    "title": 200,
    "description": 12_000,
    "parent": 256,
    "acceptance": 4_000,
    "destination": 40,
    "qualification": 2_000,
}


def _encoded(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=False,
    )


def _stamp(value):
    return datetime.fromtimestamp(value, UTC).isoformat(timespec="milliseconds")


def _identifier(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("Invalid controls identity")
    return value


def _text(value, limit, *, multiline=False):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or any(
            ord(char) < 32 and (not multiline or char not in "\n\t") for char in value
        )
        or any(char in value for char in ("\x7f", "\u2028", "\u2029"))
    ):
        raise ValueError("Invalid controls text")
    try:
        value.encode()
    except UnicodeError:
        raise ValueError("Invalid controls text") from None
    return value


def issue_arguments(args):
    allowed = {*_ISSUE_LIMITS, "priority", "dependencies", "labels"}
    if (
        not isinstance(args, dict)
        or args.keys() - allowed
        or not {"project", "title", "description"} <= args.keys()
    ):
        raise ValueError("Unexpected issue proposal fields")
    clean = {}
    for field, limit in _ISSUE_LIMITS.items():
        if args.get(field) is not None or field in {"project", "title", "description"}:
            clean[field] = _text(
                args.get(field),
                limit,
                multiline=field in {"description", "acceptance", "qualification"},
            )
    destination = clean.get("destination", "github")
    if destination not in {"github", "source", "repository", "develop"}:
        raise ValueError("Unsupported issue destination")
    clean["destination"] = destination
    priority = args.get("priority")
    if priority is not None and (type(priority) is not int or not 0 <= priority <= 4):
        raise ValueError("Invalid Linear priority")
    clean["priority"] = 0 if priority is None else priority
    for field in ("dependencies", "labels"):
        values = args.get(field)
        if values is None:
            values = []
        if not isinstance(values, list) or len(values) > 16:
            raise ValueError("Invalid issue identity list")
        values = [_text(value, 128) for value in values]
        if len(set(values)) != len(values):
            raise ValueError("Duplicate issue identities")
        clean[field] = values
    return clean


def _arguments(name, args):
    if name not in CONFIRMATIONS or not isinstance(args, dict):
        raise ValueError("Unknown controls action")
    if name == "prepare_issue":
        return issue_arguments(args)
    if name in _OPERATION_ACTIONS and set(args) == {"operation"}:
        return {"operation": _identifier(args["operation"])}
    if name == "prepare_configuration_change" and set(args) == {"debug_minutes"}:
        value = args["debug_minutes"]
        if type(value) is int and 0 <= value <= 60:
            return {"debug_minutes": value}
    if name in _LIFECYCLE_ACTIONS and not args:
        return {}
    raise ValueError("Invalid controls arguments")


def _preview(name, payload, target, revision, execution):
    consequence = _CONSEQUENCES[name]
    if name == "prepare_configuration_change" and payload["debug_minutes"] == 0:
        consequence = "End diagnostic logging in the running coordinator."
    return {
        "action": name,
        "revision": revision,
        "arguments": payload,
        "target": target,
        "consequence": consequence,
        "execution": execution,
    }


def preview_only(name: str, args: dict, revision: str) -> dict:
    """Return a typed, inert preview without keeping draft data or issuing a token."""
    return {
        "preview": _preview(
            name,
            _arguments(name, args),
            None,
            _identifier(revision),
            "Disabled in read-only deployment",
        )
    }


def _issue_subject(name, payload, target):
    if target is None:
        return (name, payload)
    try:
        native = dict(target["native"])
        native["labelIds"] = sorted(native["labelIds"])
        return (name, target["workspace"], target["team"], target["project"], native)
    except (KeyError, TypeError):
        raise RuntimeError(
            "Verified Linear preview lacks its native identity"
        ) from None


def private_directory(directory):
    directory = Path(directory).absolute()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise PermissionError(
            "Controls directory must be private and owned by the service user"
        )
    return directory


def private_file(path, flags=os.O_RDWR | os.O_CREAT):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or info.st_nlink != 1
    ):
        os.close(fd)
        raise PermissionError(
            "Controls file must be private and owned by the service user"
        )
    return fd


@dataclass(frozen=True)
class Intent:
    id: str
    actor: str
    action: str
    revision: str
    payload: dict
    target: dict | None


@dataclass(frozen=True)
class EffectReceipt:
    intent: str
    reference: str


class Controls:
    """Thread-safe proposals and bounded audit reads for authenticated callers."""

    def __init__(
        self, directory: Path, *, preview_issue=None, preview_target=None, clock=time
    ):
        self._directory = private_directory(directory)
        self._path = self._directory / "controls.db"
        os.close(private_file(self._path))
        self._clock = clock
        self._preview_issue = preview_issue
        self._preview_target = preview_target
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS controls (
                    id TEXT PRIMARY KEY, confirmation TEXT UNIQUE NOT NULL,
                    created REAL NOT NULL, expiry REAL NOT NULL,
                    actor TEXT NOT NULL, action TEXT NOT NULL, revision TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, payload TEXT NOT NULL, target TEXT,
                    state TEXT NOT NULL, updated REAL NOT NULL, reference TEXT
                );
                CREATE TABLE IF NOT EXISTS control_events (
                    seq INTEGER PRIMARY KEY, id TEXT NOT NULL, state TEXT NOT NULL,
                    at REAL NOT NULL, reference TEXT
                );
                CREATE INDEX IF NOT EXISTS control_states ON controls(state, created);
                CREATE INDEX IF NOT EXISTS control_targets ON controls(fingerprint, state);
            """)

    @contextmanager
    def _db(self, *, write=False):
        os.close(private_file(self._path, os.O_RDWR))
        with closing(sqlite3.connect(self._path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous = FULL")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _transition(db, intent, state, now, reference=None):
        db.execute(
            "UPDATE controls SET state=?, updated=?, reference=? WHERE id=?",
            (state, now, reference, intent),
        )
        db.execute(
            "INSERT INTO control_events(id,state,at,reference) VALUES(?,?,?,?)",
            (intent, state, now, reference),
        )

    def prepare(self, actor: str, name: str, args: dict, revision: str) -> dict:
        actor, revision = _identifier(actor), _identifier(revision)
        payload = _arguments(name, args)
        target = None
        if name == "prepare_issue" and self._preview_issue is not None:
            target = self._preview_issue(actor, json.loads(_encoded(payload)))
        if name != "prepare_issue" and self._preview_target is not None:
            target = self._preview_target(
                actor, name, json.loads(_encoded(payload)), revision
            )
        if target is not None and (
            not isinstance(target, dict) or len(_encoded(target).encode()) > 130_000
        ):
            raise RuntimeError("Verified controls target preview unavailable")
        created = self._clock()
        expiry = created + 300
        confirmation = token_urlsafe(32)
        intent = str(uuid4())
        if name in _LIFECYCLE_ACTIONS:
            subject = ("lifecycle",)
        elif name in _OPERATION_ACTIONS:
            subject = (name, payload["operation"])
        elif name == "prepare_configuration_change":
            subject = ("configuration",)
        else:
            subject = _issue_subject(name, payload, target)
        fingerprint = sha256(_encoded(subject).encode()).hexdigest()
        with self._db(write=True) as db:
            db.execute(
                "DELETE FROM controls WHERE state='preview' AND expiry<=?", (created,)
            )
            count = db.execute(
                "SELECT count(*) FROM controls WHERE state='preview'"
            ).fetchone()[0]
            if count >= 100:
                raise RuntimeError("Too many outstanding controls previews")
            db.execute(
                """INSERT INTO controls VALUES(?,?,?,?,?,?,?,?,?,?,'preview',?,NULL)""",
                (
                    intent,
                    sha256(confirmation.encode()).hexdigest(),
                    created,
                    expiry,
                    actor,
                    name,
                    revision,
                    fingerprint,
                    _encoded(payload),
                    _encoded(target) if target is not None else None,
                    created,
                ),
            )
        return {
            "confirmation": confirmation,
            "preview": _preview(
                name, payload, target, revision, "Coordinator authorization required"
            ),
            "expires_at": _stamp(expiry),
        }

    def confirm(self, actor: str, name: str, confirmation: str, revision: str) -> dict:
        actor, revision = _identifier(actor), _identifier(revision)
        if not isinstance(confirmation, str) or not _TOKEN.fullmatch(confirmation):
            raise ValueError("Invalid confirmation")
        hashed = sha256(confirmation.encode()).hexdigest()
        with self._db(write=True) as db:
            now = self._clock()
            row = db.execute(
                "SELECT * FROM controls WHERE confirmation=?", (hashed,)
            ).fetchone()
            if (
                row is None
                or row["actor"] != actor
                or CONFIRMATIONS[row["action"]] != name
            ):
                raise PermissionError(
                    "Confirmation does not apply to this actor and command"
                )
            if (
                row["state"] != "preview"
                or not row["created"] <= now < row["expiry"]
                or row["revision"] != revision
            ):
                raise RuntimeError("Confirmation was used, expired or superseded")
            active = db.execute(
                """SELECT 1 FROM controls WHERE fingerprint=?
                   AND state IN ('pending','submitted','uncertain') LIMIT 1""",
                (row["fingerprint"],),
            ).fetchone()
            if active:
                raise RuntimeError(
                    "An original intent for this target requires settlement"
                )
            self._transition(db, row["id"], "pending", now)
        return {"id": row["id"], "state": "pending"}

    def audit(self) -> dict:
        with self._db() as db:
            rows = db.execute("""
                SELECT e.seq, e.id, e.state, e.at, e.reference, c.actor, c.action, c.revision
                FROM control_events e JOIN controls c USING(id) ORDER BY e.seq DESC LIMIT 101
            """).fetchall()
        return {
            "items": [{**dict(row), "at": _stamp(row["at"])} for row in rows[:100]],
            "more": len(rows) > 100,
        }


@dataclass(frozen=True)
class CoordinatorExecutor:
    """Owner-supplied coordinator gates. Reconciliation callbacks must be read-only."""

    authorize: Callable[[Intent, str], bool]
    execute: Callable[[Intent, Callable[[], None]], EffectReceipt | None]
    readback: Callable[[Intent], EffectReceipt | None]


class CoordinatorControls:
    """Single execution boundary called explicitly from the original owner loop."""

    def __init__(self, store: Controls, executor: CoordinatorExecutor | None = None):
        self._store = store
        self._executor = executor

    @contextmanager
    def _writer(self):
        fd = private_file(self._store._directory / "controls.lock")
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Controls coordinator is busy") from None
            yield
        finally:
            os.close(fd)

    @staticmethod
    def _intent(row):
        return Intent(
            row["id"],
            row["actor"],
            row["action"],
            row["revision"],
            json.loads(row["payload"]),
            json.loads(row["target"]) if row["target"] else None,
        )

    def _settle(self, intent, state, receipt=None):
        reference = _identifier(receipt.reference) if receipt else None
        with self._store._db(write=True) as db:
            self._store._transition(
                db, intent.id, state, self._store._clock(), reference
            )
        return {"id": intent.id, "state": state, "reference": reference}

    def drain(self) -> dict:
        """Process at most one pending intent on an explicitly commissioned executor."""
        if self._executor is None:
            return {"state": "disabled"}
        with self._writer():
            with self._store._db() as db:
                row = db.execute(
                    "SELECT * FROM controls WHERE state='pending' ORDER BY created,id LIMIT 1"
                ).fetchone()
            if row is None:
                return {"state": "idle"}
            intent = self._intent(row)
            # An unverified draft cannot become live merely because an executor was enabled later.
            if intent.target is None:
                return self._settle(intent, "held")
            submitted = False

            def before_effect():
                nonlocal submitted
                if submitted:
                    raise RuntimeError(
                        "Original effect has already crossed the submission boundary"
                    )
                if self._executor.authorize(self._intent(row), "submit") is not True:
                    raise PermissionError(
                        "Current authorization rejected the original effect"
                    )
                self._settle(intent, "submitted")
                submitted = True

            try:
                if self._executor.authorize(self._intent(row), "prepare") is not True:
                    return self._settle(intent, "held")
                receipt = self._executor.execute(intent, before_effect)
                if (
                    isinstance(receipt, EffectReceipt)
                    and receipt.intent == intent.id
                    and (submitted or intent.action == "request_reconciliation")
                ):
                    return self._settle(intent, "verified", receipt)
            except (LookupError, RuntimeError, ValueError, TypeError, OSError):
                # Detailed adapter errors belong in the adapter's private evidence.
                return self._settle(intent, "uncertain" if submitted else "held")
            return self._settle(intent, "uncertain" if submitted else "held")

    def reconcile(self, identity: str) -> dict:
        """Read back a possibly submitted intent without calling its executor again."""
        if self._executor is None:
            return {"state": "disabled"}
        with self._writer():
            with self._store._db() as db:
                row = db.execute(
                    "SELECT * FROM controls WHERE id=?", (_identifier(identity),)
                ).fetchone()
            if row is None:
                raise LookupError("Original controls intent not found")
            if row["state"] not in {"submitted", "uncertain"}:
                return {
                    "id": row["id"],
                    "state": row["state"],
                    "reference": row["reference"],
                }
            intent = self._intent(row)
            receipt = None
            try:
                if self._executor.authorize(self._intent(row), "readback") is True:
                    receipt = self._executor.readback(intent)
                if isinstance(receipt, EffectReceipt) and receipt.intent == intent.id:
                    return self._settle(intent, "verified", receipt)
            except (LookupError, RuntimeError, ValueError, TypeError, OSError):
                return self._unsettled(row, intent)
            return self._unsettled(row, intent)

    def _unsettled(self, row, intent):
        if row["state"] == "submitted":
            return self._settle(intent, "uncertain")
        return {"id": intent.id, "state": "uncertain", "reference": None}
