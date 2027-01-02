import json
import sqlite3
import sys
import unittest
from contextlib import closing
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from test_ops_history import NOW, OPERATION, RELEASE, SECRET, append, event, source

from uif.observability import envelope
from uif.ops_core import Core
from uif.ops_health import report
from uif.ops_history import History
from uif.ops_runtime import _launch, run


class IncidentTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = str(uuid4())
        self.journal = self.root / "state.db"
        source(self.journal)
        self.history = History(self.root / "history", clock=lambda: NOW)
        self.history.start_incidents(self.project)

    def items(self):
        return self.history.incidents(self.project)["items"]

    def consume(self, *rows):
        append(self.journal, *rows)
        self.history.sync(self.journal)
        self.history.observe_incidents(self.project)

    def poll(self, seq, second, outcome):
        return event(
            seq,
            at=NOW + timedelta(seconds=second),
            stage="poll",
            outcome=outcome,
            operation=None,
        )

    def accounting(self):
        from test_ops_history import GENERATION

        rows = []
        for seq, outcome in enumerate(("inference_intent", "inference_uncertain",
                                       "InferenceUncertain", "InferenceAccountingPending",
                                       "inference_denied", "confirmed"), 1):
            _, stamp, operation, raw = event(seq, at=NOW + timedelta(seconds=seq),
                                             outcome=outcome, stage="done" if seq == 6 else "build")
            data = dict(json.loads(raw), generation=GENERATION)
            if seq in (1, 2, 5):
                data.update(request_id=SECRET, model="fixture", endpoint="fixture", stage="correct")
            if seq == 5:
                data.update(action="provider_refusal_verified", receipt_sha256="b" * 64,
                            cost=0, http_status=503)
            rows.append((seq, stamp, operation, json.dumps(data)))
        issue = data["issue"]
        body = dict(stage="done", id=issue, op=operation, owner=GENERATION,
                    origin_project=self.project)
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("create table operations(id text,state text,body text)")
            db.execute("insert into operations values(?,'done',?)", (issue, json.dumps(body)))
        self.consume(*rows)
        core = object.__new__(Core)
        core.history, core.journal = self.history, self.journal
        core.project, core.revision = {"id": self.project}, RELEASE
        core.health = lambda: {"items": []}
        (alert,) = self.items()
        return core, alert, rows, body

    def test_verified_accounting_projection_is_read_only_and_idempotent(self):
        core, alert, rows, _ = self.accounting()
        for _ in range(2):
            report = core._dispatch(None, "get_health_report", {"finding": alert["id"]})
            self.assertEqual(report["incidents"]["items"], [])
            detail = report["investigation"]
            self.assertEqual(detail["incident"], dict(alert, state="signal_cleared",
                             recovered_at=(NOW + timedelta(seconds=5)).isoformat(timespec="microseconds"),
                             issue=json.loads(rows[0][3])["issue"]))
            self.assertEqual(detail["investigation"]["destination_recovery"], "unverified")
            self.assertNotIn(SECRET, json.dumps(report))
            self.assertEqual(self.items(), [alert])

    def test_usage_reconciliation_requires_original_claim(self):
        core, alert, rows, body = self.accounting()
        ref, receipt = "a" * 64, "b" * 64
        with closing(sqlite3.connect(self.journal)) as db, db:
            for seq, extra in ((2, {"lookup_digest": receipt}),
                               (5, {"outcome": "usage_verified", "receipt": receipt})):
                data = json.loads(rows[seq-1][3]) | extra | {"generation_digest": ref}
                db.execute("update events set data=? where seq=?", (json.dumps(data), seq))
            db.commit()
            self.assertEqual(core._investigate_incident(alert["id"])["incident"]["state"], "open")
            body["receipt_claims"] = {ref: [SECRET, receipt]}
            db.execute("update operations set body=?", (json.dumps(body),))
        self.assertEqual(core._investigate_incident(alert["id"])["incident"]["state"], "signal_cleared")

    def test_accounting_ambiguity_survives_done(self):
        core, alert, rows, body = self.accounting()
        with closing(sqlite3.connect(self.journal)) as db:
            for seq, change in (
                (1, None), (2, None), (3, dict(outcome="PublicationUncertain")),
                (4, dict(attempt=2)), (5, None), (5, dict(request_id="other")),
                (5, dict(generation="other")), (5, dict(model="other")),
                (5, dict(receipt_sha256="bad")), (5, dict(cost=False)),
                (5, dict(cost=1)), (5, dict(action="unconfirmed")),
                (5, dict(outcome="usage_verified")), (6, dict(outcome="LinearUncertain")),
                (0, dict(inference_pending={})), (0, dict(origin_project="other")),
            ):
                with self.subTest(seq=seq, change=change), db:
                    if not seq:
                        db.execute("update operations set body=?", (json.dumps(body | change),))
                    elif change is None:
                        db.execute("delete from events where seq=?", (seq,))
                    else:
                        data = json.loads(rows[seq-1][3]) | change
                        db.execute("update events set data=? where seq=?", (json.dumps(data), seq))
                    db.commit()
                    report = core._dispatch(None, "get_health_report", {"finding": alert["id"]})
                    self.assertEqual(report["incidents"]["items"], [alert])
                    self.assertEqual(report["investigation"]["incident"]["state"], "open")
                    db.execute("update operations set body=?", (json.dumps(body),))
                    db.execute("insert or replace into events values(?,?,?,?)", rows[seq-1])

    def test_duplicate_is_held_but_uncertain_accounting_is_immediate(self):
        self.consume(*(event(i, at=NOW + timedelta(seconds=i), outcome="DuplicateOutcome")
                       for i in (1, 2)))
        self.assertEqual(self.items(), [])
        self.consume(event(3, at=NOW + timedelta(seconds=3), outcome="InferenceAccountingPending"))
        (item,) = self.items()
        self.assertEqual(item["category"], "uncertain_effect")

    def test_repeated_failure_deduplicates_after_restart_and_clears_on_new_success(
        self,
    ):
        bad = "LinearRateLimited"
        self.consume(self.poll(1, -1, bad), self.poll(2, 1, bad), self.poll(3, 1, bad))
        self.assertEqual(self.items(), [])
        self.consume(self.poll(4, 2, bad))
        (incident,) = self.items()
        self.assertEqual(incident["category"], "linear_rate_limit")
        self.assertEqual(incident["observations"], 2)
        self.history = History(self.history.root, clock=lambda: NOW)
        self.history.start_incidents(self.project)
        self.history.observe_incidents(self.project)
        self.assertEqual(self.items(), [incident])
        self.consume(self.poll(5, 3, "success"), self.poll(6, 2, bad))
        self.assertEqual(self.items(), [])
        detail = self.history.investigate_incident(self.project, incident["id"])
        self.assertEqual(detail["incident"]["state"], "signal_cleared")
        self.assertEqual(detail["investigation"]["destination_recovery"], "unverified")
        self.assertIsNone(
            self.history.investigate_incident(str(uuid4()), incident["id"])
        )
        self.consume(self.poll(7, 4, bad), self.poll(8, 5, bad))
        self.assertEqual(self.items()[0]["id"], incident["id"])

    def test_uncertain_effect_retains_original_issue_correlation_after_journal_terminal(
        self,
    ):
        issue = str(uuid4())
        with closing(sqlite3.connect(self.journal)) as conn, conn:
            conn.execute("create table operations(id text, state text, body text)")
            conn.execute(
                "insert into operations values(?,?,?)",
                (issue, "done", json.dumps({"op": OPERATION, "private": SECRET})),
            )
        self.consume(
            self.poll(1, 1, "success"),
            event(
                2,
                at=NOW + timedelta(seconds=2),
                stage="push",
                outcome="PublicationUncertain",
            ),
            event(3, at=NOW + timedelta(seconds=3), stage="done", outcome="success"),
        )
        (incident,) = self.items()
        core = Core(
            self.journal,
            RELEASE,
            {"id": self.project, "repository": "maldous/uif"},
            self.history,
            Mock(),
            Mock(),
            Mock(),
        )
        core.health = Mock(side_effect=RuntimeError(SECRET))
        observed = core.call(
            {"actor": "local", "human": True, "role": "operator"},
            "get_health_report",
            {"finding": incident["id"]},
        )
        detail = observed["investigation"]
        self.assertEqual(detail["incident"]["state"], "open")
        self.assertEqual(detail["incident"]["issue"], issue)
        self.assertEqual(detail["evidence"]["operation"], OPERATION)
        self.assertEqual(detail["evidence"]["revision"], RELEASE)
        self.assertEqual(detail["evidence"]["event"]["outcome"], "PublicationUncertain")
        self.assertEqual(detail["corrective_action"]["effect"], "unattempted")
        sentry = next(
            check for check in detail["next_checks"] if check["tool"] == "get_sentry"
        )
        reported = json.loads(
            envelope(
                RELEASE, "push", "publication_uncertain", OPERATION, "production"
            ).splitlines()[-1]
        )
        self.assertEqual(
            sentry["arguments"]["correlation"], reported["tags"]["correlation"]
        )
        self.assertNotIn(SECRET, json.dumps(observed))
        core.sources.call.assert_not_called()

    def test_imported_and_prearming_events_are_historical_only(self):
        fresh = event(1, at=NOW + timedelta(seconds=1), outcome="PublicationUncertain")
        replay = {"MESSAGE": fresh[-1], "__CURSOR": "test"}
        self.history.import_journalctl(BytesIO(json.dumps(replay).encode() + b"\n"))
        self.history.observe_incidents(self.project)
        self.assertEqual(self.items(), [])
        self.consume(
            event(1, at=NOW - timedelta(seconds=1), outcome="PublicationUncertain")
        )
        self.assertEqual(self.items(), [])

    def test_listener_failure_leaves_existing_observer_available_until_coordinator_stops(
        self,
    ):
        for failure in ("create_app", "serve"):
            with self.subTest(failure=failure):
                self._observe_despite_http_failure(failure)

    def _observe_despite_http_failure(self, failure):
        stop = Event()
        observer = Event()
        listener = Event()

        def observe(_, coordinator_stop):
            observer.set()
            coordinator_stop.wait(2)

        def fail(*_):
            raise OSError("address already in use")

        def record(stage, _):
            if stage == "operations_http":
                listener.set()

        transport = SimpleNamespace(create_app=Mock(), serve=Mock())
        setattr(transport, failure, fail)
        with (
            patch.dict(sys.modules, {"uif.ops_http": transport}),
            patch("uif.ops_runtime.observe", observe),
            patch("uif.ops_runtime._failure", record),
        ):
            thread = Thread(
                target=run,
                args=(
                    self.root / "ops",
                    self.journal,
                    {"id": self.project},
                    RELEASE,
                    self.root,
                    12345,
                    [],
                    stop,
                ),
                daemon=True,
            )
            thread.start()
            try:
                self.assertTrue(observer.wait(2))
                self.assertTrue(listener.wait(2))
                self.assertFalse(stop.is_set())
                self.assertTrue(thread.is_alive())
            finally:
                stop.set()
                thread.join(2)
            self.assertFalse(thread.is_alive())

    def test_failed_bundle_only_starts_local_observation_after_valid_configuration(
        self,
    ):
        directory = self.root / "coordinator"
        directory.mkdir(mode=0o700)
        config = self.root / "operations.json"
        options = {
            "release": RELEASE,
            "manifest": "b" * 64,
            "port": 9991,
            "origins": ["http://localhost:9991"],
            "read_only": True,
        }
        config.touch(mode=0o600)
        stop = Event()
        seen = []

        def observe(core, coordinator_stop):
            seen.append((core, coordinator_stop))
            coordinator_stop.set()

        with (
            patch.object(sys, "dont_write_bytecode", True),
            patch(
                "uif.ops_bundle.verify", side_effect=OSError("bundle unavailable")
            ) as verify,
            patch("uif.ops_runtime.observe", side_effect=observe),
            patch("uif.ops_runtime._remote") as remote,
            patch("uif.ops_runtime._failure"),
        ):
            config.write_text(json.dumps(dict(options, read_only=False)))
            _launch(config, directory, RELEASE, {"id": self.project}, stop, False)
            self.assertEqual(seen, [])
            verify.assert_not_called()
            config.write_text(json.dumps(options))
            _launch(config, directory, RELEASE, {"id": self.project}, stop, False)
            verify.assert_called_once()
            remote.assert_not_called()
        ((core, observer_stop),) = seen
        self.assertIs(observer_stop, stop)
        self.assertIsNone(core.controls)
        self.assertIsNone(core.chat)
        self.assertFalse((core.history.root.parent / "auth").exists())
        self.assertFalse((core.history.root.parent / "receipts").exists())

    def test_incident_cursor_preserved_during_disk_and_source_outages(self):
        append(
            self.journal,
            event(1, at=NOW + timedelta(seconds=1), outcome="PublicationUncertain"),
        )
        self.assertEqual(self.history.sync(self.journal), "observed")
        before = self.history.incidents(self.project)
        with patch.object(self.history, "_disk", return_value={"state": "low"}):
            with self.assertRaisesRegex(RuntimeError, "disk reserve"):
                self.history.observe_incidents(self.project)
            self.assertEqual(self.history.sync(self.journal), "disk_unavailable")
            self.history.observe_incidents(self.project)
        self.assertEqual(
            self.history.incidents(self.project), dict(before, state="disk_unavailable")
        )
        self.assertEqual(self.history.sync(self.root / "missing"), "unavailable")
        self.history.observe_incidents(self.project)
        self.assertEqual(
            self.history.incidents(self.project), dict(before, state="unavailable")
        )
        self.assertEqual(self.history.sync(self.journal), "observed")
        self.history.observe_incidents(self.project)
        (incident,) = self.items()
        self.assertEqual(incident["observations"], 1)

    def test_health_recurs_after_a_successful_scan_stops_advancing(self):
        def sample(second, last_scan, *, signals=()):
            now = NOW + timedelta(seconds=second)
            stamp = (NOW + timedelta(seconds=last_scan)).isoformat()
            status = {
                "release": RELEASE,
                "observed_at": now.isoformat(),
                "last_sync": stamp,
                "disk_free": 2**31,
                "history": "observing",
            }
            health = report(
                status,
                {"state": "observed", "last_sync": now.isoformat()},
                {"items": []},
                signals=signals,
                now=now,
            )
            self.history.sample_health(health, project=self.project)

        sample(61, 0)
        (intake,) = self.items()
        sample(62, 62)
        self.assertEqual(self.items(), [])
        sample(
            123,
            62,
            signals=[
                {
                    "kind": "sentry",
                    "state": "regression",
                    "observed_at": (NOW + timedelta(seconds=123)).isoformat(),
                    "valid_until": (NOW + timedelta(seconds=180)).isoformat(),
                    "payload": SECRET,
                }
            ],
        )
        incidents = {row["category"]: row for row in self.items()}
        self.assertEqual(incidents["intake_freshness"]["id"], intake["id"])
        self.assertEqual(incidents["sentry_health"]["outcome"], "Regression")
        self.assertNotIn(SECRET, json.dumps(incidents))

    def test_only_overdue_retries_in_current_intake_become_incidents(self):
        stamp = NOW.isoformat()
        status = {
            "state": "current",
            "release": RELEASE,
            "observed_at": stamp,
            "last_sync": stamp,
            "disk_free": 2**31,
            "history": "observing",
        }
        delayed = {
            "operation": OPERATION,
            "issue": str(uuid4()),
            "stage": "push",
            "error": "WorkerError",
            "retry_at": NOW.timestamp() - 121,
        }
        for op, intake_state in (
            (dict(delayed, error="Hold"), "current"),
            (delayed, "stale"),
            (delayed, "current"),
        ):
            health = report(
                dict(status, state=intake_state),
                {"state": "observed", "last_sync": stamp},
                {"items": [op]},
                now=NOW,
            )
            self.history.sample_health(health, project=self.project)
            if op["error"] == "Hold" or intake_state == "stale":
                self.assertEqual(self.items(), [])
        (retry,) = self.items()
        self.assertEqual(retry["category"], "overdue_retry")
        self.assertEqual(retry["issue"], delayed["issue"])
