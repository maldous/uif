"""Read-only reconciliation of an expired retained-author receiving claim.

This is deliberately not a successor writer.  The normal receiving runtime
can advance a retained Author result only while its receiving lease is live.
After expiry, this module records the exact donor/receiver lineage and keeps
the operation held until an enrolled owner supplies an authenticated
disposition through its existing Authority port.
"""

from dataclasses import asdict, dataclass

from .effect_authority import AuthorityIdentity, ReleaseReceipt, ReleaseRequest, pinned_sha, transition_request_sha256
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import NativeAssignment
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_control_normal_delivery import (
    NormalDeliveryContinuation, NormalDeliveryGrant,
    RetainedNativeNormalDeliveryCandidate,
    RetainedOrdinaryGrant,
)
from .stokowski_retained_author_result import validate_retained_author_result


@dataclass(frozen=True)
class ExpiredReceivingObservation:
    """Already-authenticated owner readbacks; this object grants no authority."""

    installation_sha256: str
    owner_observation_sha256: str
    current_claim: NativeClaim
    review_observation_sha256: str | None = None
    publication_observation_sha256: str | None = None
    disposition: ReleaseReceipt | None = None

    def __post_init__(self):
        pinned_sha(self.installation_sha256)
        pinned_sha(self.owner_observation_sha256)
        require(type(self.current_claim) is NativeClaim, "expired_receiving_current_claim")
        for value in (self.review_observation_sha256, self.publication_observation_sha256):
            if value is not None:
                pinned_sha(value)
        if self.disposition is not None:
            require(type(self.disposition) is ReleaseReceipt, "expired_receiving_disposition")


@dataclass(frozen=True)
class ExpiredReceivingHold:
    """A deterministic report for the existing owner; never a retry instruction."""

    state: str
    donor_fence_sha256: str
    receiver_fence_sha256: str
    retained_result_sha256: str
    owner_observation_sha256: str
    review_observation_sha256: str | None
    publication_observation_sha256: str | None
    disposition_sha256: str | None


def reconcile_expired_receiving(continuation, observation, *, now):
    """Bind an expired receiver to its donor without creating any new effect.

    ``observation`` must come from the already enrolled Native/Control owner
    readers.  A missing disposition is intentionally reported as uncertain:
    absence here is never evidence that a release, reclaim, review, or publish
    may be issued.
    """
    require(type(continuation) is NormalDeliveryContinuation
            and type(observation) is ExpiredReceivingObservation
            and type(now) is int and now >= 0, "expired_receiving_input")
    assignment, claim = continuation.assignment, continuation.claim
    grant = continuation.grant
    require(type(assignment) is NativeAssignment and type(claim) is NativeClaim
            and type(grant) is NormalDeliveryGrant and type(grant.first) is RetainedOrdinaryGrant
            and type(continuation.candidate) is RetainedNativeNormalDeliveryCandidate,
            "expired_receiving_plan")
    first, candidate = grant.first, continuation.candidate
    material = validate_retained_author_result(first.retained_author_result, final_lease=first.previous)
    require(continuation.installation_sha256 == observation.installation_sha256
            and observation.current_claim == claim
            and assignment.previous == first.previous
            and assignment.previous_completion_sha256 == first.previous_release.completion.receipt_sha256
            and claim.project == "UIF" and claim.attempt_id == assignment.attempts[0]
            and claim.lease.fence.scope == assignment.scope
            and claim.lease.fence.source == assignment.source
            and claim.lease.fence.owner_session == first.worker_session
            and claim.lease.fence.generation == first.previous.fence.generation + 1
            and claim.lease.fence.lease_id != first.previous.fence.lease_id
            and claim.lease.expires_at <= now,
            "expired_receiving_receiver_lineage")
    require(candidate.retained_author_result_sha256 == digest(material)
            and candidate.donor_author_attempt_id == material["attempt_id"]
            and candidate.donor_author_terminal_sha256 == material["author_workspace_receipt_sha256"]
            and candidate.author_attempt_id == claim.attempt_id
            and candidate.author_attempt_id != material["attempt_id"],
            "expired_receiving_candidate_lineage")

    disposition_sha256 = None
    state = "expired-receiving-disposition-unresolved"
    if observation.disposition is not None:
        receipt = observation.disposition
        completion = receipt.completion
        fence = claim.lease.fence
        identity = AuthorityIdentity(fence.authority_id, fence.deployment_sha256,
                                     fence.policy_sha256, fence.owner_session)
        request = ReleaseRequest(identity, completion,
                                 digest({"release": asdict(completion)}))
        require(completion.fence == claim.lease.fence
                and receipt.request_id == request.request_id
                and receipt.request_sha256 == transition_request_sha256(request),
                "expired_receiving_disposition_changed")
        disposition_sha256 = digest(asdict(receipt))
        state = "expired-receiving-disposition-observed"

    return ExpiredReceivingHold(
        state, digest(asdict(first.previous.fence)), digest(asdict(claim.lease.fence)),
        digest(material), observation.owner_observation_sha256,
        observation.review_observation_sha256, observation.publication_observation_sha256,
        disposition_sha256,
    )
