from dataclasses import replace
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import test_stokowski_control_normal_delivery as fixture
from uif.handoff_store import Hold, digest
from uif.stokowski_control_review_terminal import bind_normal_review_attestation


class ReviewTerminalControlTests(TestCase):
    def setUp(self):
        normal = fixture.NormalDeliveryControlTest()
        normal.setUp()
        self.addCleanup(normal.doCleanups)
        self.hint = normal.p.hint
        initial = normal.action(self.hint)
        self.proof = replace(initial, claim=replace(initial.claim, attempt_id="review-original"))
        self.capture = {"registered": "fixture-review-receipt"}
        self.read = Mock(return_value=self.capture)
        self.reply = {"terminal_receipt_sha256": digest(self.capture)}
        self.rpc = Mock(return_value=self.reply)
        self.validate = self.enterContext(patch(
            "uif.stokowski_normal_review_terminal.validate_normal_review_terminal"))
        self.enterContext(patch("uif.stokowski_normal_review_terminal.normal_review_terminal_sha256",
                                side_effect=digest))
        self.attest = bind_normal_review_attestation(
            read_continuation=lambda _: self.proof, read_terminal=self.read,
            transport=SimpleNamespace(request=self.rpc), journal_root=normal.directory,
            control_identity=normal.control, installation_sha256=normal.p.installation, control_uid=os.geteuid())

    def test_authenticated_capture_then_same_original_observation(self):
        expected = digest(self.capture)
        self.assertEqual(self.attest(self.hint, expected), self.reply)
        self.validate.assert_called_once_with(self.capture, self.proof)
        path, body = self.rpc.call_args.args
        self.assertEqual((path, body["previous"], body["successor"], body["terminal_receipt_sha256"]),
                         ("/v1/attempt/attest", "review-original", "publish-original", expected))
        self.proof = replace(self.proof, claim=replace(self.proof.claim, attempt_id="publish-original"))
        self.assertEqual(self.attest(self.hint, expected), self.reply)
        self.assertEqual(self.rpc.call_args.args[0], "/v1/transition/original")
        self.assertEqual(self.rpc.call_args.args[1]["request_id"], body["request_id"])
        self.read.assert_called_once()

    def test_changed_or_unverified_capture_never_attests(self):
        self.validate.side_effect = Hold("independent_review_unverified")
        with self.assertRaises(Hold):
            self.attest(self.hint, digest(self.capture))
        self.validate.side_effect = None
        with self.assertRaisesRegex(Hold, "normal_review_capture_changed"):
            self.attest(self.hint, "7" * 64)
        self.rpc.assert_not_called()

    def test_lost_ack_observes_without_resubmitting(self):
        self.rpc.side_effect = [TimeoutError(), None]
        with self.assertRaises(TimeoutError):
            self.attest(self.hint, digest(self.capture))
        with self.assertRaisesRegex(Hold, "normal_review_attestation_unconfirmed"):
            self.attest(self.hint, digest(self.capture))
        self.assertEqual([call.args[0] for call in self.rpc.call_args_list],
                         ["/v1/attempt/attest", "/v1/transition/original"])

    def test_publisher_or_foreign_scope_cannot_create_review_attestation(self):
        self.proof = replace(self.proof, claim=replace(self.proof.claim, attempt_id="publish-original"))
        with self.assertRaisesRegex(Hold, "normal_review_control_original_missing"):
            self.attest(self.hint, digest(self.capture))
        with self.assertRaisesRegex(Hold, "normal_review_control_original"):
            self.attest(replace(self.hint, scope_sha256="1" * 64), digest(self.capture))
        self.rpc.assert_not_called()
