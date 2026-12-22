import hashlib
import json
import subprocess
import unittest
from unittest.mock import patch

import test_rebase
import test_publish as fixture


class TestSuccessorReceipts(test_rebase.TestNativeRebase, unittest.TestCase):
    # Exclude the imported base scenarios from this suite; existing suites run them once.
    locals().update({name: None for name in vars(test_rebase.TestNativeRebase) if name.startswith("test_")})
    original = ("UIF-9", "run-original", "11111111-1111-4111-8111-111111111111",
                "exact original issue scope")

    def setUp(self):
        super().setUp()
        self.updated = self.head
        self.epoch = 1
        self.takeover_before_write = False
        self.merge_outcome = ""
        self.identity = hashlib.sha256(
            json.dumps([self.original, "UIF-9 Update related files"]).encode()
        ).hexdigest()

    def advance(self):
        pass  # Keep original operation's exact base and head throughout.

    def invoke_epoch(self, epoch):
        def fence():
            if epoch != self.epoch:
                raise SystemExit("stale owner epoch")
        return fixture.publish(*self.args, run_identity=self.identity, check_scope=fence)

    def run_fake(self, *args, **kwargs):
        if args[0] == fixture.scope["READER"]:
            if args[1] == "before" and self.takeover_before_write:
                self.epoch = 2
                self.takeover_before_write = False
            if args[1] == "after" and self.pr["state"] != "closed":
                raise subprocess.CalledProcessError(1, "read-document")
        return super().run_fake(*args, **kwargs)

    def api_fake(self, endpoint, *args):
        if endpoint.endswith("/17/merge") and self.merge_outcome == "landed-lost":
            super().api_fake(endpoint, *args)
            raise subprocess.TimeoutExpired("gh", 60)
        if endpoint.endswith("/17/merge") and self.merge_outcome == "unknown-open":
            self.effects.append("merge")
            raise subprocess.TimeoutExpired("gh", 60)
        return super().api_fake(endpoint, *args)

    def assert_original_receipt(self, receipt):
        self.assertEqual((receipt["issue"], receipt["pr"], receipt["head"], receipt["merge"]),
                         ("UIF-9", 17, self.head, fixture.MERGE))
        retained = json.loads((fixture.scope["RECEIPTS"] / "17.json").read_text())
        self.assertEqual(retained["binding"], [self.identity, self.head, fixture.BRANCH])
        self.assertEqual((retained["node"], retained["owner"]), ("PR_17", 42))
        self.assertEqual(retained["tree"], self.args[-1])

    def test_successor_reconciles_landed_merge_with_lost_response_without_replay(self):
        self.merge_outcome = "landed-lost"
        self.assert_original_receipt(self.invoke_epoch(1))
        self.epoch = 2
        self.assert_original_receipt(self.invoke_epoch(2))
        self.assert_original_receipt(self.invoke_epoch(2))
        self.assertEqual(self.effects, ["push", "create", "merge"])

    def test_successor_alone_merges_original_when_predecessor_provably_never_sent(self):
        self.takeover_before_write = True
        with self.assertRaisesRegex(SystemExit, "stale owner epoch"):
            self.invoke_epoch(1)
        self.assertEqual(self.effects, ["push", "create"])
        with self.assertRaisesRegex(SystemExit, "stale owner epoch"):
            self.invoke_epoch(1)
        self.assertEqual(self.effects, ["push", "create"])
        self.assert_original_receipt(self.invoke_epoch(2))
        self.assert_original_receipt(self.invoke_epoch(2))
        self.assertEqual(self.effects, ["push", "create", "merge"])

    def test_unknown_open_merge_requires_reconciliation_without_resending(self):
        self.merge_outcome = "unknown-open"
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke_epoch(1)
        self.epoch = 2
        self.merge_outcome = ""
        try:
            self.invoke_epoch(2)
        except (SystemExit, subprocess.CalledProcessError):
            pass
        self.assertEqual(self.effects, ["push", "create", "merge"],
                         "An open original PR cannot establish that an uncertain merge was unsent")

    def merge_intent(self, number=17):
        return fixture.scope["RECEIPTS"] / ("merge-" + str(number) + ".json")

    def test_crash_after_reserve_before_sending_successor_reuses_unsent_intent(self):
        record = fixture.scope["record"]

        def crash(file, data, **kwargs):
            record(file, data, **kwargs)
            if file == self.merge_intent() and data["phase"] == "reserved":
                raise InterruptedError("after reserve")

        with patch.dict(fixture.scope, record=crash), self.assertRaises(InterruptedError):
            self.invoke_epoch(1)
        self.assertEqual(json.loads(self.merge_intent().read_text())["phase"], "reserved")
        self.assertEqual(self.effects, ["push", "create"])
        self.epoch = 2
        with self.assertRaisesRegex(SystemExit, "stale owner epoch"):
            self.invoke_epoch(1)
        self.assert_original_receipt(self.invoke_epoch(2))
        self.assertEqual(self.effects, ["push", "create", "merge"])

    def test_crash_after_sending_marker_before_transport_uniquely_holds(self):
        record = fixture.scope["record"]

        def crash(file, data, **kwargs):
            record(file, data, **kwargs)
            if file == self.merge_intent() and data["phase"] == "sending":
                raise InterruptedError("before transport")

        with patch.dict(fixture.scope, record=crash), self.assertRaises(InterruptedError):
            self.invoke_epoch(1)
        self.assertEqual(json.loads(self.merge_intent().read_text())["phase"], "sending")
        self.epoch = 2
        with self.assertRaisesRegex(SystemExit, "reconcile unconfirmed original merge"):
            self.invoke_epoch(2)
        self.assertEqual(self.effects, ["push", "create"])

    def test_malformed_and_foreign_merge_intent_refused(self):
        self.takeover_before_write = True
        with self.assertRaisesRegex(SystemExit, "stale owner epoch"):
            self.invoke_epoch(1)
        intent = self.merge_intent()
        original = json.loads(intent.read_text())
        intent.write_text("[broken")
        with self.assertRaisesRegex(SystemExit, "invalid merge intent"):
            self.invoke_epoch(2)
        for field, value in [("head", "f"*40), ("binding", ["another-run"]),
                             ("issue", "UIF-10"), ("node", "another-PR")]:
            intent.write_text(json.dumps({**original, field: value}))
            with self.assertRaisesRegex(SystemExit, "foreign or stale merge intent"):
                self.invoke_epoch(2)
        self.assertEqual(self.effects, ["push", "create"])

    def test_other_issue_pending_does_not_block_this_original(self):
        pending = self.merge_intent(18)
        pending.parent.mkdir(mode=0o700)
        original = json.dumps({"phase": "sending", "pr": "18", "issue": "UIF-10"})
        pending.write_text(original)
        self.assert_original_receipt(self.invoke_epoch(1))
        self.assertEqual(pending.read_text(), original)
        self.assertEqual(self.effects, ["push", "create", "merge"])
