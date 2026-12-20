from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif.effect_authority import (AuthorityIdentity, ClaimFence, Completion, Lease, ReleaseReceipt,
    ReleaseRequest, Scope, SourcePin, transition_request_sha256)
from uif.handoff_store import Hold, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_control_normal_delivery import (
    NormalDeliveryContinuation, NormalDeliveryGrant, RetainedNativeNormalDeliveryCandidate, RetainedOrdinaryGrant,
)
from uif.stokowski_expired_receiving import ExpiredReceivingObservation, reconcile_expired_receiving


def _unchecked(kind, **fields):
    value = object.__new__(kind)
    for name, field in fields.items():
        object.__setattr__(value, name, field)
    return value


class ExpiredReceivingTests(TestCase):
    def setUp(self):
        self.identity = AuthorityIdentity("control", "a" * 64, "b" * 64, "native")
        scope = Scope("repository", LinearKey("00000000-0000-4000-8000-000000000001",
                                                "00000000-0000-4000-8000-000000000002",
                                                "00000000-0000-4000-8000-000000000003"))
        source = SourcePin("maldous/uif", "develop", "a" * 40, "b" * 40, "c" * 40)
        donor_fence = ClaimFence(scope, source, "native", 3, 7, "donor", "control", "a" * 64, "b" * 64)
        donor = Lease(donor_fence, 10)
        completion = Completion(donor_fence, False, "c" * 64)
        request = ReleaseRequest(self.identity, completion, digest({"release": {"fence": {
            "scope": {"repository_id": "repository", "key": {"workspace_id": "00000000-0000-4000-8000-000000000001",
            "project_id": "00000000-0000-4000-8000-000000000002", "issue_id": "00000000-0000-4000-8000-000000000003"}},
            "source": {"repository": "maldous/uif", "branch": "develop", "base": "a" * 40, "head": "b" * 40, "tree": "c" * 40},
            "owner_session": "native", "coordinator_epoch": 3, "generation": 7, "lease_id": "donor", "authority_id": "control", "deployment_sha256": "a" * 64, "policy_sha256": "b" * 64},
            "accepted": False, "receipt_sha256": "c" * 64}}))
        release = ReleaseReceipt(request.kind, request.request_id, transition_request_sha256(request), completion)
        material = {"attempt_id": "donor-attempt", "author_workspace_receipt_sha256": "d" * 64}
        first = _unchecked(RetainedOrdinaryGrant, previous=donor, previous_release=release,
                           worker_session="native", retained_author_result=material)
        receiver_fence = ClaimFence(scope, source, "native", 3, 8, "receiver", "control", "a" * 64, "b" * 64)
        claim = NativeClaim("UIF", "receiver-attempt", Lease(receiver_fence, 20))
        assignment = NativeAssignment(scope, source, "e" * 64, "f" * 64, 3, ("receiver-attempt",), donor, "c" * 64)
        candidate = _unchecked(RetainedNativeNormalDeliveryCandidate,
                               retained_author_result_sha256=digest(material), donor_author_attempt_id="donor-attempt",
                               donor_author_terminal_sha256="d" * 64, author_attempt_id="receiver-attempt")
        grant = _unchecked(NormalDeliveryGrant, first=first)
        self.proof = _unchecked(NormalDeliveryContinuation, installation_sha256="1" * 64,
                                control_identity=self.identity, assignment=assignment, claim=claim,
                                grant=grant, candidate=candidate)
        self.observation = ExpiredReceivingObservation("1" * 64, "2" * 64, claim, "3" * 64, "4" * 64)
        self.material = material

    def test_expired_receiver_is_held_without_writing(self):
        with patch("uif.stokowski_expired_receiving.validate_retained_author_result", return_value=self.material):
            held = reconcile_expired_receiving(self.proof, self.observation, now=20)
        self.assertEqual(held.state, "expired-receiving-disposition-unresolved")
        self.assertEqual(held.retained_result_sha256, digest(self.material))
        self.assertIsNone(held.disposition_sha256)

    def test_live_receiver_and_donor_mismatch_are_refused(self):
        with patch("uif.stokowski_expired_receiving.validate_retained_author_result", return_value=self.material):
            with self.assertRaises(Hold):
                reconcile_expired_receiving(self.proof, self.observation, now=19)
            candidate = _unchecked(RetainedNativeNormalDeliveryCandidate,
                                   retained_author_result_sha256=digest(self.material),
                                   donor_author_attempt_id="other", donor_author_terminal_sha256="d" * 64,
                                   author_attempt_id="receiver-attempt")
            proof = _unchecked(NormalDeliveryContinuation, **{**self.proof.__dict__, "candidate": candidate})
            with self.assertRaises(Hold):
                reconcile_expired_receiving(proof, self.observation, now=20)

    def test_only_an_exact_existing_receiver_release_is_reported(self):
        completion = Completion(self.proof.claim.lease.fence, False, "9" * 64)
        request = ReleaseRequest(self.identity, completion, digest({"release": asdict(completion)}))
        receipt = ReleaseReceipt(request.kind, request.request_id, transition_request_sha256(request), completion)
        observation = replace(self.observation, disposition=receipt)
        with patch("uif.stokowski_expired_receiving.validate_retained_author_result", return_value=self.material):
            held = reconcile_expired_receiving(self.proof, observation, now=20)
        self.assertEqual(held.state, "expired-receiving-disposition-observed")
        self.assertEqual(held.disposition_sha256, digest(asdict(receipt)))
