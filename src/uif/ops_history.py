"""Private, bounded observation of the coordinator's existing event journal."""

import gzip
import json
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Lock
from uuid import UUID

from . import ops_incidents
from .ops_metrics import SAMPLE_SECONDS, MetricException, MetricsSample

_PAGE = 500
_REPLAY = 100
_RETENTION_DAYS = 90
_DISK_RESERVE = 64 * 1024**2
_METRIC_RETENTION_DAYS = 90
_MAX_METRIC_ROWS = _METRIC_RETENTION_DAYS * 86400 // SAMPLE_SECONDS
_METRIC_WINDOW = timedelta(hours=1)
_METRIC_WINDOW_ROWS = 120
_METRIC_EXCEPTION_ROWS = 60
_SOURCE_CHECKPOINT = "select identity,cursor,release,epoch,anchor,standby_anchor from source"
_SOURCE_EVENT = "seq, at, op, case when length(cast(data as blob))<=? then data end"
_MAX_PAYLOAD = 65536
_RETAINED_STAGES = ("probe", "implement", "review_checkpoint", "checkout", "qualification", "correct")
_STAGES = frozenset(
    [
        "activation",
        "configuration",
        "startup",
        "poll",
        "continuation",
        "lane_retirement",
        "route_check",
        "new",
        "associate",
        "started",
        "build",
        "review",
        "push",
        "pr",
        "refresh_base",
        "merge",
        "destination",
        "evidence",
        "done_write",
        "done",
        "canceled",
        "excluded",
    ]
)
_POSITIVE = frozenset(
    [
        "baseline",
        "verified",
        "running",
        "success",
        "checking",
        "confirmed",
        "original_observed",
        "retired",
        "linear_writer_handover",
        "linear_writer_handover_inverse",
    ]
)
_ERRORS = frozenset(
    [
        "Hold",
        "DuplicateOutcome",
        "TransitionWriterUnavailable",
        "InferenceAccountingPending",
        "Uncertain",
        "WorkerError",
        "CapacityError",
        "InferenceUncertain",
        "ReviewExhausted",
        "RouteCheckFailed",
        "LinearError",
        "LinearUnauthorized",
        "LinearConflict",
        "LinearUncertain",
        "LinearRateLimited",
        "PublicationError",
        "PublicationBlocked",
        "PublicationPending",
        "PublicationUnavailable",
        "PublicationUncertain",
        "TimeoutError",
        "OperationalError",
        "OSError",
        "RuntimeError",
        "ValueError",
        "PermissionError",
        "unknown_error",
    ]
)
_JOURNAL_OUTCOMES = _POSITIVE | _ERRORS | {"stopped_reconcile_original", "unknown"}
_ROUTE_CHANGES = frozenset({"routes_added", "routes_reversed"})
_OUTCOMES = _JOURNAL_OUTCOMES | _ROUTE_CHANGES | {"gap", "standby"}
_LEVELS = {"debug", "info", "warning", "error"}
_ACTIONS = frozenset(
    [
        "submit_confirmed_issue",
        "apply_confirmed_configuration",
        "execute_confirmed_repair",
        "request_reconciliation",
        "drain_delivery",
        "resume_authorized_delivery",
        "restart_uif",
        "shutdown_uif",
    ]
)
_STATES = {
    "prepared",
    "submitted",
    "uncertain",
    "reconciled",
    "completed",
    "denied",
    "expired",
}
_COLUMNS = "seq,at,operation,stage,outcome,level,release,attempt"
_SCHEMA = """
create table if not exists finding(
  id text primary key, first_seen text not null, last_seen text not null,
  samples integer not null, component text not null, state text not null,
  reason text not null, release text not null, operation text, issue text
);
create index if not exists finding_recent on finding(last_seen);

create table if not exists telemetry(
    id integer primary key, at text not null, cpu_pct real, rss_bytes integer,
    disk_free_bytes integer, poll_age_s real, scans integer, active integer,
    exceptions integer not null
);
create index if not exists telemetry_recent on telemetry(at,id);
create index if not exists telemetry_exceptions_recent on telemetry(at,id) where exceptions > 0;

create table if not exists event(
    seq integer primary key autoincrement, at text not null, operation text,
    stage text not null, outcome text not null, level text not null,
    release text, attempt integer, fingerprint text not null unique
);
create index if not exists event_at on event(at,seq);
create index if not exists event_operation on event(operation,seq);
create index if not exists event_level on event(level,seq);
create index if not exists event_stage on event(stage,seq);
create index if not exists event_outcome on event(outcome,seq);
create virtual table if not exists event_search using fts5(
    stage,outcome,level,operation,release, content='event', content_rowid='seq'
);
create trigger if not exists event_insert after insert on event begin
    insert into event_search(rowid,stage,outcome,level,operation,release)
        values(new.seq,new.stage,new.outcome,new.level,new.operation,new.release);
end;
create trigger if not exists event_delete after delete on event begin
    insert into event_search(event_search,rowid,stage,outcome,level,operation,release)
        values('delete',old.seq,old.stage,old.outcome,old.level,old.operation,old.release);
end;
create table if not exists source(
    slot integer primary key check(slot=1), identity text not null,
    cursor integer not null, release text, epoch integer not null default 0,
    anchor text, standby_anchor text
);
create table if not exists gap(
    seq integer primary key, kind text not null, first integer, last integer
);
create table if not exists daily(
    day text, stage text, outcome text, level text, total integer not null,
    primary key(day,stage,outcome,level)
) without rowid;
create table if not exists segment(
    name text primary key, sha256 text not null, first integer, last integer,
    events integer not null, bytes integer not null, integrity text not null
);
create table if not exists imported(fingerprint text primary key) without rowid;
create table if not exists receipt(
    id text primary key, action text not null, state text not null, at text not null
);
"""


