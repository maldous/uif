from dataclasses import asdict, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_shared_issue_coordinator import CLOUD, PINS, SCOPE, SOURCE
from uif.effect_authority import (
    ClaimFence, ClaimRequest, Lease, LeaseReceipt, transition_request_sha256,
)
from uif.handoff_store import Hold
from uif.morgan_claim import reconcile_claim


class MorganClaimTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "original"
        self.request = ClaimRequest(CLOUD, SCOPE, SOURCE, "fixture-original", 2, PINS[2])
        self.attempt = "fixture-attempt"
        fence = ClaimFence(SCOPE, SOURCE, CLOUD.session_id, 2, 1, "fixture-lease",
                           CLOUD.authority_id, CLOUD.deployment_sha256, CLOUD.policy_sha256)
        self.receipt = LeaseReceipt(self.request.kind, self.request.request_id,
                                    transition_request_sha256(self.request), Lease(fence, 1000))
        self.calls = []
        self.committed = None

    def reserve(self, request_id, original):
        self.assertEqual(self.request.request_id, request_id)
        # Synthetic persisted handle. The production caller owns durable
        # publication and supplies its existing journal implementation.
        try:
            with self.path.open("xb") as record:
                record.write(original)
        except FileExistsError:
            if self.path.read_bytes() != original:
                raise Hold("fixture_original_changed") from None
            return False
        return True

    def exchange(self, path, body):
        self.calls.append((path, body))
        if path == "/v1/claim":
            self.assertIsNone(self.committed)
            self.assertEqual(json.loads(self.path.read_bytes())["authority"], asdict(CLOUD))
            self.assertEqual(json.loads(body), dict(
                request_id=self.request.request_id, attempt_id=self.attempt,
                scope=asdict(SCOPE), source=asdict(SOURCE), expected_coordinator_epoch=2,
                reconstruction_sha256=PINS[2],
            ))
            self.committed = body
            raise TimeoutError("synthetic lost reply after commit")
        self.assertEqual(path, "/v1/claim/observe")
        if self.committed is None:
            return None
        self.assertEqual(body, self.committed)
        return asdict(self.receipt)

    def reconcile(self, request=None, attempt=None, exchange=None):
        return reconcile_claim(request or self.request, attempt or self.attempt,
                               reserve_original=self.reserve, exchange=exchange or self.exchange)

    def test_lost_reply_and_later_invocations_observe_exact_retained_original(self):
        self.assertEqual(self.reconcile(), self.receipt)
        self.assertEqual(self.reconcile(), self.receipt)
        self.assertEqual([path for path, _ in self.calls],
                         ["/v1/claim", "/v1/claim/observe", "/v1/claim/observe"])
        self.assertEqual(len({body for _, body in self.calls}), 1)

    def test_missing_original_after_uncertain_submission_never_reopens_submit(self):
        def unavailable(path, body):
            self.calls.append((path, body))
            if path == "/v1/claim":
                raise TimeoutError()
            return None

        for _ in range(2):
            with self.assertRaisesRegex(Hold, "^morgan_claim_outcome_unknown$"):
                self.reconcile(exchange=unavailable)
        self.assertEqual([path for path, _ in self.calls],
                         ["/v1/claim", "/v1/claim/observe", "/v1/claim/observe"])

    def test_retained_attempt_or_identity_cannot_change(self):
        self.reconcile()
        with self.assertRaisesRegex(Hold, "fixture_original_changed"):
            self.reconcile(attempt="other-attempt")
        stranger = replace(CLOUD, session_id="other-session")
        with self.assertRaisesRegex(Hold, "fixture_original_changed"):
            self.reconcile(request=replace(self.request, authority=stranger))
        self.assertEqual(len(self.calls), 2)

    def test_mismatched_receipt_cannot_grant_ownership(self):
        wrong = replace(self.receipt.lease.fence, owner_session="other-session")
        response = asdict(replace(self.receipt, lease=replace(self.receipt.lease, fence=wrong)))
        with self.assertRaisesRegex(Hold, "shared_claim_owner"):
            self.reconcile(exchange=lambda path, body: response)
