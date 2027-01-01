"""Read-only journal continuity and claim-specific acceptance across restarts."""

import json
import sqlite3
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import ClassVar
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from tools.operations import continuity
from uif.ops_core import Core, JournalBusy
from uif.ops_uat import AcceptanceSource


def database_error(code):
    error = sqlite3.OperationalError("private fixture detail")
    error.sqlite_errorcode = code
    return error


class ReadOnlyBusyTests(TestCase):
    def setUp(self):
        self.core = Core(Path("/fixture"), "a" * 40, {}, None, None, None, None)

    def test_only_status_reopens_read_only_after_busy(self):
        first, last = Mock(), Mock()
        first.execute.return_value.fetchall.side_effect = database_error(
            sqlite3.SQLITE_BUSY
        )
        last.execute.return_value.fetchall.return_value = [(9, None, 1, 0)]
        with patch("uif.ops_core.sqlite3.connect", side_effect=[first, last]) as opened:
            self.assertEqual(self.core.status()["scans"], 9)
        self.assertEqual(opened.call_count, 2)
        for call, db in zip(opened.call_args_list, [first, last]):
            self.assertEqual(call.args, ("file:///fixture?mode=ro",))
            self.assertTrue(call.kwargs["uri"])
            self.assertLessEqual(call.kwargs["timeout"], 0.25)
            self.assertEqual(
                db.execute.call_args_list[0].args, ("pragma query_only=on",)
            )
            db.close.assert_called_once_with()

    def test_no_general_retry_or_error_disclosure(self):
        cases = [
            (self.core.operations, sqlite3.SQLITE_BUSY, 1),
            (self.core.status, sqlite3.SQLITE_BUSY, 2),
            (self.core.status, sqlite3.SQLITE_LOCKED, 1),
            (self.core.status, sqlite3.SQLITE_INTERRUPT, 1),
            (self.core.status, sqlite3.SQLITE_IOERR, 1),
        ]
        for read, code, expected in cases:
            with (
                self.subTest(read=read.__name__, code=code),
                patch(
                    "uif.ops_core.sqlite3.connect", side_effect=database_error(code)
                ) as connect,
            ):
                with self.assertRaisesRegex(
                    RuntimeError, "^Journal observation unavailable$"
                ):
                    read()
                self.assertEqual(connect.call_count, expected)

    def test_second_connection_only_uses_remaining_budget(self):
        with (
            patch("uif.ops_core.time.monotonic", side_effect=[10, 10, 10.28]),
            patch(
                "uif.ops_core.sqlite3.connect",
                side_effect=database_error(sqlite3.SQLITE_BUSY),
            ) as opened,
            self.assertRaises(RuntimeError),
        ):
            self.core.status()
        self.assertEqual(opened.call_count, 2)
        self.assertAlmostEqual(opened.call_args.kwargs["timeout"], 0.07)

    def test_only_busy_display_may_use_recent_unmodified_observation(self):
        actor = {"actor": "fixture", "role": "operator", "human": True}

        def read():
            return self.core.call(actor, "get_system_status", {})

        sample = {"scans": 3, "observed_at": "original", "state": "current"}
        busy = JournalBusy("busy")
        with (
            patch.object(
                self.core,
                "status",
                side_effect=[busy, sample, busy, busy, busy, busy, OSError("other")],
            ),
            patch(
                "uif.ops_core.time.monotonic",
                side_effect=[8, 10, 10.2, 10.4, 11.3, 12, 12.1, 12.2, 13],
            ),
        ):
            with self.assertRaises(JournalBusy):
                read()
            first = read()
            first["scans"] = 7
            stale = read()
            self.assertEqual(
                stale,
                {
                    "scans": 3,
                    "observed_at": "original",
                    "state": "stale",
                    "observation": "journal_busy",
                },
            )
            stale["scans"] = 8
            self.assertEqual(read()["scans"], 3)
            with self.assertRaises(JournalBusy):
                read()
            with self.assertRaises(JournalBusy):
                self.core.status()
            with self.assertRaises(OSError):
                read()

    def test_delayed_result_cannot_overwrite_later_observation(self):
        def earlier():
            with patch.object(self.core, "status", return_value={"scans": 9}):
                self.core._display_status()
            return {"scans": 8}

        with (
            patch.object(self.core, "status", side_effect=earlier),
            patch("uif.ops_core.time.monotonic", side_effect=[1, 1.1]),
        ):
            self.assertEqual(self.core._display_status()["scans"], 8)
        with (
            patch.object(self.core, "status", side_effect=JournalBusy()),
            patch("uif.ops_core.time.monotonic", return_value=2),
        ):
            self.assertEqual(self.core._display_status()["scans"], 9)

    def test_scheduler_delay_is_not_sqlite_contention(self):
        with (
            patch.object(self.core, "status", return_value={"scans": 8}),
            patch("uif.ops_core.time.monotonic", return_value=1),
        ):
            self.core._display_status()
        with (
            patch("uif.ops_core.sqlite3.connect") as connect,
            patch("uif.ops_core.time.monotonic", side_effect=[1.1, 1.1, 1.6, 1.6]),
            self.assertRaises(RuntimeError) as error,
        ):
            self.core._display_status()
        connect.assert_not_called()
        self.assertNotIsInstance(error.exception, JournalBusy)

    def test_conflicting_concurrent_scan_order_requires_fresh_read(self):
        def earlier():
            with patch.object(self.core, "status", return_value={"scans": 8}):
                self.core._display_status()
            return {"scans": 9}

        with (
            patch.object(self.core, "status", side_effect=earlier),
            patch("uif.ops_core.time.monotonic", side_effect=[1, 1.1]),
        ):
            self.assertEqual(self.core._display_status()["scans"], 9)
        with (
            patch.object(self.core, "status", side_effect=JournalBusy()),
            patch("uif.ops_core.time.monotonic", return_value=2),
            self.assertRaises(JournalBusy),
        ):
            self.core._display_status()

    def test_inflight_third_reader_cannot_repopulate_invalidated_snapshot(self):
        def first():
            with patch.object(self.core, "status", side_effect=second):
                self.assertEqual(self.core._display_status()["scans"], 9)
            return {"scans": 7}

        def second():
            with patch.object(self.core, "status", return_value={"scans": 8}):
                self.core._display_status()
            return {"scans": 9}

        with (
            patch.object(self.core, "status", side_effect=first),
            patch("uif.ops_core.time.monotonic", side_effect=[1, 1.1, 1.2]),
        ):
            self.assertEqual(self.core._display_status()["scans"], 7)
        with (
            patch.object(self.core, "status", side_effect=JournalBusy()),
            patch("uif.ops_core.time.monotonic", return_value=2),
            self.assertRaises(JournalBusy),
        ):
            self.core._display_status()
        with patch.object(
            self.core, "status", side_effect=[{"scans": 10}, JournalBusy()]
        ):
            self.core._display_status()
            self.assertEqual(self.core._display_status()["scans"], 10)


