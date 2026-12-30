from contextlib import redirect_stdout
from datetime import UTC, datetime
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock
from uuid import uuid4

from uif.engine import Journal, Hold
from uif.ops_core import Core
from uif.ops_runtime import Listener, options, observe, remote_options


PRIVATE_MARKER = "PRIVATE SOURCE PAYLOAD"


def fixture(root):
    with redirect_stdout(StringIO()):
        journal = Journal(root, {}, bootstrap=True)
        at = datetime.now(UTC).isoformat()
        journal.activate(dict(server_time=at, cursor=at, existing_ids=[str(uuid4())]))
        with journal.db:
            journal.db.execute("update activation set scans=7,last_sync=?", (at,))
            op = dict(
                op=str(uuid4()),
                id=str(uuid4()),
                stage="review",
                attempt=1,
                created=at,
                title=PRIVATE_MARKER,
                effects={"test": PRIVATE_MARKER},
            )
            journal.db.execute(
                "insert into operations values(?,?,?)",
                (op["id"], op["stage"], json.dumps(op)),
            )
        journal.event(op, stage="review", outcome="success", detail=PRIVATE_MARKER)
    return journal, op


class SharedContract(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.journal, self.op = fixture(self.root)
        self.addCleanup(self.journal.close)
        self.actor = dict(actor="local", human=True, role="operator")
        self.project = dict(
            id=str(uuid4()),
            name="Operations",
            enrolled=True,
            repository="sample/product",
        )
        self.core = Core(
            self.root / "state.db",
            "a" * 40,
            self.project,
            Mock(),
            Mock(),
            Mock(),
            Mock(),
        )
        self.core.sources.call.return_value = {"items": []}

    def test_journal_holds_are_visible_without_disclosing_arbitrary_errors(self):
        for reason in ("Hold", "DuplicateOutcome", "InferenceAccountingPending",
                       "TransitionWriterUnavailable", PRIVATE_MARKER):
            self.journal.save(dict(self.op, error=reason))
            (record,) = self.core.operations(self.op["id"])["items"]
            self.assertEqual(record["error"], "Other" if reason == PRIVATE_MARKER else reason)
            self.assertNotIn(PRIVATE_MARKER, json.dumps(record))

    def test_observer_baseline_is_retained_and_missing_is_not_recovery(self):
        from uif.ops_history import History

        self.core.sources.health_signals.return_value = []
        history = self.core.history = History(self.root / "observations")
        history.sync(self.core.journal)
        with self.journal.db:
            self.journal.db.execute("update activation set last_sync=null")
        original = self.core.health()
        finding = original["items"][0]["id"]
        history.sample_health(original)
        history.sample_health(original)
        self.core.history = History(history.root)

        def compare(identity):
            return self.core.call(
                self.actor, "get_health_report", {"finding": identity}
            )

        self.assertEqual(compare(finding)["comparison"], "insufficient_evidence")
        self.assertEqual(compare(finding)["baseline"]["samples"], 2)
        with self.journal.db:
            self.journal.db.execute(
                "update activation set last_sync='2000-01-01T00:00:00+00:00'"
            )
        late = self.core.health()
        history.sample_health(late)
        attention = late["items"][0]["id"]
        self.assertEqual(compare(attention)["comparison"], "same_condition")
        with self.journal.db:
            from datetime import timedelta

            repeated = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
            self.journal.db.execute("update activation set last_sync=?", (repeated,))
        self.assertEqual(compare(attention)["comparison"], "insufficient_evidence")
        self.core.revision = "c" * 40
        with self.journal.db:
            self.journal.db.execute(
                "update activation set last_sync=?", (datetime.now(UTC).isoformat(),)
            )
        result = compare(attention)
        self.assertEqual(result["comparison"], "now_current")
        self.assertEqual(result["baseline"]["release"], "a" * 40)
        self.assertNotIn(PRIVATE_MARKER, json.dumps(result))
        self.assertEqual(compare("0" * 20)["comparison"], "no_sample")
        with self.assertRaises(ValueError):
            compare("invalid")

    def test_correspondence(self):
        status = self.core.call(self.actor, "get_system_status", {})
        self.assertEqual(
            (status["scans"], status["active"], status["excluded"]), (7, 1, 1)
        )
        response = self.core.call(self.actor, "list_operations", {})
        self.assertNotIn("PRIVATE", json.dumps(response))
        record = self.core.call(
            self.actor, "get_issue_status", dict(issue=self.op["id"])
        )
        self.assertIn("linear", record)
        record.pop("linear")
        self.assertEqual(response["items"], [record])
        self.assertEqual(record["operation"], self.op["op"])
        self.assertEqual(
            self.core.projects()["items"], [dict(self.project, state="unknown")]
        )
        self.core.sources.call.return_value = {
            "items": [dict(self.project, state="held", holds=["owner"])]
        }
        self.assertEqual(self.core.projects()["items"][0]["holds"], ["owner"])
        self.core.sources.call.return_value = dict(self.project, state="held")
        self.project["repository"] = "sample/product"
        self.assertEqual(
            self.core.call(
                self.actor, "get_project_status", {"project": self.project["id"]}
            )["state"],
            "held",
        )
        with self.journal.db:
            self.journal.db.execute("update activation set last_sync=NULL")
        self.assertEqual(self.core.status()["state"], "stale")
        self.assertEqual(
            self.journal.db.execute("select count(*) from events").fetchone()[0], 1
        )

    def test_catalog_requires_human_admin(self):
        admin = dict(self.actor, role="admin")
        name = "get_admin_catalog"
        for actor in (self.actor, dict(admin, human=False, scopes=[name])):
            with self.assertRaises(PermissionError):
                self.core.call(actor, name, {})
        items = self.core.call(admin, name, {})["items"]
        self.assertEqual(len(items), 29)
        self.assertTrue(all(not i["connected"] and not i["authorized"] for i in items))

    def test_history_summary_scope_does_not_grant_release_comparison(self):
        name = "compare_history_releases"
        args = dict(baseline_release="a" * 40, candidate_release="b" * 40)
        self.core.history.summary.return_value = {"state": "observed"}
        self.core.history.compare_releases.return_value = {
            "baseline": {},
            "candidate": {},
        }
        summary_reader = dict(self.actor, human=False, scopes=["get_history"])
        self.assertEqual(
            self.core.call(summary_reader, "get_history", {}), {"state": "observed"}
        )
        with self.assertRaises(PermissionError):
            self.core.call(summary_reader, name, args)
        self.core.history.compare_releases.assert_not_called()
        self.assertEqual(
            self.core.call(self.actor, name, args), {"baseline": {}, "candidate": {}}
        )
        self.core.history.compare_releases.assert_called_once_with(**args)
        local_reader = dict(self.actor, human=False, scopes=[name])
        self.assertEqual(
            self.core.call(local_reader, name, args), {"baseline": {}, "candidate": {}}
        )

    def test_exact_permissions(self):
        for name in (
            "restart_uif",
            "drain_delivery",
            "prepare_issue",
            "get_audit_history",
        ):
            with self.assertRaises(PermissionError):
                self.core.call(self.actor, name, {})
        for name in ("get_system_status", "confirm_action"):
            actor = dict(
                self.actor, human=False, role="admin", scopes=["confirm_action"]
            )
            with self.assertRaises(PermissionError):
                self.core.call(actor, name, {})
        with self.assertRaises(PermissionError):
            self.core.call(self.actor, "ask", dict(project="other", question="Why?"))
        with self.assertRaises(ValueError):
            self.core.call(self.actor, "get_system_status", {"extra": 1})
        for limit in (0, True, -1, 101, "100"):
            with self.assertRaises(ValueError):
                self.core.call(self.actor, "search_logs", dict(limit=limit))
        self.core.controls.confirm.assert_not_called()

    def test_listener_off_or_untrusted(self):
        path = self.root / "operations.json"
        listener = Listener()
        listener.start(path, self.root, "a" * 40, {}, None)
        self.assertIsNone(listener.thread)
        listener.close()
        config = dict(
            release="a" * 40,
            manifest="b" * 64,
            port=9931,
            read_only=True,
            origins=["http://localhost:9931"],
        )
        path.touch(mode=0o600)
        path.write_text(json.dumps(config))
        self.assertEqual(options(path, "a" * 40), config)
        for change in (
            dict(read_only=False),
            dict(origins=["https://example.org"]),
            dict(port=80),
            dict(release="c" * 40),
        ):
            path.write_text(json.dumps(config | change))
            with self.assertRaises(Hold):
                options(path, "a" * 40)

    def test_remote_scope_has_no_live_issue_fallback(self):
        actor = dict(
            actor="observer",
            role="operator",
            human=False,
            remote=True,
            scopes=["get_issue_status"],
        )
        for uid in (self.op["id"], str(uuid4())):
            if uid == self.op["id"]:
                self.assertEqual(
                    self.core.call(actor, "get_issue_status", dict(issue=uid))[
                        "operation"
                    ],
                    self.op["op"],
                )
            else:
                with self.assertRaises(LookupError):
                    self.core.call(actor, "get_issue_status", dict(issue=uid))
        self.core.sources.call.assert_not_called()
        path = self.root / "remote.json"
        path.touch(mode=0o600)
        path.write_text(
            json.dumps(
                dict(
                    release="a" * 40,
                    port=9910,
                    issuer="example",
                    audience="sample",
                    origin="sample",
                    email="identity",
                )
            )
        )
        with self.assertRaises(Hold):
            remote_options(path, "a" * 40, 9910)
        with self.assertRaises(Hold):
            remote_options(path, "c" * 40, 9911)
        self.assertEqual(remote_options(path, "a" * 40, 9911)[0], 9910)

    def test_observation_failure_does_not_own_poll(self):
        self.core.history.sync.side_effect = OSError("PRIVATE")
        stop = Event()
        with redirect_stdout(StringIO()) as output:
            worker = Thread(target=observe, args=(self.core, stop))
            worker.start()
            try:
                for _ in range(50):
                    if self.core.history_error:
                        break
                    time.sleep(0.01)
                self.assertEqual(self.core.history_error, "unavailable")
                self.assertEqual(self.core.status()["scans"], 7)
            finally:
                stop.set()
                worker.join(1)
        self.assertNotIn("PRIVATE", output.getvalue())
