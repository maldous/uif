"""Pure, fail-closed input for one ordinary admission successor.

Nothing here contacts an authority or emits an effect. The values are protected
publisher input only; the receiver still decides whether its originals, release
and current commission are real and current.
"""
from dataclasses import asdict, dataclass

from ..effect_authority import (AuthorityIdentity, ClaimRequest, Completion,
                                Lease, LeaseReceipt, ReleaseReceipt,
                                ReleaseRequest, Scope, SourcePin,
                                lease_request_sha256, pinned_sha,
                                transition_request_sha256, wire_seconds)
from ..handoff_store import digest, require
from ..quota_handoff import token
from .remote_authority import NativeAssignment


# UIF-1353's protected v12 retained-original readback. It binds this narrow
# recovery input to restoration originals rather than a new local decision.
RETAINED_DECLINED_RELEASE_ORIGINAL = "01a2349f-95ae-3c4a-1f74-ec9181d9989e"


@dataclass(frozen=True)
class DeclinedOrdinaryPredecessorInput:
    """Typed retained originals; they are not proof that live state is released."""
    claim: ClaimRequest
    claim_receipt: LeaseReceipt
    release: ReleaseRequest
    release_receipt: ReleaseReceipt
    terminal_original_id: str
    previous_attempt_id: str
    previous_grant_sha256: str
    previous_reconstruction_sha256: str
    no_author_send_evidence_sha256: str
    ordinary_start_sha256: str

    def __post_init__(self):
        require(type(self.claim) is ClaimRequest and type(self.claim_receipt) is LeaseReceipt
                and type(self.release) is ReleaseRequest and type(self.release_receipt) is ReleaseReceipt,
                "ordinary_successor_retained_originals")
        require((self.claim_receipt.request_kind, self.claim_receipt.request_id,
                 self.claim_receipt.request_sha256) ==
                (self.claim.kind, self.claim.request_id, lease_request_sha256(self.claim)),
                "ordinary_successor_claim_receipt")
        lease = self.claim_receipt.lease
        old_identity = AuthorityIdentity(lease.fence.authority_id, lease.fence.deployment_sha256,
                                         lease.fence.policy_sha256, lease.fence.owner_session)
        require(self.claim.authority == old_identity and self.claim.scope == lease.fence.scope
                and self.claim.source == lease.fence.source
                and self.claim.expected_coordinator_epoch == lease.fence.coordinator_epoch
                and self.claim.reconstruction_sha256 == self.previous_reconstruction_sha256,
                "ordinary_successor_claim_fence")
        require(self.release.completion.accepted is False
                and self.release.completion.fence == lease.fence
                and self.release.authority == old_identity
                and (self.release_receipt.request_kind, self.release_receipt.request_id,
                     self.release_receipt.request_sha256, self.release_receipt.completion) ==
                    (self.release.kind, self.release.request_id,
                     transition_request_sha256(self.release), self.release.completion),
                "ordinary_successor_release_receipt")
        require(self.terminal_original_id == RETAINED_DECLINED_RELEASE_ORIGINAL,
                "ordinary_successor_terminal_original")
        token(self.previous_attempt_id)
        for value in (self.previous_grant_sha256, self.previous_reconstruction_sha256,
                      self.no_author_send_evidence_sha256, self.ordinary_start_sha256):
            pinned_sha(value)

    @property
    def lease(self) -> Lease:
        return self.claim_receipt.lease

    @property
    def completion(self) -> Completion:
        return self.release.completion


@dataclass(frozen=True)
class CurrentOrdinaryCommission:
    """Current enrolled project binding supplied to the protected publisher."""
    project: str
    scope: Scope
    repository: str
    branch: str
    installation_sha256: str
    commission_sha256: str
    coordinator_epoch: int
    native_identity: AuthorityIdentity

    def __post_init__(self):
        token(self.project)
        require(type(self.scope) is Scope and type(self.repository) is str and type(self.branch) is str
                and self.repository and self.branch and type(self.coordinator_epoch) is int
                and self.coordinator_epoch > 0 and type(self.native_identity) is AuthorityIdentity,
                "ordinary_successor_commission")
        pinned_sha(self.installation_sha256)
        pinned_sha(self.commission_sha256)
        require(self.installation_sha256 == self.commission_sha256,
                "ordinary_successor_commission_changed")


@dataclass(frozen=True)
class SuccessorOrdinaryGrant:
    """Pure `/v1/grant` preimage with a CAS pointer to the prior grant."""
    request_id: str
    scope: Scope
    source: SourcePin
    worker_session: str
    attempt_id: str
    reconstruction_sha256: str
    valid_until: int
    retention_evidence_sha256: str
    previous_grant_sha256: str
    max_response_bytes: int = 256 * 1024

    def __post_init__(self):
        require(type(self.scope) is Scope and type(self.source) is SourcePin,
                "ordinary_successor_grant_scope")
        for value in (self.request_id, self.worker_session, self.attempt_id):
            token(value)
        for value in (self.reconstruction_sha256, self.retention_evidence_sha256,
                      self.previous_grant_sha256):
            pinned_sha(value)
        wire_seconds(self.valid_until)
        require(type(self.max_response_bytes) is int and 0 < self.max_response_bytes <= 256 * 1024,
                "ordinary_successor_grant_retention")

    def body(self):
        return {"request_id": self.request_id, "previous_sha256": self.previous_grant_sha256, "grant": {
            "scope": asdict(self.scope), "source": asdict(self.source),
            "sessions": [self.worker_session], "attempt_ids": [self.attempt_id],
            "reconstruction_sha256": self.reconstruction_sha256, "valid_until": self.valid_until,
            "allow_comments": False, "allow_uploads": False, "allow_provider": True, "review_of": {},
            "result_retention": {"max_response_bytes": self.max_response_bytes,
                "max_retained_results": 1, "readers": [self.worker_session],
                "evidence_sha256": self.retention_evidence_sha256},
        }}