class ReaderFailureTests(TestCase):
    def test_original_failure_reaches_caller_at_each_phase(self):
        for failure_at in (1, 2, 14, 15):

            class Reader:
                count = 0

                def request(self, path, body, error_at=failure_at):
                    self.count += 1
                    if self.count == error_at:
                        raise HTTPError(path, 409, "Observation unavailable", {}, None)
                    return {"scans": 107 if self.count < 14 else 157}

            with (
                self.subTest(failure_at=failure_at),
                patch.object(continuity, "Client", side_effect=lambda *_: Reader()),
                patch.object(
                    continuity,
                    "timed_writes",
                    side_effect=lambda _, midpoint: midpoint(),
                ),
            ):
                with self.assertRaises(HTTPError) as failure:
                    continuity.concurrent_observations(None, "loopback", "fixture")
                self.assertEqual(failure.exception.code, 409)

    def test_writer_error_releases_waiting_readers(self):
        with (
            patch.object(continuity, "Client") as client,
            patch.object(
                continuity,
                "timed_writes",
                side_effect=OSError("synthetic write failure"),
            ),
        ):
            client.return_value.request.return_value = {"scans": 107}
            with self.assertRaisesRegex(OSError, "synthetic write failure"):
                continuity.concurrent_observations(None, "loopback", "fixture")


