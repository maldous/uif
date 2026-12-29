"""Optional, bounded Sentry envelope delivery for the isolated Python zipapp."""

import http.client
import json
import math
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Lock, Thread
from uuid import UUID, uuid4

from .ops_controls import private_directory, private_file

# Never pass arbitrary fields, exception text, or local variables to the transport.
_STAGES = {
    "poll",
    "new",
    "associate",
    "started",
    "build",
    "review",
    "push",
    "pr",
    "merge",
    "destination",
    "evidence",
    "done_write",
}
_ERRORS = {
    "LinearError": "tracker",
    "LinearRateLimited": "tracker_throttled",
    "LinearUncertain": "tracker_uncertain",
    "WorkerError": "worker",
    "CapacityError": "capacity",
    "InferenceUncertain": "inference_uncertain",
    "PublicationError": "publication",
    "PublicationUnavailable": "publication_unavailable",
    "PublicationUncertain": "publication_uncertain",
    "Uncertain": "uncertain",
    "TimeoutError": "timeout",
    "OperationalError": "storage",
    "OSError": "system",
    "RuntimeError": "runtime",
}
_DSN = re.compile(
    r"https://([0-9a-f]{32})@(o[1-9][0-9]{0,19}\.ingest(?:\.us)?\.sentry\.io)/([1-9][0-9]{0,19})"
)


def correlation_id(operation):
    return sha256(UUID(operation).bytes).hexdigest()[:16]


def envelope(
    revision, stage, reason, operation, environment, *, component="coordinator"
):
    """Build a single error event from closed vocabularies and a release SHA."""
    tags = {"component": component, "stage": stage, "reason": reason}
    if operation:
        tags["correlation"] = correlation_id(operation)
    event = {
        "event_id": uuid4().hex,
        "timestamp": datetime.now(UTC).isoformat(),
        "level": "error",
        "platform": "python",
        "environment": environment,
        "release": revision,
        "message": f"UIF {stage} {reason}",
        "fingerprint": ["uif", stage, reason]
        if component == "coordinator"
        else ["uif", component, stage, reason],
        "tags": tags,
    }
    parts = ({"event_id": event["event_id"]}, {"type": "event"}, event)
    return b"".join(
        json.dumps(part, separators=(",", ":")).encode() + b"\n" for part in parts
    )


def submit(endpoint, body):
    """One TLS request. Do not follow redirects, read response bodies or retry."""
    key, host, project = endpoint
    connection = http.client.HTTPSConnection(host, timeout=3)
    try:
        connection.request(
            "POST",
            f"/api/{project}/envelope/",
            body,
            {
                "Content-Type": "application/x-sentry-envelope",
                "X-Sentry-Auth": f"Sentry sentry_version=7, sentry_key={key}",
            },
        )
        with connection.getresponse() as response:
            limited = response.getheader("X-Sentry-Rate-Limits")
            return response.status, limited, response.getheader("Retry-After")
    finally:
        connection.close()


def cooldown(status, limits, retry):
    # Respect the longest advertised pause, even for a different category.
    if status == 429 or limits or retry:
        try:
            values = [math.ceil(float(retry or 0))]
            if limits:
                values.extend(
                    math.ceil(float(v.split(":", 1)[0])) for v in limits.split(",")
                )
            return max(3600, *values)
        except (ValueError, OverflowError):
            return 86400
    return 0 if 200 <= status < 300 else 3600


