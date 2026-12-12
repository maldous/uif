from dataclasses import replace
from hashlib import sha256
import unittest
from unittest.mock import Mock
from test_stokowski_normal_terminal_completion import Fixture
from uif.handoff_store import Hold, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_normal_terminal_completion import continuation_fingerprint
from uif.stokowski_foo_restarted_publish_readback import ExpectedRestart, bind_restarted_publish_readback


class ReadbackTest(unittest.TestCase):
    def setUp(self):
        fixture = Fixture()
        fixture.setup(self)
        self.proof = fixture.proof
        self.claim = self.proof.claim
        b = self.proof.candidate.binding
        self.record = {"issue_id": b.issue_id, "scope_sha256": b.scope_sha256,
                       "run": b.run, "state": "publish", "phase": "transition",
                       "normal_delivery_control_request_id": self.proof.control_request_id,
                       "normal_delivery_receipt_sha256": self.proof.receipt_sha256,
                       "normal_delivery_authority_attempt_id": self.claim.attempt_id}
        self.old = ControlProcessIdentity(100, "a" * 32)
        self.new = ControlProcessIdentity(101, "b" * 32)
        self.native = Mock(return_value=self.new)
        self.saved = Mock(return_value=wire(self.record))
        self.delivery = Mock(return_value=(self.proof, self.claim))
        self.clock = Mock(return_value=self.claim.lease.expires_at - 1)
        self.observe = bind_restarted_publish_readback(observe_native=self.native,
            read_settlement=self.saved, read_current_delivery=self.delivery, now=self.clock)
        self.expected = ExpectedRestart(b.issue_id, b.scope_sha256, b.run, self.old, self.new,
            sha256(self.saved.return_value).hexdigest(), continuation_fingerprint(self.proof),
            self.claim.attempt_id)

    def test_exact_publish_original_survives_cold_read(self):
        self.assertEqual(self.observe(self.expected), self.claim)
        self.assertEqual(self.native.call_count, 2)
        self.assertEqual(self.delivery.call_count, 2)

    def test_unrestored_map_never_means_healthy(self):
        self.delivery.return_value = None
        with self.assertRaisesRegex(Hold, "continuation_absent"):
            self.observe(self.expected)

    def test_wrong_receipt_rejected_even_if_checkpoint_was_independently_pinned(self):
        self.saved.return_value = wire({**self.record, "normal_delivery_receipt_sha256": "b" * 64})
        with self.assertRaisesRegex(Hold, "exact_original"):
            self.observe(replace(self.expected, checkpoint_sha256=sha256(self.saved.return_value).hexdigest()))

    def test_invocation_drift_refused(self):
        self.native.side_effect = [self.new, self.old]
        with self.assertRaisesRegex(Hold, "changed"):
            self.observe(self.expected)

    def test_expired_claim_not_a_restart_witness(self):
        self.clock.return_value = self.claim.lease.expires_at
        with self.assertRaisesRegex(Hold, "exact_original"):
            self.observe(self.expected)

    def test_changed_checkpoint_after_first_read_refused(self):
        self.saved.side_effect = [self.saved.return_value, b"{}"]
        with self.assertRaisesRegex(Hold, "changed"):
            self.observe(self.expected)
