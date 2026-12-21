"""Local derived index of explicitly approved source and receipt metadata.

Supply trusted Git/receipt metadata to `EvidenceIndex.apply`. A baseline has
`complete=True` and no base; later observations cite the current snapshot ID.
A complete manifest replaces its named scope. An incremental manifest lists
upserts and explicit deletions in that same scope. No paths or locators are
opened by this index. It neither verifies the upstream authority nor grants it.

Example: declare Scope("review", "maldous/uif", ("docs/operations",)), open an
existing caller-owned 0700 directory, and pass Manifest(..., complete=True,
upserts=(Entry(...),)). Use the returned snapshot ID as the next manifest base.
Call note_unavailable for missing, partial, or stale inputs. Queries show the
last accepted evidence and subsequent observation status separately. Ordinary
lookups return observed evidence only. Use `forensic=True` for held evidence;
add `snapshot=<exact ID>` to reconstruct a particular accepted point.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from urllib.parse import urlsplit
from uuid import UUID


_SCHEMA = 1
_MAX_ROWS = 2048
_SHA = re.compile(r"[0-9a-f]{64}")
_REVISION = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_ISSUE = re.compile(r"[A-Z][A-Z0-9]{0,31}-[1-9][0-9]{0,11}")
_COMPONENT = re.compile(r"[A-Za-z0-9_.@+-][A-Za-z0-9_.@+ -]{0,127}")

# Mapping of each allowed lookup selector to its SQL column expression.
# Used by both _current_hits and _historical_hits to build the predicate clauses.
_SELECTOR_COLUMNS = {
    "issue": "e.issue",
    "issue_uuid": "e.issue_uuid",
    "sha256": "e.sha256",
    "receipt_key": "e.path",
    "original_locator": "e.locator",
    "provenance": "s.provenance",
    "source_revision": "s.revision",
}


def _selector_predicates(active):
    """Return the ``where_parts`` and ``where_vals`` lists for the given active fields.

    ``active`` is the subset of ``fields`` whose values are non-None. Every allowed
    selector is covered by the fixed mapping above; only keys present in ``active``
    contribute a predicate and a bound value.
    """
    where_parts = []
    where_vals = []
    for key, column in _SELECTOR_COLUMNS.items():
        if key in active:
            where_parts.append(f"{column}=?")
            where_vals.append(active[key])
    return where_parts, where_vals


class EvidenceIndexError(ValueError):
    """Invalid metadata, stale base, or unavailable local ownership."""


@dataclass(frozen=True)
class Scope:
    name: str
    repository: str
    path_prefixes: tuple[str, ...]
    # Optional exact HTTPS roots for original receipts. Relative locators must
    # be within path_prefixes, and credentials, queries and fragments are refused.
    locator_roots: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    path: str
    issue: str
    issue_uuid: str
    sha256: str
    # If absent, the repository/revision/path tuple is the canonical locator.
    original_locator: str | None = None


@dataclass(frozen=True)
class Manifest:
    scope: str
    revision: str
    observed_at: str
    provenance: str
    complete: bool = False
    base: str | None = None
    upserts: tuple[Entry, ...] = ()
    deletions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Observation:
    scope: str
    snapshot: str | None
    revision: str | None
    snapshot_at: str | None
    state: str
    attempted_at: str
    provenance: str
    added: int = 0
    changed: int = 0
    deleted: int = 0
    reused: int = 0


@dataclass(frozen=True)
class EvidenceHit:
    scope: str
    repository: str
    path: str
    issue: str
    issue_uuid: str
    sha256: str
    source_revision: str
    snapshot: str
    snapshot_revision: str
    observed_at: str
    provenance: str
    original_locator: str | None
    freshness: str
    attempted_at: str


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _time(value):
    try:
        if type(value) is not str or not value.endswith("Z") or "T" not in value or len(value) > 27:
            raise ValueError
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise EvidenceIndexError("Use a UTC observation timestamp") from None
    return parsed.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _path(value):
    return (
        type(value) is str and 0 < len(value) <= 512
        and all(part not in (".", "..", ".git") and _matches(_COMPONENT, part)
                for part in value.split("/"))
    )


def _https(value):
    if type(value) is not str or len(value) > 768 or not value.startswith("https://"):
        return False
    if any(character in value for character in "%?#\\") or any(ord(c) < 33 for c in value):
        return False
    try:
        url = urlsplit(value)
    except ValueError:
        return False
    return (
        re.fullmatch(r"[a-z0-9.-]+", url.netloc) is not None
        and bool(url.path) and _path(url.path[1:])
        and url.geturl() == value
    )


def _within(value, prefixes):
    return any(value == prefix or value.startswith(prefix + "/") for prefix in prefixes)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _validate_scope(scope):
    if (
        type(scope) is not Scope or not _matches(_TOKEN, scope.name)
        or not _matches(_REPO, scope.repository)
        or any(part in (".", "..") for part in scope.repository.split("/"))
        or type(scope.path_prefixes) is not tuple or not scope.path_prefixes
        or not all(_path(path) for path in scope.path_prefixes)
        or type(scope.locator_roots) is not tuple or not all(_https(url) for url in scope.locator_roots)
    ):
        raise EvidenceIndexError("An explicit repository and approved scope are required")


def _validate_original_locator(locator, scope):
    if locator is not None and not (
        (_path(locator) and _within(locator, scope.path_prefixes))
        or (_https(locator) and _within(locator, scope.locator_roots))
    ):
        raise EvidenceIndexError("Original locator is outside its approved scope")


def _validate_entry(entry, scope):
    try:
        valid_uuid = type(entry.issue_uuid) is str and str(UUID(entry.issue_uuid)) == entry.issue_uuid
    except (AttributeError, ValueError):
        valid_uuid = False
    if (
        type(entry) is not Entry or not valid_uuid or not _matches(_ISSUE, entry.issue)
        or not _matches(_SHA, entry.sha256) or not _path(entry.path)
        or not _within(entry.path, scope.path_prefixes)
    ):
        raise EvidenceIndexError("Evidence metadata is invalid or outside its approved path scope")
    _validate_original_locator(entry.original_locator, scope)


def _private_file(info):
    return (
        stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
    )


def _private_directory(path):
    directory = Path(path)
    if not directory.is_absolute() or ".." in directory.parts:
        raise EvidenceIndexError("Select an absolute private index directory")
    if any(item.is_symlink() for item in (directory, *directory.parents)):
        raise EvidenceIndexError("Evidence index directory may not follow symlinks")
    info = directory.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise EvidenceIndexError("Use an existing caller-owned 0700 index directory")
    return directory, (info.st_dev, info.st_ino)


class EvidenceIndex:
    """One caller-controlled writer; bounded read-only queries can coexist.

    The private directory, no-follow file opens and inode readback protect
    cooperating callers. Pathname-based SQLite is not a same-UID sandbox.
    Keep this directory under the writer's control.
    """

    def __init__(self, directory, scopes):
        self._directory, self._identity = _private_directory(directory)
        self._db = self._directory / "evidence.sqlite3"
        self._scopes = {}
        for scope in scopes:
            _validate_scope(scope)
            if scope.name in self._scopes:
                raise EvidenceIndexError("Duplicate evidence scope")
            self._scopes[scope.name] = scope
        if not self._scopes:
            raise EvidenceIndexError("At least one explicit scope is required")

    def _file(self, path, *, create=False):
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        if create:
            flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
        try:
            fd = os.open(path, flags, 0o600)
        except OSError as exc:
            raise EvidenceIndexError("Private evidence index file unavailable") from exc
        if not _private_file(os.fstat(fd)):
            os.close(fd)
            raise EvidenceIndexError("Evidence index files must be private, regular and singly linked")
        return fd

    @contextmanager
    def _connect(self, *, write=False):
        if _private_directory(self._directory)[1] != self._identity:
            raise EvidenceIndexError("Original evidence index directory changed")
        lock_fd = db_fd = None
        try:
            if write:
                lock_fd = self._file(self._directory / "writer.lock", create=True)
                try:
                    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise EvidenceIndexError("Evidence index already has a writer") from None
            db_fd = self._file(self._db, create=write)
            for suffix in ("-journal", "-wal", "-shm"):
                sidecar = self._db.with_name(self._db.name + suffix)
                if os.path.lexists(sidecar) and not _private_file(sidecar.lstat()):
                    raise EvidenceIndexError("Evidence index sidecar is outside private custody")
            uri = self._db.as_uri() + ("?mode=rw" if write else "?mode=ro")
            with closing(sqlite3.connect(uri, uri=True, timeout=3, isolation_level=None)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                uri_info, fd_info = self._db.lstat(), os.fstat(db_fd)
                if (uri_info.st_dev, uri_info.st_ino) != (fd_info.st_dev, fd_info.st_ino):
                    raise EvidenceIndexError("Evidence index file changed while opening")
                if write:
                    db.execute("PRAGMA synchronous=FULL")
                    if db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA:
                        db.execute("BEGIN IMMEDIATE")
                        try:
                            self._initialize(db)
                            db.commit()
                        except BaseException:
                            db.rollback()
                            raise
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        yield db
                    except BaseException:
                        db.rollback()
                        raise
                    else:
                        db.commit()
                else:
                    db.execute("PRAGMA query_only=ON")
                    self._check_schema(db)
                    yield db
        except sqlite3.Error as exc:
            raise EvidenceIndexError("SQLite evidence index unavailable") from exc
        finally:
            if db_fd is not None:
                os.close(db_fd)
            if lock_fd is not None:
                os.close(lock_fd)

    @staticmethod
    def _check_schema(db):
        if db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA:
            raise EvidenceIndexError("Unknown evidence index schema")

    @staticmethod
    def _initialize(db):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == _SCHEMA:
            return
        if version != 0 or db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            raise EvidenceIndexError("Unknown evidence index schema")
        for statement in (
            "CREATE TABLE scopes(name TEXT PRIMARY KEY, binding TEXT NOT NULL)",
            """CREATE TABLE snapshots(
                sequence INTEGER PRIMARY KEY, identity TEXT NOT NULL UNIQUE,
                scope TEXT NOT NULL REFERENCES scopes(name),
                revision TEXT NOT NULL, observed_at TEXT NOT NULL, provenance TEXT NOT NULL,
                base TEXT REFERENCES snapshots(identity), metadata TEXT NOT NULL)""",
            """CREATE TABLE heads(
                scope TEXT PRIMARY KEY REFERENCES scopes(name), snapshot TEXT REFERENCES snapshots(identity),
                state TEXT NOT NULL, attempted_at TEXT NOT NULL, provenance TEXT NOT NULL)""",
            """CREATE TABLE entries(
                scope TEXT NOT NULL REFERENCES scopes(name), path TEXT NOT NULL,
                issue TEXT NOT NULL, issue_uuid TEXT NOT NULL, sha256 TEXT NOT NULL, locator TEXT,
                snapshot TEXT NOT NULL REFERENCES snapshots(identity), PRIMARY KEY(scope,path))""",
            """CREATE TABLE entry_versions(
                scope TEXT NOT NULL REFERENCES scopes(name), path TEXT NOT NULL,
                sequence INTEGER NOT NULL REFERENCES snapshots(sequence),
                issue TEXT, issue_uuid TEXT, sha256 TEXT, locator TEXT,
                PRIMARY KEY(scope,path,sequence))""",
            "CREATE INDEX history_issue ON entry_versions(scope,issue)",
            "CREATE INDEX history_issue_uuid ON entry_versions(scope,issue_uuid)",
            "CREATE INDEX history_hash ON entry_versions(scope,sha256)",
            "CREATE INDEX by_issue ON entries(issue)",
            "CREATE INDEX by_issue_uuid ON entries(issue_uuid)",
            "CREATE INDEX by_hash ON entries(sha256)",
            "CREATE INDEX by_run ON snapshots(provenance, scope, identity)",
            "CREATE INDEX by_revision ON snapshots(revision, scope, identity)",
            "CREATE INDEX by_snapshot ON entries(snapshot, scope, path)",
            "CREATE INDEX by_locator ON entries(scope,locator,path)",
            "CREATE INDEX history_locator ON entry_versions(scope,locator,path,sequence)",
            f"PRAGMA user_version={_SCHEMA}",
        ):
            db.execute(statement)

    def _scope(self, name):
        if type(name) is not str or name not in self._scopes:
            raise EvidenceIndexError("Unknown approved evidence scope")
        return self._scopes[name]

    @staticmethod
    def _bind(db, scope, *, write=False):
        binding = _json(asdict(scope))
        if write:
            db.execute("INSERT OR IGNORE INTO scopes VALUES (?,?)", (scope.name, binding))
        row = db.execute("SELECT binding FROM scopes WHERE name=?", (scope.name,)).fetchone()
        if row is not None and row["binding"] != binding:
            raise EvidenceIndexError("Approved evidence scope differs from its stored binding")

    @staticmethod
    def _head(db, scope):
        return db.execute(
            """SELECT heads.*, snapshots.revision, snapshots.observed_at
               FROM heads LEFT JOIN snapshots ON heads.snapshot=snapshots.identity WHERE heads.scope=?""",
            (scope,),
        ).fetchone()

    @staticmethod
    def _set_head(db, scope, snapshot, state, at, provenance):
        db.execute(
            """INSERT INTO heads VALUES (?,?,?,?,?)
               ON CONFLICT(scope) DO UPDATE SET snapshot=excluded.snapshot, state=excluded.state,
                   attempted_at=excluded.attempted_at, provenance=excluded.provenance""",
            (scope, snapshot, state, at, provenance),
        )

    @staticmethod
    def _observation(row, **counts):
        return Observation(
            row["scope"], row["snapshot"], row["revision"], row["observed_at"],
            row["state"], row["attempted_at"], row["provenance"], **counts,
        )

    def apply(self, manifest):
        if type(manifest) is not Manifest:
            raise EvidenceIndexError("Supply explicit evidence manifest metadata")
        scope = self._scope(manifest.scope)
        at = _time(manifest.observed_at)
        if (
            not _matches(_REVISION, manifest.revision) or not _matches(_TOKEN, manifest.provenance)
            or type(manifest.complete) is not bool
            or (manifest.base is not None and not _matches(_SHA, manifest.base))
            or type(manifest.upserts) is not tuple or type(manifest.deletions) is not tuple
            or len(manifest.upserts) + len(manifest.deletions) > _MAX_ROWS
            or (manifest.complete and manifest.deletions)
        ):
            raise EvidenceIndexError("Invalid or oversized evidence manifest")
        for entry in manifest.upserts:
            _validate_entry(entry, scope)
        if any(not _path(name) or not _within(name, scope.path_prefixes) for name in manifest.deletions):
            raise EvidenceIndexError("Deletion outside approved evidence scope")
        entries = {entry.path: entry for entry in manifest.upserts}
        deleted_paths = set(manifest.deletions)
        if (
            len(entries) != len(manifest.upserts) or len(deleted_paths) != len(manifest.deletions)
            or entries.keys() & deleted_paths
        ):
            raise EvidenceIndexError("Duplicate or contradictory evidence paths")

        metadata = {
            "scope": scope.name, "revision": manifest.revision, "observed_at": at,
            "provenance": manifest.provenance, "complete": manifest.complete, "base": manifest.base,
            "upserts": [asdict(entries[path]) for path in sorted(entries)], "deletions": sorted(deleted_paths),
        }
        identity = _digest(metadata)
        with self._connect(write=True) as db:
            self._bind(db, scope, write=True)
            head = self._head(db, scope.name)
            current = head["snapshot"] if head is not None else None
            if identity == current:
                return self._observation(head, reused=len(entries))
            if manifest.base != current or (current is None and not manifest.complete):
                raise EvidenceIndexError("Evidence manifest does not cite the current approved base")
            if head is not None and at <= head["attempted_at"]:
                raise EvidenceIndexError("Observation is older than the current scope status")

            snapshot_row = db.execute(
                "INSERT INTO snapshots(identity,scope,revision,observed_at,provenance,base,metadata) VALUES (?,?,?,?,?,?,?)",
                (identity, scope.name, manifest.revision, at, manifest.provenance, manifest.base, _json(metadata)),
            )
            sequence = snapshot_row.lastrowid
            if manifest.complete:
                known = {row["path"] for row in db.execute("SELECT path FROM entries WHERE scope=?", (scope.name,))}
                deleted_paths = known - entries.keys()
            deleted = 0
            for path in sorted(deleted_paths):
                removed = db.execute("DELETE FROM entries WHERE scope=? AND path=?", (scope.name, path)).rowcount
                if not removed:
                    raise EvidenceIndexError("Declared deletion names no current evidence")
                db.execute("INSERT INTO entry_versions(scope,path,sequence) VALUES (?,?,?)",
                           (scope.name, path, sequence))
                deleted += removed
            added = changed = reused = 0
            for path, entry in sorted(entries.items()):
                values = (entry.issue, entry.issue_uuid, entry.sha256, entry.original_locator)
                prior = db.execute(
                    "SELECT issue,issue_uuid,sha256,locator FROM entries WHERE scope=? AND path=?",
                    (scope.name, path),
                ).fetchone()
                if prior is not None and tuple(prior) == values:
                    reused += 1
                    continue
                added += prior is None
                changed += prior is not None
                db.execute(
                    """INSERT INTO entries VALUES (?,?,?,?,?,?,?)
                       ON CONFLICT(scope,path) DO UPDATE SET issue=excluded.issue,
                       issue_uuid=excluded.issue_uuid, sha256=excluded.sha256,
                       locator=excluded.locator, snapshot=excluded.snapshot""",
                    (scope.name, path, *values, identity),
                )
                db.execute("INSERT INTO entry_versions VALUES (?,?,?,?,?,?,?)",
                           (scope.name, path, sequence, *values))
            self._set_head(db, scope.name, identity, "observed", at, manifest.provenance)
            return self._observation(self._head(db, scope.name), added=added, changed=changed,
                                     deleted=deleted, reused=reused)

    def note_unavailable(self, scope, *, state, observed_at, provenance):
        """Retain accepted evidence with an explicit partial, missing, or stale status."""
        scope = self._scope(scope)
        at = _time(observed_at)
        if state not in ("missing", "partial", "stale") or not _matches(_TOKEN, provenance):
            raise EvidenceIndexError("Invalid unavailable evidence observation")
        with self._connect(write=True) as db:
            self._bind(db, scope, write=True)
            head = self._head(db, scope.name)
            if head is not None and at <= head["attempted_at"]:
                if (at, state, provenance) == (head["attempted_at"], head["state"], head["provenance"]):
                    return self._observation(head)
                raise EvidenceIndexError("Observation is older than the current scope status")
            self._set_head(db, scope.name, head["snapshot"] if head is not None else None, state, at, provenance)
            return self._observation(self._head(db, scope.name))

    def status(self, scope):
        scope = self._scope(scope)
        if not os.path.lexists(self._db):
            return None
        with self._connect() as db:
            self._bind(db, scope)
            row = self._head(db, scope.name)
            return self._observation(row) if row is not None else None

    def lookup(self, scope, *, issue=None, issue_uuid=None, sha256=None, limit=50,
               forensic=False, snapshot=None, receipt_key=None, original_locator=None,
               provenance=None, source_revision=None):
        """Query observed evidence, or explicitly inspect a held or historical point.

        original_locator matches the stored locator column exactly; the value
        must be an approved relative path or an approved HTTPS locator.
        receipt_key matches the stored path column exactly; it is treated as an
        explicit receipt identifier and is bound to ``e.path`` in historical mode.
        provenance and source_revision match the snapshot that supplied
        each entry, including when a later snapshot retains it unchanged.
        """
        return self._lookup(scope, issue, issue_uuid, sha256, limit, forensic=forensic,
                            snapshot=snapshot, receipt_key=receipt_key,
                            original_locator=original_locator, provenance=provenance,
                            source_revision=source_revision)[1]

    def lookup_with_status(self, scope, *, issue=None, issue_uuid=None, sha256=None, limit=50,
                           provenance=None, source_revision=None, receipt_key=None,
                           original_locator=None):
        """Only an observed scope with no hits establishes a miss.

        original_locator matches the stored locator column exactly; the value
        must be an approved relative path or an approved HTTPS locator.
        """
        return self._lookup(scope, issue, issue_uuid, sha256, limit, with_status=True,
                            provenance=provenance, source_revision=source_revision,
                            receipt_key=receipt_key, original_locator=original_locator)

    def _lookup(self, scope, issue, issue_uuid, sha256, limit, *, forensic=False, snapshot=None,
                with_status=False, provenance=None, source_revision=None, receipt_key=None,
                original_locator=None):
        scope = self._scope(scope)
        _validate_original_locator(original_locator, scope)
        fields = {"issue": issue, "issue_uuid": issue_uuid, "sha256": sha256, "provenance": provenance,
                  "source_revision": source_revision, "receipt_key": receipt_key,
                  "original_locator": original_locator}
        try:
            valid_uuid = issue_uuid is None or (type(issue_uuid) is str and str(UUID(issue_uuid)) == issue_uuid)
        except ValueError:
            valid_uuid = False
        if (
            all(value is None for value in fields.values())
            or (issue is not None and not _matches(_ISSUE, issue))
            or not valid_uuid or (sha256 is not None and not _matches(_SHA, sha256))
            or type(limit) is not int or not 1 <= limit <= 100
            or type(forensic) is not bool
            or (snapshot is not None and (not forensic or not _matches(_SHA, snapshot)))
            or (provenance is not None and not _matches(_TOKEN, provenance))
            or (source_revision is not None and not _matches(_REVISION, source_revision))
            or (receipt_key is not None and not (_path(receipt_key) and _within(receipt_key, scope.path_prefixes)))
        ):
            raise EvidenceIndexError("Use bounded exact lookup keys and explicitly authorize forensic lookup")
        active = {key: value for key, value in fields.items() if value is not None}
        if not os.path.lexists(self._db):
            if snapshot is not None:
                raise EvidenceIndexError("Unknown exact evidence snapshot in this scope")
            return None, ()
        with self._connect() as db:
            db.execute("BEGIN")
            self._bind(db, scope)
            observation = None
            if with_status:
                head = self._head(db, scope.name)
                if head is None:
                    return None, ()
                observation = self._observation(head)
            if snapshot is None:
                rows = self._current_hits(db, scope, active, limit, forensic)
            else:
                rows = self._historical_hits(db, scope, active, limit, snapshot)
            return observation, tuple(EvidenceHit(row[0], scope.repository, *tuple(row)[1:]) for row in rows)

    @staticmethod
    def _current_hits(db, scope, active, limit, forensic):
        # Identifiers come only from the fixed keys; caller inputs are bound.
        where_parts, where_vals = _selector_predicates(active)
        where = " AND ".join(where_parts)
        return db.execute(
            f"""SELECT e.scope,e.path,e.issue,e.issue_uuid,e.sha256,
                       s.revision,h.snapshot,point.revision,s.observed_at,s.provenance,e.locator,h.state,h.attempted_at
                FROM entries e JOIN snapshots s ON e.snapshot=s.identity
                JOIN heads h ON e.scope=h.scope JOIN snapshots point ON h.snapshot=point.identity
                WHERE e.scope=? AND (h.state='observed' OR ?) AND {where}
                ORDER BY e.path LIMIT ?""",
            (scope.name, forensic, *where_vals, limit),
        )

    @staticmethod
    def _historical_hits(db, scope, active, limit, snapshot):
        point = db.execute(
            "SELECT sequence,revision,observed_at FROM snapshots WHERE identity=? AND scope=?",
            (snapshot, scope.name),
        ).fetchone()
        if point is None:
            raise EvidenceIndexError("Unknown exact evidence snapshot in this scope")
        where_parts, where_vals = _selector_predicates(active)
        where = " AND ".join(where_parts)
        # Look up the last operation per matching path at this point. A later
        # tombstone or a change to a non-matching SHA/issue suppresses the old hit.
        return db.execute(
            f"""SELECT e.scope,e.path,e.issue,e.issue_uuid,e.sha256,
                       s.revision,?,?,s.observed_at,s.provenance,e.locator,'historical',?
                FROM entry_versions e JOIN snapshots s ON e.sequence=s.sequence
                WHERE e.scope=? AND e.sequence<=? AND e.sha256 IS NOT NULL AND {where}
                AND NOT EXISTS (
                    SELECT 1 FROM entry_versions later
                    WHERE later.scope=e.scope AND later.path=e.path
                      AND later.sequence>e.sequence AND later.sequence<=?
                )
                ORDER BY e.path LIMIT ?""",
            (snapshot, point["revision"], point["observed_at"], scope.name, point["sequence"],
             *where_vals, point["sequence"], limit),
        )