class AcceptanceContinuityTests(TestCase):
    """Only a current, attributable decision can carry its exact technical claim."""

    scopes: ClassVar = {
        "D27": "offline-qualification",
        "morgan-canceled-issue-readback": "original-cancellation",
        "morgan-29-inert-correspondence": "inert-correspondence",
        "morgan-ordinary-read-only": "ordinary-read-only",
    }
    formal = "go-live"
    fenced = "morgan-29-request-status"

    def setUp(self):
        self.now = datetime.fromisoformat("2027-01-01T12:00:00Z")
        self.original = {
            "repository": "example/portfolio",
            "branch": "develop",
            "revision": "a" * 40,
            "artifact": "b" * 64,
            "deployment": "fixture.1",
        }
        self.target = dict(self.original, deployment="fixture.2")
        self.receipts = [self.receipt(name) for name in self.scopes]
        self.policy = {row["criterion"]: self.approval(row) for row in self.receipts}

    def receipt(self, name):
        return dict(
            self.original,
            criterion=name,
            id=f"first.{name}",
            observed_at="2027-01-01T10:00:00Z",
            verdict="passed",
        )

    def approval(self, row):
        encoded = json.dumps(row, sort_keys=True, separators=(",", ":")).encode()
        fingerprint = sha256(row["criterion"].encode()).hexdigest()
        return {
            "decision": {
                "receipt_sha256": sha256(encoded).hexdigest(),
                "fingerprint": fingerprint,
                "owner": "reviewer.1",
                "reference": "review.1",
                "reviewed_at": "2027-01-01T11:00:00Z",
                "expires_at": "2027-01-02T00:00:00Z",
            },
            "current": fingerprint,
        }

    def source(self, **changes):
        options = {
            "current": lambda: self.target,
            "receipts": lambda: self.receipts,
            "continuity": lambda target: self.policy,
            "required": set(self.scopes) | {self.formal},
            "now": lambda: self.now,
        }
        return AcceptanceSource(**{**options, **changes})

    def project(self, source):
        result = source.get_acceptance()
        self.assertFalse(result["accepted"])
        return {item["criterion"]: item for item in result["items"]}

    def test_restart_and_unrelated_release_preserve_original_evidence(self):
        original = deepcopy(self.receipts)
        source = self.source()
        for target in (
            self.target,
            dict(
                self.target,
                revision="c" * 40,
                artifact="d" * 64,
                deployment="fixture.3",
            ),
        ):
            with self.subTest(deployment=target["deployment"]):
                self.target = target
                items = self.project(source)
                self.assertEqual(items[self.formal]["state"], "missing")
                for name, scope in self.scopes.items():
                    item = items[name]
                    self.assertEqual(item["state"], "passed")
                    self.assertEqual(item["receipt"], f"first.{name}")
                    self.assertEqual(item["reuse"]["scope"], scope)
                    self.assertEqual(item["reuse"]["original_deployment"], "fixture.1")
                    self.assertEqual(item["reuse"]["reference"], "review.1")
                self.assertEqual(self.receipts, original)

    def test_only_affected_claim_loses_credit_on_drift_or_withdrawal(self):
        source = self.source()
        for name in self.scopes:
            for current in ("e" * 64, None):
                with (
                    self.subTest(name=name, current=current),
                    patch.dict(self.policy[name], current=current),
                ):
                    items = self.project(source)
                    for other in self.scopes:
                        expected = "invalidated" if name == other else "passed"
                        self.assertEqual(items[other]["state"], expected)
            approval = self.policy.pop(name)
            self.assertEqual(self.project(source)[name]["state"], "invalidated")
            self.policy[name] = approval
            self.assertEqual(self.project(source)[name]["state"], "passed")

    def test_direct_pass_is_also_rechecked_and_legacy_mode_still_works(self):
        self.target = self.original.copy()
        source = self.source()
        self.assertEqual(self.project(source)["D27"]["state"], "passed")
        self.policy.clear()
        self.assertEqual(self.project(source)["D27"]["state"], "invalidated")
        self.assertEqual(
            self.project(self.source(continuity=None))["D27"]["state"], "passed"
        )
        self.target["deployment"] = "fixture.9"
        self.assertEqual(
            self.project(self.source(continuity=None))["D27"]["state"], "invalidated"
        )

    def test_interrupted_decision_read_does_not_reuse_a_cached_pass(self):
        policy = Mock(side_effect=[self.policy, OSError("private path"), self.policy])
        source = self.source(continuity=policy)
        self.assertEqual(self.project(source)["D27"]["state"], "passed")
        interrupted = self.project(source)
        self.assertNotIn("private path", repr(interrupted))
        for name in self.scopes:
            self.assertEqual(interrupted[name]["state"], "invalidated")
        self.assertEqual(self.project(source)["D27"]["state"], "passed")

    def test_no_technical_decision_transfers_formal_or_fenced_acceptance(self):
        required = set(self.scopes) | {self.formal, self.fenced}
        for name in (self.formal, self.fenced):
            self.receipts.append(self.receipt(name))
        source = self.source(required=required)
        items = self.project(source)
        for name in (self.formal, self.fenced):
            self.assertEqual(items[name]["state"], "invalidated")
            self.receipts.append(
                dict(self.receipt(name), **self.target, id=f"current.{name}")
            )
        current = source.get_acceptance()
        self.assertTrue(current["accepted"])
        for item in current["items"]:
            if item["criterion"] in (self.formal, self.fenced):
                self.assertNotIn("reuse", item)
        self.target["deployment"] = "fixture.3"
        self.assertEqual(self.project(source)[self.formal]["state"], "invalidated")

    def test_interrupted_target_switch_discards_projection(self):
        targets = iter([self.target, dict(self.target, deployment="fixture.3")])
        result = self.source(current=lambda: next(targets)).get_acceptance()
        self.assertFalse(result["accepted"])
        self.assertEqual(result["state"], "invalidated")
        self.assertEqual(result["items"], [])

    def test_other_repository_or_branch_cannot_reuse_a_decision(self):
        source = self.source()
        for change in ({"repository": "example/other"}, {"branch": "main"}):
            with self.subTest(change=change), patch.dict(self.target, change):
                self.assertEqual(self.project(source)["D27"]["state"], "invalidated")

    def test_review_binding_and_time_are_checked_independently(self):
        source = self.source()
        decision = self.policy["D27"]["decision"]
        for change in (
            {"receipt_sha256": "0" * 64},
            {"fingerprint": "1" * 64},
            {"reviewed_at": "2027-01-01T09:00:00Z"},
            {"reviewed_at": "2027-01-01T12:00:01Z"},
            {"expires_at": self.now.isoformat()},
            {"owner": ""},
            {"reference": " "},
        ):
            with self.subTest(change=change), patch.dict(decision, change):
                self.assertEqual(self.project(source)["D27"]["state"], "invalidated")
        self.receipts[0]["id"] = "replaced"
        self.assertEqual(self.project(source)["D27"]["state"], "invalidated")

    def test_newer_failure_or_tied_conflict_cannot_resurrect_older_credit(self):
        source = self.source()
        other = dict(self.receipts[0], **self.target, id="failed.2", verdict="failed")
        self.receipts.append(other)
        self.assertEqual(self.project(source)["D27"]["state"], "conflicting")
        other["observed_at"] = "2027-01-01T11:00:00Z"
        self.assertEqual(self.project(source)["D27"]["state"], "failed")
        self.receipts.reverse()
        self.assertEqual(self.project(source)["D27"]["state"], "failed")

    def test_valid_owner_decision_cannot_extend_receipt_expiry(self):
        self.receipts[0]["expires_at"] = self.now.isoformat()
        self.policy["D27"] = self.approval(self.receipts[0])
        self.assertEqual(self.project(self.source())["D27"]["state"], "stale")

    def test_invalid_timestamp_cannot_escape_as_a_projection_error(self):
        self.receipts[0]["observed_at"] = "0001-01-01T00:00:00+01:00"
        items = self.project(self.source())
        self.assertEqual(items["D27"]["state"], "invalidated")
        self.assertEqual(items["D27"]["cause"], "receipt_invalid")
        self.assertEqual(items["morgan-ordinary-read-only"]["state"], "passed")
        self.target = self.original.copy()
        legacy = self.source(continuity=None)
        self.assertEqual(legacy.get_acceptance()["state"], "unavailable")

    def test_missing_receipt_store_does_not_retain_the_previous_result(self):
        read = Mock(
            side_effect=[
                self.receipts,
                FileNotFoundError("private path"),
                self.receipts,
            ]
        )
        source = self.source(receipts=read)
        self.assertEqual(self.project(source)["D27"]["state"], "passed")
        failed = source.get_acceptance()
        self.assertEqual(failed["state"], "unavailable")
        self.assertFalse(failed["accepted"])
        self.assertNotIn("private path", repr(failed))
        self.assertEqual(self.project(source)["D27"]["state"], "passed")

    def test_withdrawing_current_authority_cannot_reactivate_a_legacy_review(self):
        approval = self.policy["D27"]["decision"]
        legacy = {key: value for key, value in approval.items() if key != "fingerprint"}
        legacy.update(scope=self.scopes["D27"], reason="Original offline evidence.")
        inputs = {"reuse": {"D27": legacy}, "required": {"D27"}}
        self.assertTrue(
            self.source(**inputs, continuity=None).get_acceptance()["accepted"]
        )
        source = self.source(**inputs)
        self.policy.clear()
        self.assertEqual(source.get_acceptance()["state"], "invalidated")

    def test_relevant_input_change_leaves_formal_record_visible_but_blocks_overall(
        self,
    ):
        self.receipts.append(dict(self.receipt(self.formal), **self.target))
        source = self.source()
        self.assertTrue(source.get_acceptance()["accepted"])
        self.policy["morgan-ordinary-read-only"]["current"] = None
        items = self.project(source)
        self.assertEqual(items[self.formal]["state"], "passed")
        self.assertEqual(items["morgan-ordinary-read-only"]["state"], "invalidated")
        self.assertEqual(items["D27"]["state"], "passed")
