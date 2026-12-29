"""Reconcile observable Linear membership in the existing delivery journal."""

from datetime import UTC, datetime
from hashlib import sha256
import json
import sqlite3
from threading import Event, Thread

from .tracker import LinearConflict, LinearRateLimited


def reconcile(journal, read_inventory, *, stopped=lambda: False):
    """Persist a bounded observation without holding the writer during the read."""
    try:
        result = read_inventory()
        state = result["state"]
        current = state in {"observed", "incomplete"}
        if current:
            scope = result["scope"]
            roster = {
                project["id"]: {
                    "name_digest": sha256((project["name"] or "").encode()).hexdigest(),
                    "archived": project["archived"],
                    "issue_read_grant": project["permissions"]["linear_issues"],
                }
                for project in result["items"]
            }
    except LinearRateLimited:
        state, current = "rate_limited", False
    except LinearConflict:
        state, current = "invalidated", False
    except (OSError, LookupError, RuntimeError, TypeError, ValueError):
        state, current = "unavailable", False
    timestamp = datetime.now(UTC).isoformat()
    with journal.writer:
        if stopped():
            return
        with journal.connection() as db, db:
            db.execute("""create table if not exists portfolio_scan (
                singleton integer primary key check(singleton = 1), body text not null
            )""")
            row = db.execute("select body from portfolio_scan where singleton=1").fetchone()
            previous = json.loads(row[0]) if row else {}
            snapshot = dict(previous, state=state, checked_at=timestamp)
            if current:
                before = previous.get("roster") if previous.get("scope") == scope else None
                changes = None
                if before is not None:
                    common = roster.keys() & before.keys()
                    changes = {
                        "added": len(roster.keys() - before.keys()),
                        "no_longer_visible": len(before.keys() - roster.keys()),
                        "renamed": sum(roster[key]["name_digest"] != before[key]["name_digest"] for key in common),
                        "archived": sum(roster[key]["archived"] and not before[key]["archived"] for key in common),
                        "restored": sum(before[key]["archived"] and not roster[key]["archived"] for key in common),
                        "issue_read_grant_changed": sum(
                            roster[key]["issue_read_grant"] != before[key].get("issue_read_grant")
                            for key in common
                        ),
                    }
                snapshot.update(scope=scope, roster=roster, observed_at=timestamp, changes=changes)
            db.execute(
                """insert into portfolio_scan values (1, ?)
                   on conflict(singleton) do update set body=excluded.body""",
                (json.dumps(snapshot),),
            )


class ScanObserver:
    """One observation in flight, triggered by the existing intake scan."""

    def __init__(self, journal, read_inventory, on_failure):
        self._journal = journal
        self._read_inventory = read_inventory
        self._on_failure = on_failure
        self._closed = Event()
        self._thread = None

    def scanned(self):
        # Callers are the journal owner. Overlapping scans share the in-flight
        # observation and never create a queue or a second intake scheduler.
        if self._closed.is_set() or self._thread is not None and self._thread.is_alive():
            return
        try:
            thread = Thread(target=self._observe, name="portfolio-observation", daemon=True)
            thread.start()
            self._thread = thread
        except Exception as error:
            self._on_failure(error)

    def _observe(self):
        try:
            reconcile(self._journal, self._read_inventory, stopped=self._closed.is_set)
        except Exception as error:
            self._on_failure(error)

    def close(self):
        self._closed.set()
        # Wait only for a journal write already in progress. The outbound read
        # holds no journal lock, and a late result cannot enter custody again.
        with self._journal.writer:
            pass


def scan_status(read):
    """Expose freshness and aggregate changes without disclosing lost projects."""
    try:
        rows = read("select body from portfolio_scan where singleton=1")
        result = json.loads(rows[0][0])
        if result["state"] in {"observed", "incomplete"}:
            age = datetime.now(UTC) - datetime.fromisoformat(result["checked_at"])
            if not 0 <= age.total_seconds() <= 60:
                result["state"] = "stale"
        return {key: result.get(key) for key in ("state", "checked_at", "observed_at", "changes")}
    except (RuntimeError, LookupError, TypeError, ValueError, sqlite3.Error):
        return {"state": "unavailable", "checked_at": None, "observed_at": None, "changes": None}