def _membership(value, allowed):
    return isinstance(value, str) and value in allowed


def _time(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is not None:
            return moment.astimezone(UTC).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        pass
    return None


def _id(value):
    if not isinstance(value, str) or len(value) != 36:
        return None
    try:
        canonical = str(UUID(value))
        return canonical if canonical == value else None
    except ValueError:
        return None


def _release(value):
    return (
        value
        if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value)
        else None
    )


def _json(value):
    if not isinstance(value, (str, bytes)) or len(value) > _MAX_PAYLOAD:
        return {}
    try:
        data = json.loads(value)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _event(at, operation, data, release):
    stamp = _time(at)
    if stamp is None:
        return None
    stage = data.get("stage")
    if not _membership(stage, _STAGES):
        return None
    outcome = data.get("outcome")
    standby = stage == "startup" and outcome == "standby"
    if not standby and not _membership(outcome, _JOURNAL_OUTCOMES):
        outcome = (
            "unknown_error"
            if data.get("action") in ("bounded_backoff", "recheck_original")
            else "unknown"
        )
    level = "info"
    if outcome == "checking":
        level = "debug"
    elif outcome in _ERRORS:
        level = "error"
    elif outcome in {"stopped_reconcile_original", "unknown"}:
        level = "warning"
    attempt = data.get("attempt")
    if type(attempt) is not int or not 0 <= attempt <= 1000000:
        attempt = None
    source = data.get("source")
    if stage in {"startup", "activation"}:
        release = None
    if stage in {"startup", "activation", "poll", "continuation"} and isinstance(source, dict):
        release = _release(source.get("commit"))
    return stamp, _id(operation), stage, outcome, level, release, attempt


def _private(path, *, directory=False):
    stat = path.lstat()
    expected = path.is_dir() if directory else path.is_file()
    if (
        not expected
        or path.is_symlink()
        or stat.st_uid != os.getuid()
        or stat.st_mode & 0o077
    ):
        raise PermissionError("history path is not private")


def _bounded_integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("history integer outside range")
    return value


def _terms(value):
    if not isinstance(value, str) or len(value) > 256:
        raise ValueError("invalid history query")
    terms = re.findall(r"[^\W_]+", value)
    if (value.strip() and not terms) or len(terms) > 24:
        raise ValueError("invalid history query")
    return " AND ".join('"' + term + '"' for term in terms)