class EmissionBudget:
    """One private SQLite reservation shared by coordinator and owner-local CLI."""

    def __init__(self, directory, *, clock=time.time):
        self.directory = directory
        self.clock = clock

    @contextmanager
    def _db(self):
        directory = private_directory(self.directory)
        path = directory / "sentry-emission.db"
        os.close(private_file(path))
        with closing(sqlite3.connect(path, timeout=0.2)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS sentry_attempts(
                event TEXT PRIMARY KEY, project TEXT NOT NULL, fingerprint TEXT NOT NULL,
                qualification INTEGER NOT NULL, at REAL NOT NULL, state TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS sentry_cooldowns(
                project TEXT PRIMARY KEY, until REAL NOT NULL)""")
            yield db

    def reserve(self, project, fingerprint, qualification, event):
        with self._db() as db:
            now = self.clock()
            since = now - 86400
            db.execute("DELETE FROM sentry_attempts WHERE at < ?", (now - 7 * 86400,))
            db.execute("DELETE FROM sentry_cooldowns WHERE until <= ?", (now,))
            if db.execute(
                "SELECT 1 FROM sentry_cooldowns WHERE project IN (?, '*')", (project,)
            ).fetchone():
                return "cooldown"
            if db.execute(
                "SELECT 1 FROM sentry_attempts WHERE project=? AND fingerprint=? AND at>?",
                (project, fingerprint, since),
            ).fetchone():
                return "duplicate"
            if (
                db.execute(
                    "SELECT count(*) FROM sentry_attempts WHERE project=? AND at>?",
                    (project, since),
                ).fetchone()[0]
                >= 6
            ):
                return "project_budget"
            if (
                qualification
                and db.execute(
                    "SELECT count(*) FROM sentry_attempts WHERE qualification=1 AND at>?",
                    (since,),
                ).fetchone()[0]
                >= 3
            ):
                return "qualification_budget"
            if db.execute(
                "SELECT 1 FROM sentry_attempts WHERE project=? AND state='submitted' AND at>?",
                (project, now - 60),
            ).fetchone():
                return "busy"
            db.execute(
                "INSERT INTO sentry_attempts VALUES(?,?,?,?,?,'submitted')",
                (event, project, fingerprint, qualification, now),
            )
            return "submitted"

    def finish(self, event, state, delay, *, shared=False):
        with self._db() as db:
            row = db.execute(
                "SELECT project FROM sentry_attempts WHERE event=? AND state='submitted'",
                (event,),
            ).fetchone()
            if row is None:
                raise ValueError("Original Sentry submission is unavailable")
            db.execute(
                "UPDATE sentry_attempts SET state=? WHERE event=?", (state, event)
            )
            if delay:
                db.execute(
                    """INSERT INTO sentry_cooldowns VALUES(?,?) ON CONFLICT(project)
                    DO UPDATE SET until=max(until,excluded.until)""",
                    ("*" if shared else row[0], self.clock() + delay),
                )


def send_bounded(
    endpoint,
    body,
    budget,
    fingerprint,
    *,
    qualification=False,
    transport=submit,
    authorized=None,
):
    """Reserve and persist one possible send, then settle its transport evidence."""
    event = json.loads(body.split(b"\n", 1)[0])["event_id"]
    try:
        reservation = budget.reserve(endpoint[2], fingerprint, qualification, event)
    except (OSError, sqlite3.Error):
        return {"state": "budget_unavailable"}
    if reservation != "submitted":
        return {"state": reservation}

    state, delay, shared = "uncertain", 3600, False
    try:
        if authorized is not None and authorized() is not True:
            state, delay = "denied", 0
        else:
            status, limits, retry = transport(endpoint, body)
            if 200 <= status < 300:
                state = "accepted"
            elif status == 429:
                state = "rate_limited"
            elif status < 500:
                state = "rejected"
            delay = cooldown(status, limits, retry)
            shared = bool(status == 429 or limits or retry)
    except (OSError, ValueError, http.client.HTTPException):
        # Transport failures leave the original attempt consumed without replay.
        state = "uncertain"
    try:
        budget.finish(event, state, delay, shared=shared)
    except (OSError, sqlite3.Error, ValueError):
        state = "uncertain"
    return {"state": state, "event_id": event}


class Reporter:
    """At most one delivery in flight, no queue, no retry or shutdown wait."""

    def __init__(
        self, dsn, revision, *, transport=submit, clock=time.monotonic, budget=None
    ):
        match = _DSN.fullmatch(dsn)
        if not match or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("Invalid reporting configuration")
        self.endpoint = match.groups()
        self.revision = revision
        self.transport = transport
        self.clock = clock
        self.budget = budget
        self.lock = Lock()
        self.last = {}
        self.next_send = 0
        self.busy = False

    def __call__(self, event):
        try:
            if event.get("action") not in ("recheck_original", "bounded_backoff"):
                return
            stage = event["stage"]
            reason = _ERRORS.get(event["outcome"])
            if stage not in _STAGES or not reason:
                return
            with self.lock:
                now = self.clock()
                if (
                    self.busy
                    or now < self.next_send
                    or now < self.last.get((stage, reason), 0)
                ):
                    return
                body = envelope(
                    self.revision, stage, reason, event.get("operation"), "production"
                )
                self.last[stage, reason] = now + 86400
                self.next_send = now + 3600
                self.busy = True
                try:
                    Thread(
                        target=self._deliver,
                        args=(body, f"uif:{stage}:{reason}"),
                        daemon=True,
                    ).start()
                except Exception:
                    self.busy = False
        except Exception:
            # Telemetry never changes the original operation or its retry policy.
            return

    def _deliver(self, body, fingerprint):
        delay = 3600
        try:
            if self.budget is None:
                delay = cooldown(*self.transport(self.endpoint, body))
            else:
                send_bounded(
                    self.endpoint,
                    body,
                    self.budget,
                    fingerprint,
                    transport=self.transport,
                )
        except Exception:
            pass
        finally:
            with self.lock:
                self.next_send = max(self.next_send, self.clock() + delay)
                self.busy = False


def configured(read, directory, revision):
    try:
        return Reporter(read(directory / "sentry.dsn"), revision, budget=owner_budget())
    except Exception:
        return None


def owner_budget():
    return EmissionBudget(Path.home() / ".local/state/uif/sentry")
