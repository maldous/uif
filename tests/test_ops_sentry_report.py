import json
import sqlite3
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

from uif import observability
from uif.ops_sentry_report import main, report


class AgentSentryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.config = self.home / ".config/uif"
        self.config.mkdir(mode=0o700, parents=True)
        self.state = self.home / ".local/state/uif/sentry"
        self.now = 1750000000
        self.key = "a" * 32
        self.project = str(uuid4())
        self.revision = "b" * 40
        self.budget = observability.EmissionBudget(self.state, clock=lambda: self.now)
        self.transport = Mock(return_value=(200, None, None))
        self.routes = {}
        for component in ("101", "102", "103", "104"):
            self.routes[component] = {
                "organization": "42",
                "release": self.revision,
                "environment": "staging",
                "checks": ["tool", "source", "test"],
                "qualification": True,
            }
            self.write(
                f"sentry-agent-{component}.dsn",
                f"https://{self.key}@o42.ingest.us.sentry.io/{component}",
            )
        self.write_grants()

    def write(self, filename, content):
        path = self.config / filename
        path.write_text(content)
        path.chmod(0o600)

    def write_grants(self):
        self.write(
            "sentry-agent-reporting.json",
            json.dumps({"projects": {self.project: self.routes}}),
        )

    def report(self, component="101", check="tool", outcome="failed", **kwargs):
        args = {
            "project": self.project,
            "component": component,
            "check": check,
            "outcome": outcome,
        }
        return report(
            self.config, self.budget, transport=self.transport, **(args | kwargs)
        )

    def test_closed_payload_scope_and_health(self):
        operation = str(uuid4())
        self.assertEqual(self.report(outcome="healthy"), {"state": "healthy"})
        self.assertEqual(self.report(check="deployment"), {"state": "denied"})
        with self.assertRaises(ValueError):
            self.report(outcome="please send raw failure")
        with self.assertRaises(PermissionError):
            self.report(component="999")
        self.transport.assert_not_called()

        accepted = self.report(operation=operation)
        self.assertEqual(accepted["state"], "accepted")
        endpoint, body = self.transport.call_args.args
        self.assertEqual(endpoint, (self.key, "o42.ingest.us.sentry.io", "101"))
        payload = json.loads(body.splitlines()[2])
        self.assertEqual(payload["event_id"], accepted["event_id"])
        self.assertEqual(payload["environment"], "staging")
        self.assertEqual(payload["release"], self.revision)
        self.assertEqual(payload["level"], "error")
        self.assertEqual(
            payload["tags"].keys(), {"component", "stage", "reason", "correlation"}
        )
        for value in (operation, self.project, self.key, str(self.home)):
            self.assertNotIn(value.encode(), body)
        self.assertEqual(self.report(operation=str(uuid4())), {"state": "duplicate"})

    def test_durable_per_project_and_shared_qualification_caps(self):
        for check in ("tool", "source", "test"):
            for outcome in ("failed", "timed_out"):
                self.assertEqual(
                    self.report(check=check, outcome=outcome)["state"], "accepted"
                )
        self.budget = observability.EmissionBudget(self.state, clock=lambda: self.now)
        self.assertEqual(
            self.report(outcome="unavailable"), {"state": "project_budget"}
        )
        for component in ("102", "103", "104"):
            result = self.report(component, "qualification", "controlled_test")
            self.assertEqual(result["state"], "accepted")
            self.assertEqual(
                json.loads(self.transport.call_args.args[1].splitlines()[2])[
                    "environment"
                ],
                "test",
            )
        self.now += 1
        self.assertEqual(
            self.report("101", "qualification", "controlled_test"),
            {"state": "project_budget"},
        )
        self.now += 86400
        for component in ("101", "102", "103"):
            self.assertEqual(
                self.report(component, "qualification", "controlled_test")["state"],
                "accepted",
            )
        self.assertEqual(
            self.report("104", "qualification", "controlled_test"),
            {"state": "qualification_budget"},
        )
        self.assertEqual(self.report("104")["state"], "accepted")

    def test_failures_conserve_original_attempt_and_never_retry(self):
        self.transport.side_effect = TimeoutError(
            "credential and URI must stay private"
        )
        receipt = self.report()
        self.assertEqual(receipt["state"], "uncertain")
        self.assertEqual(self.report(check="source"), {"state": "cooldown"})
        self.now += 3600
        self.assertEqual(self.report(), {"state": "duplicate"})
        self.transport.assert_called_once()
        with closing(sqlite3.connect(self.state / "sentry-emission.db")) as db:
            self.assertEqual(
                db.execute("SELECT event,state FROM sentry_attempts").fetchall(),
                [(receipt["event_id"], "uncertain")],
            )

    def test_quota_signal_is_shared_with_new_coordinator_budget(self):
        self.transport.return_value = (429, "7200:error:organization:quota", None)
        self.assertEqual(self.report()["state"], "rate_limited")
        with patch.object(Path, "home", return_value=self.home):
            reporter = observability.configured(
                Mock(return_value=f"https://{self.key}@o42.ingest.us.sentry.io/102"),
                self.config,
                self.revision,
            )
        reporter.budget.clock = lambda: self.now
        self.assertEqual(
            reporter.budget.reserve("102", "uif:poll:timeout", False, uuid4().hex),
            "cooldown",
        )
        self.now += 7200
        self.transport.return_value = (200, None, None)
        self.assertEqual(self.report("102")["state"], "accepted")

    def test_revoked_grant_fences_transport_after_reservation(self):
        reserve = self.budget.reserve

        def revoke(*args):
            state = reserve(*args)
            self.routes["101"]["checks"] = ["source"]
            self.write_grants()
            return state

        with patch.object(self.budget, "reserve", side_effect=revoke):
            self.assertEqual(self.report()["state"], "denied")
        self.transport.assert_not_called()

    def test_parallel_reservations_admit_only_one_in_flight_send(self):
        def candidate(number):
            budget = observability.EmissionBudget(self.state, clock=lambda: self.now)
            return budget.reserve("101", f"test:{number}", False, uuid4().hex)

        with ThreadPoolExecutor(max_workers=3) as pool:
            reservations = list(pool.map(candidate, range(12)))
        self.assertEqual(reservations.count("submitted"), 1)
        self.assertEqual(reservations.count("busy"), 11)

    def test_owner_cli_requires_exact_credential_and_opt_in(self):
        argv = [
            "ops_sentry_report",
            "qualification",
            "--project",
            self.project,
            "--component",
            "101",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch.object(Path, "home", return_value=self.home),
        ):
            self.routes["101"]["qualification"] = False
            self.write_grants()
            self.assertEqual(main(), {"state": "denied"})
            self.routes["101"]["qualification"] = True
            self.write_grants()
            self.write(
                "sentry-agent-101.dsn",
                f"https://{self.key}@o43.ingest.us.sentry.io/101",
            )
            self.assertEqual(main(), {"state": "denied"})
            (self.config / "sentry-agent-reporting.json").unlink()
            self.assertEqual(main(), {"state": "disabled"})
        self.assertFalse(self.state.exists())
