from copy import deepcopy
from hashlib import sha256
from unittest import TestCase
import test_verify_retained_cutover_checkpoint as fixture
from tools.delivery.recheckpoint_after_retained_rollback import recheckpoint_after_rollback
from tools.delivery.verify_retained_cutover_checkpoint import verify_checkpoint, CheckpointMismatch


class RecheckpointTest(TestCase):
    def setUp(self):
        sample = fixture.RetainedCheckpointTest()
        sample.setUp()
        self.arch = sample.archive()
        self.expected = sha256(self.arch).hexdigest()
        self.current = deepcopy(sample.state)
        self.current["running"] = []
        self.manager = sample.manager | {"InvocationID": "after-rollback", "MainPID": "101"}
        self.before_live = sample.state
        self.reader = sample.files.__getitem__
        self.args = dict(expected_pin=self.expected, intent={"checkpoint_sha256": self.expected,
            "selection_sha256": "op", "stopped_timeline": sample.manager},
            terminal={"selection_sha256": "op", "disposition": "rolled_back"},
            before_live=self.before_live, manager=self.manager, live_now=self.current,
            read_original=self.reader, captured_at="detached-test")

    def test_retains_old_originals_without_recreating_running_rows(self):
        newer, pin = recheckpoint_after_rollback(self.arch, **self.args)
        self.assertNotEqual(pin, self.expected)
        out = verify_checkpoint(newer, expected_sha256=pin, manager=self.manager,
                                live_state=self.current, read_live_original=self.reader)
        self.assertEqual((out["settling"], out["held_retries"]), (1, 1))
        self.assertFalse(self.current["running"])

    def test_requires_exact_rolled_back_original(self):
        with self.assertRaisesRegex(CheckpointMismatch, "prior exact rollback"):
            recheckpoint_after_rollback(self.arch, **(self.args | {
                "terminal": {"selection_sha256": "op", "disposition": "uncertain"}}))

    def test_parked_requires_observed_remote_original(self):
        opts = self.args | {"terminal": {"selection_sha256": "op", "disposition": "local_parked_control_retained"}}
        with self.assertRaisesRegex(CheckpointMismatch, "Control original not reconciled"):
            recheckpoint_after_rollback(self.arch, **opts)
        control = {"outcome": "replacement_bound", "active_request_id": "retained-op",
                   "ack": {"request_id": "retained-op", "status": "original_acknowledged"}}
        out, digest = recheckpoint_after_rollback(self.arch, **opts, control_disposition=control)
        self.assertEqual(sha256(out).hexdigest(), digest)