@dataclass(frozen=True)
class SuccessorOrdinaryPlan:
    """Source-only successor input; it is neither approval nor reclaim."""
    issue_identifier: str
    attempt: NativeAssignment
    predecessor: DeclinedOrdinaryPredecessorInput
    commission: CurrentOrdinaryCommission
    grant: SuccessorOrdinaryGrant
    stage: str = "investigate"
    read_paths: tuple[str, ...] = ()
    write_paths: tuple[str, ...] = ()

    def __post_init__(self):
        token(self.issue_identifier)
        require(type(self.attempt) is NativeAssignment
                and type(self.predecessor) is DeclinedOrdinaryPredecessorInput
                and type(self.commission) is CurrentOrdinaryCommission
                and type(self.grant) is SuccessorOrdinaryGrant, "ordinary_successor_input")
        require(self.stage == "investigate" and type(self.read_paths) is tuple
                and type(self.write_paths) is tuple and not self.read_paths and not self.write_paths,
                "ordinary_successor_effect_free")


@dataclass(frozen=True)
class OrdinarySuccessorPreview:
    """Existing receiver contracts rendered as data only."""
    assignment: NativeAssignment
    reclaim_request: ClaimRequest
    grant: SuccessorOrdinaryGrant
    predecessor: DeclinedOrdinaryPredecessorInput
    plan_sha256: str

    def __post_init__(self):
        require(type(self.assignment) is NativeAssignment and type(self.reclaim_request) is ClaimRequest
                and type(self.grant) is SuccessorOrdinaryGrant
                and type(self.predecessor) is DeclinedOrdinaryPredecessorInput,
                "ordinary_successor_preview")
        pinned_sha(self.plan_sha256)

    @property
    def reclaim_observe_body(self):
        return {"scope": asdict(self.reclaim_request.scope), "source": asdict(self.reclaim_request.source),
            "request_id": self.reclaim_request.request_id,
            "expected_coordinator_epoch": self.reclaim_request.expected_coordinator_epoch,
            "reconstruction_sha256": self.reclaim_request.reconstruction_sha256,
            "attempt_id": self.assignment.attempts[0], "previous": asdict(self.assignment.previous),
            "previous_completion_sha256": self.assignment.previous_completion_sha256}

    @property
    def grant_body(self):
        return self.grant.body()


def validate_successor_ordinary_plan(plan: SuccessorOrdinaryPlan) -> None:
    """Check immutable local relationships; the receiver validates live state."""
    require(type(plan) is SuccessorOrdinaryPlan, "ordinary_successor_plan")
    current, prior, commission, grant = plan.attempt, plan.predecessor, plan.commission, plan.grant
    require(current.previous == prior.lease
            and current.previous_completion_sha256 == prior.completion.receipt_sha256,
            "ordinary_successor_release_receipt")
    require(current.expected_grant_sha256 is None and current.first_intent_sha256 is None
            and len(current.attempts) == 1, "ordinary_successor_fresh_claim")
    require(current.attempts[0] != prior.previous_attempt_id
            and current.reconstruction_sha256 != prior.previous_reconstruction_sha256,
            "ordinary_successor_distinct_attempt")
    # Head/tree may advance; enrolled project/repository/branch may not.
    require(current.scope == prior.lease.fence.scope == commission.scope
            and current.source.repository == prior.claim.source.repository == commission.repository
            and current.source.branch == prior.claim.source.branch == commission.branch
            and commission.coordinator_epoch >= prior.lease.fence.coordinator_epoch
            and current.expected_coordinator_epoch == commission.coordinator_epoch,
            "ordinary_successor_scope_source_or_epoch")
    require(grant.scope == current.scope and grant.source == current.source
            and grant.attempt_id == current.attempts[0]
            and grant.reconstruction_sha256 == current.reconstruction_sha256
            and grant.previous_grant_sha256 == prior.previous_grant_sha256,
            "ordinary_successor_grant_cas")


def successor_ordinary_preview(plan: SuccessorOrdinaryPlan,
                               identity: AuthorityIdentity) -> OrdinarySuccessorPreview:
    """Render reclaim-observe and grant-CAS inputs without sending either."""
    validate_successor_ordinary_plan(plan)
    require(type(identity) is AuthorityIdentity, "ordinary_successor_identity")
    require(identity == plan.commission.native_identity
            and plan.grant.worker_session == identity.session_id,
            "ordinary_successor_current_identity")
    request = plan.attempt.claim(identity)
    require(request.scope == plan.commission.scope and request.source == plan.attempt.source
            and request.expected_coordinator_epoch == plan.commission.coordinator_epoch,
            "ordinary_successor_claim_contract")
    return OrdinarySuccessorPreview(plan.attempt, request, plan.grant, plan.predecessor,
                                    digest({"plan": asdict(plan)}))