class History:
    """One private index, independent SQLite connections and short source reads."""

    def __init__(self, directory: Path, *, retention_days=_RETENTION_DAYS, clock=None):
        self.retention_days = _bounded_integer(retention_days, 1, 36500)
        self.root = Path(directory).absolute()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        _private(self.root, directory=True)
        self.archive = self.root / "archive"
        self.archive.mkdir(mode=0o700, exist_ok=True)
        _private(self.archive, directory=True)
        self.db = self.root / "history.db"
        try:
            self.db.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        _private(self.db)
        self._clock = clock if clock is not None else lambda: datetime.now(UTC)
        self._sync_lock = Lock()
        self._journal = None
        self._health = "unobserved", None
        self._archive_state = "unobserved"
        with closing(self._connect()) as conn:
            conn.execute("pragma journal_mode=WAL")
            conn.executescript(_SCHEMA + ops_incidents.SCHEMA)
        with self._write() as conn:
            columns = {row["name"] for row in conn.execute("pragma table_info(source)")}
            if "epoch" not in columns:
                conn.execute(
                    "alter table source add column epoch integer not null default 0"
                )
            if "anchor" not in columns:
                conn.execute("alter table source add column anchor text")
            if "standby_anchor" not in columns:
                conn.execute("alter table source add column standby_anchor text")

    def _connect(self):
        conn = sqlite3.connect(self.db, timeout=1)
        conn.row_factory = sqlite3.Row
        conn.execute("pragma synchronous=FULL")
        return conn

    @contextmanager
    def _write(self):
        with closing(self._connect()) as conn, conn:
            conn.execute("begin immediate")
            yield conn

    def _now(self):
        return self._clock().astimezone(UTC).isoformat(timespec="microseconds")

    @staticmethod
    def _anchor(row, *, legacy_standby=False):
        _, at, operation, payload = row
        data = _json(payload)
        if legacy_standby:
            if data.get("stage") != "startup" or data.get("outcome") != "standby":
                return None
            # Earlier observers classified an intentional standby as unknown.
            # Keep their projection in anchor and the exact one in standby_anchor.
            data.pop("outcome")
        safe = _event(at, operation, data, None)
        return sha256(json.dumps(safe, separators=(",", ":")).encode()).hexdigest()

    def _disk(self):
        try:
            disk = shutil.disk_usage(self.root)
        except OSError:
            return {"free": None, "total": None, "state": "unavailable"}
        return {
            "free": disk.free,
            "total": disk.total,
            "state": "low" if disk.free < _DISK_RESERVE else "ready",
        }

    def _require_disk(self):
        if self._disk()["state"] != "ready":
            raise RuntimeError("history disk reserve unavailable")

    def start_incidents(self, project):
        self._require_disk()
        with self._write() as conn:
            ops_incidents.arm(conn, project, self._latest(conn), self._now())

    def observe_incidents(self, project):
        with self._sync_lock:
            if self._health[0] not in {"observed", "catching_up"}:
                return
            with closing(self._connect()) as conn:
                cursor = conn.execute(
                    "select after_seq from incident_cursor where project=?", (project,)
                ).fetchone()
                if not cursor or cursor["after_seq"] == self._latest(conn):
                    return
            self._require_disk()
            with self._write() as conn:
                ops_incidents.observe_events(conn, project, _COLUMNS, self._latest(conn))

    def incidents(self, project):
        with closing(self._connect()) as conn, conn:
            conn.execute("begin")
            result = ops_incidents.summary(conn, project)
        if result["state"] == "initialized" and self._health[0] != "observed":
            result["state"] = self._health[0]
        return result

    def investigate_incident(self, project, identity):
        if not re.fullmatch("[0-9a-f]{20}", identity):
            raise ValueError("Invalid incident identity")
        with closing(self._connect()) as conn:
            return ops_incidents.investigate(conn, project, identity)

    def sample_health(self, report, *, project=None):
        """Coalesce internally generated conditions without storing upstream payloads."""
        self._require_disk()
        now = self._now()
        since = (
            datetime.fromisoformat(now) - timedelta(days=self.retention_days)
        ).isoformat()
        with self._write() as conn:
            if project is not None:
                ops_incidents.observe_health(conn, project, report, _time)
            for row in report["items"][:110]:
                conn.execute(
                    """insert into finding values (?,?,?,1,?,?,?,?,?,?)
                    on conflict(id) do update set last_seen=excluded.last_seen,
                    samples=finding.samples+1""",
                    (
                        row["id"],
                        now,
                        now,
                        row["component"],
                        row["state"],
                        row["reason"],
                        _release(row["release"]),
                        _id(row["operation"]),
                        _id(row["issue"]),
                    ),
                )
            conn.execute("delete from finding where last_seen < ?", (since,))
            conn.execute(
                "delete from finding where id in (select id from finding order by last_seen desc limit -1 offset 10000)"
            )

    def finding(self, identity):
        if not re.fullmatch("[0-9a-f]{20}", identity):
            raise ValueError("Invalid finding identity")
        with closing(self._connect()) as conn:
            row = conn.execute(
                "select * from finding where id=?", (identity,)
            ).fetchone()
        return dict(row) if row else None

    def sample_metrics(self, sample: MetricsSample):
        """Append one local sample and cap retention by age and stored rows."""
        self._require_disk()
        since = self._clock().astimezone(UTC) - timedelta(
            days=min(self.retention_days, _METRIC_RETENTION_DAYS)
        )
        with self._write() as conn:
            row = conn.execute(
                """insert into telemetry
                   (at,cpu_pct,rss_bytes,disk_free_bytes,poll_age_s,scans,active,exceptions)
                   values(?,?,?,?,?,?,?,?)""",
                (
                    sample.at.astimezone(UTC).isoformat(timespec="microseconds"),
                    sample.cpu_pct,
                    sample.rss_bytes,
                    sample.disk_free_bytes,
                    sample.poll_age_s,
                    sample.scans,
                    sample.active,
                    int(sample.exceptions),
                ),
            )
            conn.execute(
                "delete from telemetry where at<?",
                (since.isoformat(timespec="microseconds"),),
            )
            conn.execute(
                "delete from telemetry where id<=?", (row.lastrowid - _MAX_METRIC_ROWS,)
            )

    def _metrics(self, conn, now, *, exceptions_only=False):
        query = """select at,cpu_pct,rss_bytes,disk_free_bytes,poll_age_s,scans,active,exceptions
                   from telemetry where at between ? and ?"""
        if exceptions_only:
            window = timedelta(days=min(self.retention_days, _METRIC_RETENTION_DAYS))
            limit = _METRIC_EXCEPTION_ROWS
            query += " and exceptions > 0"
        else:
            window = _METRIC_WINDOW
            limit = _METRIC_WINDOW_ROWS
        try:
            rows = self._rows(
                conn,
                query + " order by at desc,id desc limit ?",
                (
                    (now - window).isoformat(timespec="microseconds"),
                    now.isoformat(timespec="microseconds"),
                    limit,
                ),
            )
        except sqlite3.Error:
            return []
        if not exceptions_only:
            rows.reverse()
        for row in rows:
            mask = row["exceptions"]
            row["exceptions"] = [
                flag.name.lower()
                for flag in MetricException
                if type(mask) is int and mask & flag
            ]
        return rows

    def _source_page(self, path, cursor, identity, anchor, standby_anchor):
        path = Path(path).absolute()
        stat = path.stat()
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.025)
        ) as conn:
            conn.execute("pragma query_only=ON")
            conn.execute("begin")
            generations = conn.execute(
                "select generation from activation limit 2"
            ).fetchall()
            if len(generations) != 1 or not _id(generations[0][0]):
                raise ValueError("unverified journal generation")
            current = sha256(
                f"{stat.st_dev}:{stat.st_ino}:{generations[0][0]}".encode()
            ).hexdigest()
            upper = conn.execute("select max(seq) from events").fetchone()[0]
            kind = None
            current_anchor = None
            observed = None
            if identity is not None and identity != current:
                kind = "journal_replaced"
            elif (upper or 0) < cursor:
                kind = "journal_rewound"
            elif cursor:
                observed = conn.execute(
                    f"select {_SOURCE_EVENT} from events where seq=?",
                    (_MAX_PAYLOAD, cursor),
                ).fetchone()
                if observed is not None:
                    current_anchor = self._anchor(observed)
                    if (
                        (standby_anchor is not None and current_anchor != standby_anchor)
                        or (
                            anchor is not None
                            and current_anchor != anchor
                            and self._anchor(observed, legacy_standby=True) != anchor
                        )
                    ):
                        kind = "journal_rewound"
            if kind is not None:
                cursor, current_anchor, observed = 0, None, None
            rows = conn.execute(
                f"select {_SOURCE_EVENT} from events where seq>? order by seq limit ?",
                (_MAX_PAYLOAD, cursor, _PAGE),
            ).fetchall()
        after = path.stat()
        if (after.st_dev, after.st_ino) != (stat.st_dev, stat.st_ino):
            raise ValueError("journal changed during observation")
        if rows:
            observed = rows[-1]
            current_anchor = self._anchor(observed)
        if observed is not None:
            # The previous observer names its columns explicitly on replacement.
            # Its next checkpoint therefore clears the optional precise digest.
            legacy = self._anchor(observed, legacy_standby=True)
            standby_anchor = current_anchor if legacy is not None else None
            anchor = legacy or current_anchor
        return (
            current,
            cursor,
            kind,
            anchor if not kind or rows else None,
            standby_anchor if not kind or rows else None,
            rows,
        )

    @staticmethod
    def _insert(conn, event, key):
        inserted = conn.execute(
            "insert into event(at,operation,stage,outcome,level,release,attempt,fingerprint) "
            "select ?,?,?,?,?,?,?,? where not exists(select 1 from event where fingerprint=?) "
            "returning seq",
            (*event, key, key),
        ).fetchone()
        if inserted:
            conn.execute(
                "insert into daily values(?,?,?,?,1) on conflict do update set total=total+1",
                (event[0][:10], *event[2:5]),
            )
        return inserted[0] if inserted else None

    def _gap(self, conn, kind, first=None, last=None):
        event = (self._now(), None, "history", "gap", "warning", None, None)
        # Gap markers need distinct ids even when the clock has not advanced.
        seq = conn.execute(
            "insert into event(at,operation,stage,outcome,level,release,attempt,fingerprint) "
            "values(?,?,?,?,?,?,?,?) returning seq",
            (*event, os.urandom(16).hex()),
        ).fetchone()[0]
        conn.execute("insert into gap values(?,?,?,?)", (seq, kind, first, last))

    def sync(self, journal: Path) -> str:
        """Consume at most one page without holding a source transaction during indexing."""
        with self._sync_lock:
            if self._disk()["state"] != "ready":
                self._health = "disk_unavailable", self._health[1]
                self._archive_state = "disk_unavailable"
                return "disk_unavailable"
            with closing(self._connect()) as conn:
                checkpoint = conn.execute(_SOURCE_CHECKPOINT).fetchone()
            identity, cursor, release, epoch, anchor, standby_anchor = checkpoint or (
                None,
                0,
                None,
                0,
                None,
                None,
            )
            try:
                current, cursor, gap_kind, observed_anchor, precise, rows = self._source_page(
                    journal, cursor, identity, anchor, standby_anchor
                )
            except (OSError, sqlite3.Error, ValueError):
                self._health = "unavailable", self._health[1]
                self._maintain_archive()
                return "unavailable"
            if rows or current != identity or gap_kind or (anchor, standby_anchor) != (observed_anchor, precise):
                with self._write() as conn:
                    actual = conn.execute(_SOURCE_CHECKPOINT).fetchone()
                    if actual != checkpoint:
                        return "catching_up"  # Another index writer already observed this page.
                    if gap_kind:
                        self._gap(conn, gap_kind)
                        epoch += 1
                        release = None
                    for sequence, at, operation, payload in rows:
                        if sequence > cursor + 1:
                            self._gap(conn, "journal_missing", cursor + 1, sequence - 1)
                            release = None
                        data = _json(payload)
                        event = _event(at, operation, data, release)
                        if event is None:
                            self._gap(conn, "event_unavailable", sequence, sequence)
                            release = None
                        else:
                            key = sha256(
                                f"{current}:{epoch}:{sequence}".encode()
                            ).hexdigest()
                            release = event[5]
                            # Stopped configuration receipts describe their own
                            # executable. They do not change the running release.
                            # Keep the shared source anchor in the predecessor's
                            # format so an inverse cannot look like a rewind.
                            if event[2] == "configuration" and _membership(data.get("outcome"), _ROUTE_CHANGES):
                                bound = data.get("release")
                                revision = _release(bound.get("commit")) if isinstance(bound, dict) else None
                                event = (*event[:3], data["outcome"], "info", revision, event[6])
                            self._insert(conn, event, key)
                        cursor = sequence
                    conn.execute(
                        "insert or replace into source(slot,identity,cursor,release,epoch,anchor,standby_anchor) "
                        "values(1,?,?,?,?,?,?)",
                        (current, cursor, release, epoch, observed_anchor, precise),
                    )
            self._journal = Path(journal).absolute()
            self._health = (
                ("catching_up" if len(rows) == _PAGE else "observed"),
                self._now(),
            )
            self._maintain_archive()
            return self._health[0]

    def _maintain_archive(self):
        try:
            self.archive_old()
        except (OSError, sqlite3.Error, ValueError, RuntimeError):
            self._archive_state = "unavailable"

    @staticmethod
    def _latest(conn):
        return conn.execute(
            "select coalesce((select seq from sqlite_sequence where name='event'),0)"
        ).fetchone()[0]

    @staticmethod
    def _rows(conn, sql, params):
        return [dict(row) for row in conn.execute(sql, params)]

    @staticmethod
    def _gaps(conn):
        return History._rows(conn, "select * from gap order by seq desc limit 100", ())

    def events(self, after: int):
        """Read up to 100 replay items, including an explicit marker for discarded ids."""
        after = _bounded_integer(after, 0, 2**63 - 1)
        with closing(self._connect()) as conn:
            conn.execute("begin")
            latest = self._latest(conn)
            if after > latest:
                return [self._replay_gap(latest, latest + 1, after)]
            rows = self._rows(
                conn,
                f"select {_COLUMNS} from event where seq>? order by seq limit ?",
                (after, _REPLAY),
            )
            gaps = {
                gap["seq"]: gap
                for gap in self._rows(
                    conn,
                    "select * from gap where seq>? and seq<=?",
                    (after, rows[-1]["seq"] if rows else after),
                )
            }
        items = []
        for row in rows:
            if row["seq"] > after + 1:
                items.append(
                    self._replay_gap(row["seq"] - 1, after + 1, row["seq"] - 1)
                )
            if row["seq"] in gaps:
                row["gap"] = gaps[row["seq"]]
            items.append(row)
            after = row["seq"]
        if not rows and after < latest:
            items.append(self._replay_gap(latest, after + 1, latest))
        return items[:_REPLAY]

    def _replay_gap(self, seq, first, last):
        return {
            "seq": seq,
            "at": self._now(),
            "operation": None,
            "stage": "history",
            "outcome": "gap",
            "level": "warning",
            "release": None,
            "gap": {"kind": "refresh_required", "first": first, "last": last},
        }

    def search(
        self,
        query="",
        level="",
        operation="",
        after=0,
        limit=100,
        *,
        since=None,
        until=None,
        stage="",
        outcome="",
    ):
        """Search active history using literal FTS terms and exact field filters."""
        after = _bounded_integer(after, 0, 2**63 - 1)
        limit = _bounded_integer(limit, 1, 100)
        match = _terms(query)
        sequence = "event_search.rowid" if match else "e.seq"
        predicates = [f"{sequence}>?"]
        params = [after]
        for name, value, allowed in (
            ("level", level, _LEVELS),
            ("stage", stage, _STAGES | {"history"}),
            ("outcome", outcome, _OUTCOMES),
        ):
            if value:
                if not _membership(value, allowed):
                    raise ValueError("invalid history filter")
                predicates.append(f"e.{name}=?")
                params.append(value)
        if operation:
            if not _id(operation):
                raise ValueError("invalid operation identity")
            predicates.append("e.operation=?")
            params.append(operation)
        for value, comparison in ((since, ">="), (until, "<")):
            if value is not None:
                normalized = _time(value)
                if normalized is None:
                    raise ValueError("invalid history time")
                predicates.append(f"e.at{comparison}?")
                params.append(normalized)
        if match:
            predicates.append("event_search match ?")
            params.append(match)
        source = (
            "event_search join event e on e.seq=event_search.rowid"
            if match
            else "event e"
        )
        selected = ",".join(f"e.{field}" for field in _COLUMNS.split(","))
        with closing(self._connect()) as conn:
            conn.execute("begin")
            items = self._rows(
                conn,
                f"select {selected} from {source} where "
                + " and ".join(predicates)
                + f" order by {sequence} limit ?",
                (*params, limit + 1),
            )
            more = len(items) > limit
            items = items[:limit]
            return {
                "items": items,
                "next_after": items[-1]["seq"] if more else None,
                "latest": self._latest(conn),
                "gaps": self._gaps(conn),
            }

    def inspect(self, outcome):
        """Return normalized occurrences for a failure class or local event id."""
        if isinstance(outcome, str) and re.fullmatch(r"[1-9][0-9]{0,18}", outcome):
            seq = _bounded_integer(int(outcome), 1, 2**63 - 1)
            with closing(self._connect()) as conn:
                row = conn.execute(
                    f"select {_COLUMNS} from event where seq=?", (seq,)
                ).fetchone()
            if row and row["level"] in {"error", "warning"}:
                return dict(row)
        elif _membership(
            outcome, _ERRORS | {"stopped_reconcile_original", "unknown", "gap"}
        ):
            with closing(self._connect()) as conn:
                result = self._rows(
                    conn,
                    f"select {_COLUMNS} from event where outcome=? order by seq desc limit 100",
                    (outcome,),
                )
            if result:
                return {"outcome": outcome, "items": result}
        raise LookupError("history outcome unavailable")

    def compare_releases(self, baseline_release, candidate_release):
        """Compare exact release observations in one active-index snapshot."""
        if (
            not _release(baseline_release)
            or not _release(candidate_release)
            or baseline_release == candidate_release
        ):
            raise ValueError("Two distinct recorded release revisions are required")

        sql = """
            select e.level,e.stage,e.outcome,count(*) as total,
                   min(e.at) as first_seen,max(e.at) as last_seen
            from event_search join event e on e.seq=event_search.rowid
            where event_search match ? and e.release=?
            group by e.level,e.stage,e.outcome
            order by total desc,e.stage,e.outcome,e.level
        """
        deadline = time.monotonic() + 0.35
        try:
            with closing(self._connect()) as conn:
                conn.set_progress_handler(
                    lambda: int(time.monotonic() > deadline), 1000
                )
                conn.execute("pragma query_only=on")
                conn.execute("begin")
                sides = {}
                for side, revision in (
                    ("baseline", baseline_release),
                    ("candidate", candidate_release),
                ):
                    groups = self._rows(conn, sql, (f'release:"{revision}"', revision))
                    counts = dict.fromkeys(("debug", "info", "warning", "error"), 0)
                    for group in groups:
                        counts[group["level"]] += group["total"]
                    sides[side] = {
                        "release": revision,
                        "first_seen": min(
                            (row["first_seen"] for row in groups), default=None
                        ),
                        "last_seen": max(
                            (row["last_seen"] for row in groups), default=None
                        ),
                        "total": sum(counts.values()) if groups else None,
                        "levels": counts if groups else None,
                        "incidents": [
                            {
                                key: group[key]
                                for key in ("level", "stage", "outcome", "total")
                            }
                            for group in groups
                            if group["level"] in ("warning", "error")
                        ][:8],
                    }
        except sqlite3.Error:
            raise RuntimeError("Release comparison unavailable") from None
        return sides

    def archive_old(self):
        """Atomically seal one bounded segment and remove its indexed rows."""
        self._require_disk()
        cutoff = (
            self._clock().astimezone(UTC) - timedelta(days=self.retention_days)
        ).isoformat(timespec="microseconds")
        with closing(self._connect()) as conn:
            due = conn.execute(
                "select 1 from event where at<? limit 1", (cutoff,)
            ).fetchone()
        if not due:
            self._archive_state = "ready"
            return None
        with self._write() as conn:
            rows = self._rows(
                conn,
                f"select {_COLUMNS} from event where at<? order by at,seq limit ?",
                (cutoff, _PAGE),
            )
            if not rows:
                return None
            rows.sort(key=lambda row: row["seq"])
            first, last = rows[0]["seq"], rows[-1]["seq"]
            ids = tuple(row["seq"] for row in rows)
            placeholders = ",".join("?" for _ in ids)
            gaps = {
                gap["seq"]: gap
                for gap in self._rows(
                    conn, f"select * from gap where seq in ({placeholders})", ids
                )
            }
            for row in rows:
                if row["seq"] in gaps:
                    row["gap"] = gaps[row["seq"]]
            content = self._jsonl(rows)
            compressed = gzip.compress(content, mtime=0)
            checksum = sha256(compressed).hexdigest()
            name = f"{first}-{last}-{checksum}.jsonl.gz"
            self._seal(name, compressed)
            conn.execute(
                "insert into segment values(?,?,?,?,?,?,'verified')",
                (name, checksum, first, last, len(rows), len(compressed)),
            )
            conn.executemany(
                "delete from event where seq=?", ((row["seq"],) for row in rows)
            )
            conn.execute("delete from daily where day<?", (cutoff[:10],))
        self._archive_state = "ready"
        return {
            "name": name,
            "sha256": checksum,
            "first": first,
            "last": last,
            "events": len(rows),
        }

    def _seal(self, name, compressed):
        final = self.archive / name
        temporary = self.archive / (name + "." + os.urandom(8).hex() + ".tmp")
        try:
            with os.fdopen(
                os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as stream:
                stream.write(compressed)
                stream.flush()
                os.fsync(stream.fileno())
            if not final.exists():
                os.replace(temporary, final)
            _private(final)
            with final.open("rb") as stream:
                if stream.read(len(compressed) + 1) != compressed:
                    raise ValueError("history archive differs from segment")
            descriptor = os.open(self.archive, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)

    def segment(self, name):
        """Verify and return a registered, bounded archive segment as JSONL bytes."""
        if not isinstance(name, str) or not re.fullmatch(
            r"[1-9][0-9]{0,18}-[1-9][0-9]{0,18}-[0-9a-f]{64}\.jsonl\.gz", name
        ):
            raise ValueError("invalid history segment")
        with closing(self._connect()) as conn:
            row = conn.execute(
                "select sha256,bytes from segment where name=?", (name,)
            ).fetchone()
        if row is None:
            raise LookupError("history segment unavailable")
        path = self.archive / name
        try:
            _private(path)
            with path.open("rb") as stream:
                compressed = stream.read(row["bytes"] + 1)
            if (
                len(compressed) != row["bytes"]
                or sha256(compressed).hexdigest() != row["sha256"]
            ):
                raise ValueError("history archive integrity failure")
            content = gzip.decompress(compressed)
        except (OSError, ValueError, EOFError):
            self._segment_integrity(name, "integrity_error")
            raise
        self._segment_integrity(name, "verified")
        return content

    def _segment_integrity(self, name, state):
        with self._write() as conn:
            conn.execute(
                "update segment set integrity=? where name=? and integrity<>?",
                (state, name, state),
            )

    @staticmethod
    def _jsonl(items):
        return b"".join(
            json.dumps(item, separators=(",", ":")).encode() + b"\n" for item in items
        )

    def export(self, **filters):
        """Export one matching JSONL page alongside its continuation cursor."""
        page = self.search(**filters)
        return self._jsonl(page["items"]), page["next_after"]

    def record_receipt(self, identity, action, state):
        """Persist an immutable administrative observation independently of retention."""
        if not (
            _id(identity)
            and _membership(action, _ACTIONS)
            and _membership(state, _STATES)
        ):
            raise ValueError("invalid administrative receipt")
        with self._write() as conn:
            conn.execute(
                "insert or ignore into receipt values(?,?,?,?)",
                (identity, action, state, self._now()),
            )
            receipt = conn.execute(
                "select * from receipt where id=?", (identity,)
            ).fetchone()
            if (receipt["action"], receipt["state"]) != (action, state):
                raise RuntimeError("administrative receipt identity already bound")
        return dict(receipt)

    def receipts(self):
        with closing(self._connect()) as conn:
            return self._rows(
                conn, "select * from receipt order by at desc,id desc limit 100", ()
            )

    def import_journalctl(self, stream):
        """Consume one bounded page of trusted journalctl JSON lines from a binary stream."""
        self._require_disk()
        imported = ignored = 0
        candidates = []
        for _ in range(_PAGE):
            line = stream.readline(_MAX_PAYLOAD + 1)
            if not line:
                break
            if len(line) > _MAX_PAYLOAD:
                raise ValueError("journalctl record exceeds import limit")
            record = _json(line)
            data = _json(record.get("MESSAGE"))
            cursor = record.get("__CURSOR")
            event = _event(data.get("at"), data.get("operation"), data, None)
            if (
                not isinstance(cursor, str)
                or not cursor.isascii()
                or not 1 <= len(cursor) <= 1024
                or event is None
            ):
                ignored += 1
                continue
            key = sha256(("journalctl:" + cursor).encode()).hexdigest()
            candidates.append((key, event))
        if candidates:
            with self._write() as conn:
                for key, event in candidates:
                    known = conn.execute(
                        "select 1 from imported where fingerprint=?", (key,)
                    ).fetchone()
                    if known:
                        ignored += 1
                    else:
                        self._insert(conn, event, key)
                        conn.execute("insert into imported values(?)", (key,))
                        imported += 1
        return {
            "imported": imported,
            "ignored": ignored,
            "more": imported + ignored == _PAGE,
        }

    def search_retained_stage(self, stage, *, authorized_scope, after=0, limit=100):
        """Search only custodian-authorized stage metadata, outside the general log scope.

        The trusted caller must independently authorize the caller, project, purpose,
        journal identity, operations, and disclosure of original marker sequences.
        Its callback returns (identity, project, tuples of marker, source, operation, issue, digest)
        on *each* call. Never take a scope or a callback from a client. No metadata
        is cached or indexed. No remote capability is implied by this helper.
        """
        if not _membership(stage, _RETAINED_STAGES):
            raise ValueError("invalid retained stage")
        after = _bounded_integer(after, 0, 2**63 - 1)
        limit = _bounded_integer(limit, 1, 100)
        unavailable = {"state": "unavailable", "items": [], "next_after": None}

        def scope():
            identity, project, allowed = authorized_scope()
            if not _id(project) or not isinstance(identity, str) or not isinstance(allowed, tuple):
                raise ValueError
            if not 0 < len(allowed) <= _PAGE:
                raise ValueError
            safe = {}
            for marker, source, operation, issue, digest in allowed:
                _bounded_integer(marker, 1, 2**63 - 1)
                _bounded_integer(source, 1, 2**63 - 1)
                if not _id(issue) or not _id(operation) or source in safe:
                    raise ValueError
                safe[source] = (marker, operation, issue, digest)
            return identity, project, safe

        try:
            identity, project, allowed = scope()
            with closing(self._connect()) as conn:
                conn.execute("begin")
                checkpoint = conn.execute(_SOURCE_CHECKPOINT).fetchone()
                if not checkpoint or checkpoint["identity"] != identity or checkpoint["epoch"]:
                    return unavailable
                slots = ",".join("?" for _ in allowed)
                gaps = self._rows(
                    conn,
                    "select g.* from gap g join event e on e.seq=g.seq "
                    "where e.stage='history' and e.outcome='gap' "
                    f"and g.kind='event_unavailable' and g.first=g.last and g.seq in ({slots})",
                    tuple(marker for marker, _, _, _ in allowed.values()),
                )
            if len(gaps) != len(allowed) or any(
                gap["first"] not in allowed
                or gap["seq"] != allowed[gap["first"]][0]
                or gap["first"] > checkpoint["cursor"]
                for gap in gaps
            ):
                return unavailable
            # An unsupported checkpoint event has a constant null projection.
            # It cannot establish a unique source anchor for a sensitive read.
            if (checkpoint["standby_anchor"] or checkpoint["anchor"]) in (
                None, sha256(b"null").hexdigest()
            ):
                return unavailable
            rows = self._classify_gaps(gaps, checkpoint, project=project, allowed=allowed)
            if not rows or len(rows) != len(allowed):
                return unavailable
            now = self._clock().astimezone(UTC)
            cutoff = now - timedelta(days=self.retention_days)
            redacted = []
            for source, at, operation, safe_stage in rows:
                if operation != allowed[source][1] or not cutoff <= datetime.fromisoformat(at) <= now:
                    return unavailable
                redacted.append((allowed[source][0], safe_stage))
            if scope() != (identity, project, allowed):
                return unavailable
        except (TypeError, ValueError, LookupError, OverflowError, RuntimeError, OSError, sqlite3.Error, AttributeError):
            return unavailable
        # Page only matching, disclosed marker numbers. No global cursor, count
        # or other project metadata is included in the result.
        matches = sorted(marker for marker, value in redacted if value == stage and marker > after)
        return {
            "state": "observed",
            "items": [{"marker": marker, "stage": stage} for marker in matches[:limit]],
            "next_after": matches[limit - 1] if len(matches) > limit else None,
        }

    def _classify_gaps(self, gaps, checkpoint, *, project=None, allowed=None):
        # Old markers contain no generation. Never join by sequence alone
        # after a rewind or when a different journal has replaced the source.
        candidates = {}
        for gap in gaps:
            gap["classification"] = "missing" if gap["kind"] == "journal_missing" else "unknown"
            if gap["kind"] == "event_unavailable" and gap["first"] == gap["last"]:
                candidates[gap["first"]] = gap
        path = self._journal
        if not candidates or path is None or not checkpoint or checkpoint["epoch"]:
            return
        try:
            stat = path.stat()
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.025)) as db:
                db.execute("begin")
                generations = db.execute("select generation from activation limit 2").fetchall()
                if len(generations) != 1:
                    return
                identity = sha256(f"{stat.st_dev}:{stat.st_ino}:{generations[0][0]}".encode()).hexdigest()
                if identity != checkpoint["identity"]:
                    return
                anchor = db.execute(
                    f"select {_SOURCE_EVENT} from events where seq=?",
                    (_MAX_PAYLOAD, checkpoint["cursor"]),
                ).fetchone()
                if not anchor or self._anchor(anchor) != (checkpoint["standby_anchor"] or checkpoint["anchor"]):
                    return
                slots = ",".join("?" for _ in candidates)
                rows = db.execute(
                    f"select {_SOURCE_EVENT} from events where seq in ({slots})",
                    (_MAX_PAYLOAD, *candidates),
                ).fetchall()
                if allowed is not None:
                    from .ops_retained import verify_originals

                    verify_originals(db, generations[0][0], project, allowed, rows)
            if not os.path.samestat(stat, path.stat()):
                return
        except (sqlite3.Error, OSError, ValueError):
            return
        retained = []
        for seq, at, operation, payload in rows:
            data = _json(payload)
            stage = data.get("stage")
            if _time(at) and stage in _RETAINED_STAGES:
                candidates[seq]["classification"] = "intentionally_excluded"
                # Preserve existing marker classification. A scoped search
                # additionally requires matching original identity and time.
                if _id(operation) and data.get("operation") == operation and data.get("at") == at:
                    retained.append((seq, _time(at), operation, stage))
        return retained

    def summary(self, *, before_gap=None, classify=False):
        """Read indexed, bounded trend and incident summaries plus local health."""
        now = self._clock().astimezone(UTC)
        today = now.date()
        week = (today - timedelta(days=6)).isoformat()
        month = (today - timedelta(days=29)).isoformat()
        with closing(self._connect()) as conn:
            conn.execute("begin")
            trends = self._rows(
                conn,
                "select day,level,sum(total) as total from daily where day between ? and ? "
                "group by day,level order by day,level",
                (month, today.isoformat()),
            )
            incidents = self._rows(
                conn,
                "select stage,outcome,sum(total) as total from daily "
                "where day between ? and ? and level='error' group by stage,outcome "
                "order by total desc,stage,outcome limit 50",
                (week, today.isoformat()),
            )
            segments = self._rows(
                conn, "select * from segment order by last desc limit 100", ()
            )
            archive_stats = dict(
                conn.execute(
                    "select count(*) as segments, coalesce(sum(bytes),0) as bytes,"
                    "coalesce(sum(integrity='integrity_error'),0) as failures from segment"
                ).fetchone()
            )
            checkpoint = conn.execute(_SOURCE_CHECKPOINT).fetchone()
            gap_total = conn.execute("select count(*) from gap").fetchone()[0]
            ceiling = 2**63 - 1 if before_gap is None else _bounded_integer(before_gap, 1, 2**63 - 1) - 1
            page = self._rows(conn, "select * from gap where seq<=? order by seq desc limit 101", (ceiling,))
            gaps = page[:100]
            latest = self._latest(conn)
            telemetry = self._metrics(conn, now)
            telemetry_exceptions = self._metrics(conn, now, exceptions_only=True)
        if classify:
            self._classify_gaps(gaps, checkpoint)
        state, last_sync = self._health
        return {
            "state": state,
            "last_sync": last_sync,
            "latest": latest,
            "gaps": gaps,
            "gap_total": gap_total,
            "next_before_gap": gaps[-1]["seq"] if len(page) > 100 else None,
            "retention_days": self.retention_days,
            "trends": trends,
            "incidents": incidents,
            "telemetry": telemetry,
            "telemetry_exceptions": telemetry_exceptions,
            "archives": segments,
            "archive_stats": archive_stats,
            "archive_state": "integrity_error"
            if archive_stats["failures"]
            else self._archive_state,
            "disk": self._disk(),
        }
