"""Offline contracts for the stopped journal route configuration change."""

import json
import sqlite3
from subprocess import CompletedProcess
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from uif import route_change, service
from uif.engine import Hold, Journal, digest
from uif.worker import CapacityError
from uif.writer_handover import startup_witness


def uid(value):
    return str(UUID(int=value))


TIME = "2026-01-01T00:00:00+00:00"
EARLIEST = "2026-01-01T00:00:01+00:00"
RELEASE = {"commit": "a" * 40, "tree": "b" * 40, "uif.pyz": "c" * 64}
TABLES = ("activation", "excluded", "operations", "builds", "portfolio_scan", "events")
STOPPED = "MainPID=0\nControlPID=0\nActiveState=inactive\nSubState=dead\nJob=\n"
RUNNING = "MainPID=975\nControlPID=0\nActiveState=active\nSubState=running\nJob=\n"


class RouteChangeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.window = self.root / "operations-window.json"
        self.state = self.root / "state"
        self.previous = {
            "binding": {
                "viewer_id": uid(1), "creator_ids": [uid(2)], "project_id": uid(3),
                "workspace_id": uid(4), "team_id": uid(5),
            },
            "publisher": {"repository": "example/coordinator"},
            "exclusive_custody": True,
            "intake_enabled": True,
            "startup_fence": True,
            "service_release": False,
            "routes": [{"project_id": uid(6), "admit_after": TIME}],
            "inference_routes": [["fixture/a:free", "fixture/zero"], ["fixture/b:free", "fixture/zero"]],
        }
        self.current = deepcopy(self.previous)
        self.current["routes"].append({"project_id": uid(7), "admit_after": EARLIEST})
        self.verify = Mock(return_value=TIME)
        self.release = RELEASE
        self.observation = None
        self.enterContext(patch("uif.route_change.stamp", return_value=TIME))
        self.manager = self.enterContext(patch("subprocess.run", return_value=CompletedProcess([], 0, STOPPED, "")))
        self.journal = Journal(self.state, self.previous, bootstrap=True)
        (self.state / "owner.lock").chmod(0o600)
        self.addCleanup(lambda: self.journal.close() if self.journal is not None else None)
        self.journal.activate({"server_time": TIME, "cursor": TIME, "existing_ids": [uid(8)]})
        self.generation = self.journal.generation
        self.held = {
            "id": uid(9), "op": uid(10), "created": TIME, "stage": "new",
            "attempt": 0, "effects": {}, "error": "Hold", "failures": 1, "retry_at": 5,
        }
        self.done = {
            "id": uid(11), "op": uid(12), "created": TIME, "stage": "done", "attempt": 1,
            "owner": self.generation,
            "effects": {
                "evidence": {"observed": TIME, "author": uid(1)},
                "done_write": {"observed": TIME, "actor": uid(1)},
            },
        }
        self.record(self.held)
        self.record(self.done)
        with self.journal.db as db:
            db.execute("insert into builds values (?,?,?,?)", (uid(12), 1, "recorded-scope", "{ }"))
            db.execute("create table portfolio_scan (singleton integer primary key, body text)")
            db.execute("insert into portfolio_scan values (1, '{ }')")
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch("uif.engine.stamp", return_value=TIME))
        self.journal.event(self.done, stage="done", outcome="confirmed")

    def record(self, op):
        with self.journal.db as db:
            db.execute(
                "insert or replace into operations values (?,?,?)",
                (op["id"], op["stage"], json.dumps(op, indent=2)),
            )

    def snapshot(self):
        return {
            name: self.journal.db.execute(f"select * from {name} order by rowid").fetchall()
            for name in TABLES
        }

    def migrate(self, previous=None, current=None):
        return route_change.change(
            self.journal,
            previous if previous is not None else self.previous,
            current if current is not None else self.current,
            self.window, self.verify,
            release=self.release, before_commit=lambda: None, startup=self.observation,
        )

    def reverse(self, destination=None):
        return self.migrate(self.current, self.previous if destination is None else destination)

    def assert_refused(self, action):
        before = self.snapshot()
        key = self.journal.key
        with self.assertRaises((Hold, CapacityError)):
            action()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.journal.key, key)

    def event(self, **fields):
        self.journal.event({}, **fields)

    def startup(self, **changes):
        self.event(**({
            "stage": "startup", "outcome": "running", "admission": "fenced",
            "source": RELEASE, "pid": 975, "invocation": "d" * 32,
        } | changes))
        row = self.snapshot()["events"][-1]
        self.observation = startup_witness(self.journal.db, row[0], "d" * 32)

    def test_forward_changes_only_configuration_and_appends_receipt(self):
        before = self.snapshot()
        result = self.migrate()
        after = self.snapshot()
        self.verify.assert_called_once_with()
        current_key = digest(self.current)
        self.assertEqual(result["generation"], self.generation)
        self.assertEqual(result["configuration"], current_key)
        self.assertEqual(result["additional_routes"], 2)
        self.assertEqual(result["sequence"], after["events"][-1][0])
        self.assertEqual(result["sha256"], digest(after["events"][-1]))
        self.assertEqual(after["activation"], [(current_key, *before["activation"][0][1:])])
        for name in ("excluded", "operations", "builds", "portfolio_scan"):
            self.assertEqual(after[name], before[name], name)
        self.assertEqual(after["events"][:-1], before["events"])
        event = json.loads(after["events"][-1][3])
        self.assertEqual(event["outcome"], "routes_added")
        self.assertEqual(event["previous"], digest(self.previous))
        self.assertEqual(event["current"], current_key)
        self.assertEqual(event["generation"], self.generation)

    def test_inverse_restores_exact_previous_configuration_after_one_fenced_startup(self):
        before = self.snapshot()
        self.migrate()
        self.journal.close()
        self.journal = Journal(self.state, self.current)
        self.startup()
        forward = self.snapshot()
        self.verify.reset_mock()
        result = self.reverse()
        after = self.snapshot()
        self.verify.assert_not_called()
        self.assertEqual(result["configuration"], digest(self.previous))
        self.assertEqual(result["generation"], self.generation)
        self.assertEqual(after | {"events": before["events"]}, before)
        self.assertEqual(after["events"][:-1], forward["events"])
        self.assertEqual(json.loads(after["events"][-1][3])["outcome"], "routes_reversed")
        self.assert_refused(self.reverse)

    def test_inverse_requires_same_executable_and_owner_startup_witness(self):
        self.migrate()
        self.release = RELEASE | {"uif.pyz": "f" * 64}
        self.assert_refused(self.reverse)
        self.release = RELEASE
        self.startup()
        original = self.observation
        for changed in (None, original | {"seq": original["seq"] + 1},
                        original | {"sha256": "0" * 64}, original | {"invocation": "e" * 32}):
            with self.subTest(witness=changed):
                self.observation = changed
                self.assert_refused(self.reverse)
        self.observation = original
        self.reverse()

    def test_different_startup_artifact_is_not_the_approved_successor(self):
        self.migrate()
        self.startup(source=RELEASE | {"uif.pyz": "f" * 64})
        self.assert_refused(self.reverse)

    def test_inference_only_and_combined_append_then_exact_inverse(self):
        original = self.snapshot()
        for routes in (self.previous["routes"], self.current["routes"]):
            current = deepcopy(self.previous | {"routes": routes})
            current["inference_routes"].append(["fixture/c:free", "fixture/other"])
            with self.subTest(additional_projects=len(routes) - 1):
                forward = self.migrate(current=current)
                self.assertEqual(forward["configuration"], digest(current))
                self.assertEqual(forward["additional_routes"], len(routes))
                readbacks = self.verify.call_count
                wrong = deepcopy(self.previous)
                wrong["inference_routes"].pop()
                self.assert_refused(lambda: self.migrate(current, wrong))
                result = self.migrate(current, self.previous)
                self.assertEqual(result["configuration"], digest(self.previous))
                self.assertEqual(self.snapshot() | {"events": original["events"]}, original)
                self.assertEqual(self.verify.call_count, readbacks)

    def test_first_inference_allowlist_restores_absent_key_on_exact_inverse(self):
        prior_journal = self.journal
        self.addCleanup(prior_journal.close)
        previous = {key: value for key, value in self.previous.items() if key != "inference_routes"}
        self.journal = Journal(self.root / "initial-inference", previous, bootstrap=True)
        (self.journal.root / "owner.lock").chmod(0o600)
        self.journal.activate({"server_time": TIME, "cursor": TIME, "existing_ids": []})
        with self.journal.db as db:
            db.execute("create table portfolio_scan (singleton integer primary key, body text)")
        initial = self.snapshot()
        current = previous | {"inference_routes": [["fixture/c:free", "fixture/other"]]}
        self.migrate(previous, current)
        self.assert_refused(lambda: self.migrate(current, previous | {"inference_routes": []}))
        self.migrate(current, previous)
        self.assertEqual(self.snapshot() | {"events": initial["events"]}, initial)
        self.verify.assert_called_once_with()

    def test_inference_pairs_reject_malformed_duplicate_and_replaced_values(self):
        original = self.previous["inference_routes"]
        for pairs in (
            [["fixture/paid", "fixture/zero"]],
            original + [["fixture/c:free"]],
            original + [["fixture/c:free", ""]],
            original + original[:1],
            [["fixture/changed:free", "fixture/zero"], original[1], ["fixture/c:free", "fixture/zero"]],
            list(reversed(original)) + [["fixture/c:free", "fixture/zero"]],
            [["fixture/changed:free", "fixture/zero"], original[1]],
        ):
            with self.subTest(pairs=pairs):
                candidate = self.previous | {"inference_routes": pairs}
                self.assert_refused(lambda: self.migrate(current=candidate))
        self.verify.assert_not_called()

    def test_mixed_project_and_inference_route_directions_are_refused(self):
        original = self.previous["inference_routes"]
        cases = (
            self.current | {"inference_routes": original[:1]},
            self.previous | {"routes": [], "inference_routes": original + [["fixture/c:free", "fixture/zero"]]},
        )
        for candidate in cases:
            with self.subTest(candidate=candidate):
                self.assert_refused(lambda: self.migrate(current=candidate))
        self.verify.assert_not_called()

    def test_unit_must_be_stopped_before_and_after_verification(self):
        for observation in (RUNNING, STOPPED.replace("Job=\n", "Job=7\n"), STOPPED.replace("Job=\n", "")):
            with self.subTest(observation=observation):
                self.manager.return_value.stdout = observation
                self.assert_refused(self.migrate)
        self.verify.assert_not_called()

        def service_started_during_readback():
            self.manager.return_value.stdout = RUNNING
            return TIME

        self.manager.return_value.stdout = STOPPED
        self.verify.side_effect = service_started_during_readback
        self.assert_refused(self.migrate)
        self.verify.assert_called_once_with()
        self.manager.assert_called_with(
            ["/usr/bin/systemctl", "--user", "show", "--all", "uif.service",
             "-p", "ActiveState,SubState,MainPID,ControlPID,Job"],
            check=True, capture_output=True, text=True, timeout=15,
        )

    def test_replaced_lock_inode_refuses_before_and_after_verification(self):
        lock = self.state / "owner.lock"
        original = self.state / "original.lock"

        def replace_lock():
            lock.rename(original)
            lock.touch(mode=0o600)
            return TIME

        replace_lock()
        self.assert_refused(self.migrate)
        self.verify.assert_not_called()
        original.replace(lock)
        self.verify.side_effect = replace_lock
        self.assert_refused(self.migrate)
        self.verify.assert_called_once_with()

    def test_rejects_configuration_substitution_and_route_prefix_change(self):
        for key, value in (("service_release", True), ("startup_fence", False), ("debug", True)):
            with self.subTest(key=key):
                self.assert_refused(lambda: self.migrate(current=self.current | {key: value}))
        changed = deepcopy(self.current)
        changed["routes"][0]["project_id"] = uid(90)
        self.assert_refused(lambda: self.migrate(current=changed))
        self.assert_refused(lambda: self.migrate(previous=self.previous | {"debug": True}))
        self.verify.assert_not_called()
        self.migrate()
        self.assert_refused(lambda: self.reverse(self.previous | {"routes": []}))

    def test_server_time_requires_one_full_second_for_each_new_route(self):
        early = deepcopy(self.current)
        early["routes"].append({"project_id": uid(91), "admit_after": "2026-01-01T00:00:00.999+00:00"})
        self.assert_refused(lambda: self.migrate(current=early))
        self.verify.assert_called_once_with()
        self.migrate()
        self.assertEqual(self.verify.call_count, 2)

    def test_window_aborts_forward_and_inverse_including_a_late_file(self):
        self.window.symlink_to(self.root / "absent-receipt")
        self.assert_refused(self.migrate)
        self.verify.assert_not_called()
        self.window.unlink()

        def opens_during_readback():
            self.window.touch()
            return TIME

        self.verify.side_effect = opens_during_readback
        self.assert_refused(self.migrate)
        self.window.unlink()
        self.verify.side_effect = None
        self.migrate()
        self.window.touch()
        self.assert_refused(self.reverse)

    def test_active_and_uncertain_originals_prevent_forward(self):
        changed = (
            self.held | {"stage": "build"},
            self.held | {"inference_pending": {"request_id": "unknown"}},
            self.held | {"effects": {"done_write": {"submission_boundary": TIME}}},
            self.done | {"stage": "canceled", "effects": {"push": {"submission_boundary": TIME}}},
        )
        for op in changed:
            with self.subTest(stage=op["stage"], op=op["op"]):
                self.record(op)
                self.assert_refused(self.migrate)
                self.record(self.held if op["id"] == self.held["id"] else self.done)
        self.verify.assert_not_called()

    def test_original_or_event_drift_during_remote_readbacks_keeps_prior_configuration(self):
        modified = self.held | {"failures": 2}

        def change_operation():
            self.record(modified)

        observed = None
        for mutation in (change_operation, self.startup):
            with self.subTest(mutation=mutation.__name__):
                def altered_during_readback():
                    nonlocal observed
                    mutation()
                    observed = self.snapshot()
                    return TIME

                self.verify.side_effect = altered_during_readback
                with self.assertRaises(Hold):
                    self.migrate()
                self.assertEqual(self.snapshot(), observed)
                self.assertEqual(self.journal.key, digest(self.previous))
            self.record(self.held)

    def test_subsequent_scan_or_non_fenced_startup_prevents_inverse(self):
        self.migrate()
        prior = self.snapshot()
        with self.journal.db as db:
            db.execute("update activation set scans=scans+1")
        self.assert_refused(self.reverse)
        with self.journal.db as db:
            db.execute("update activation set scans=?", (prior["activation"][0][-1],))
        self.startup(admission="ordinary")
        self.assert_refused(self.reverse)

    def test_inverse_requires_unchanged_originals_after_the_route_receipt(self):
        self.migrate()
        self.startup()
        changes = (
            (
                "update operations set body=? where id=?",
                (json.dumps(self.held | {"retry_at": 6}), self.held["id"]),
                "update operations set body=? where id=?",
                (json.dumps(self.held, indent=2), self.held["id"]),
            ),
            ("insert into excluded values (?)", (uid(13),), "delete from excluded where id=?", (uid(13),)),
            (
                "update builds set body=? where operation=?", ("{}", self.done["op"]),
                "update builds set body=? where operation=?", ("{ }", self.done["op"]),
            ),
            (
                "update portfolio_scan set body=?", ("{}",),
                "update portfolio_scan set body=?", ("{ }",),
            ),
        )
        for modify, values, restore, original in changes:
            with self.subTest(table=modify.split()[1]):
                with self.journal.db as db:
                    db.execute(modify, values)
                self.assert_refused(self.reverse)
            with self.journal.db as db:
                db.execute(restore, original)
        self.verify.assert_called_once_with()

    def test_failure_after_receipt_insert_rolls_back_the_same_key_transaction(self):
        before = self.snapshot()
        append = route_change._append

        def fail_after_insert(*args):
            append(*args)
            raise sqlite3.OperationalError("fixture before transaction commit")

        with patch.object(route_change, "_append", side_effect=fail_after_insert):
            with self.assertRaises(sqlite3.OperationalError):
                self.migrate()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.journal.key, digest(self.previous))

    def test_managed_entrypoint_uses_bound_readbacks_and_preserves_the_original_lock(self):
        self.journal.close()
        self.journal = None
        self.fixture_config("delivery.previous.json", self.previous)
        self.fixture_config("github-app.json", {})
        tracker = Mock()
        tracker.server_time.return_value = TIME
        publisher, additional = Mock(), Mock()
        routes = tuple({"binding": {"project_id": row["project_id"]}} for row in self.current["routes"])
        policy = Mock()
        with (
            patch.multiple(
                service, ROOT=self.state, CONFIG=self.root,
                release=Mock(return_value=RELEASE),
                configuration=Mock(return_value=(self.current, policy)),
                credential=Mock(return_value="synthetic"),
                enrollment=Mock(return_value=self.current["binding"]),
                linear_tracker=Mock(return_value=tracker),
                additional_routes=Mock(return_value=routes),
                project_publishers=Mock(return_value=(additional, additional)),
                verify_route_inputs=Mock(),
                exclusive=Mock(), GitHubPublisher=Mock(return_value=publisher),
            ),
            patch("uif.github_app.GitHubApp"),
            patch.object(service.os, "umask"),
        ):
            result = service.run("configure-routes")
            service.exclusive.assert_called_once_with()
            self.assertEqual(service.verify_route_inputs.call_count, 2)
        self.assertEqual(result["generation"], self.generation)
        tracker.validate.assert_any_call(self.current["binding"])
        for row in routes:
            tracker.validate.assert_any_call(row["binding"])
        self.assertEqual(tracker.validate.call_count, 3)
        tracker.server_time.assert_called_once_with(self.current["binding"])
        publisher._repository.assert_called_once_with(write=True)
        publisher._rules.assert_called_once_with()
        self.assertEqual(additional._repository.call_count, 2)
        self.assertEqual(additional._rules.call_count, 2)
        self.journal = Journal(self.state, self.current)
        self.assertEqual(self.journal.active(), [self.held])

    def fixture_config(self, name, value):
        destination = self.root / name
        destination.write_text(json.dumps(value))
        destination.chmod(0o600)
