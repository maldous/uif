"""Typed preparation of one released ordinary generation's successor.

This module has no transport, workspace, or tracker effect.  It turns the
exact evidence retained for an explicitly declined/released ordinary attempt
into the two inputs already understood by the authority: the Control grant CAS
and Native's ``/v1/reclaim`` assignment.  Initial ordinary admission remains
separate and continues to require an absent claim.
"""

from dataclasses import asdict, dataclass

from ..effect_authority import Completion, Lease, Scope, SourcePin, pinned_sha, wire_seconds
from ..handoff_store import digest, require
from ..quota_handoff import token
from .ordinary_grant_caller import SuccessorOrdinaryGrant
from .remote_authority import NativeAssignment

_SCHEMA = 'uif.ordinary-successor-admission/1'


@dataclass(frozen=True)
class ReleasedOrdinaryPredecessor:
    """Authenticated predecessor facts; a caller cannot replace these with absence."""

    lease: Lease
    completion: Completion
    grant_sha256: str
    reconstruction_sha256: str

    def __post_init__(self):
        require(type(self.lease) is Lease and type(self.completion) is Completion
                and self.completion.fence == self.lease.fence and self.completion.accepted is False,
                'ordinary_successor_predecessor')
        pinned_sha(self.grant_sha256)
        pinned_sha(self.reconstruction_sha256)


@dataclass(frozen=True)
class ReclaimedOrdinaryAdmission:
    """Immutable inputs for exactly one no-write successor attempt."""

    project: str
    issue_identifier: str
    stage: str
    predecessor: ReleasedOrdinaryPredecessor
    assignment: NativeAssignment
    grant: SuccessorOrdinaryGrant
    replacement_evidence_sha256: str

    def __post_init__(self):
        token(self.project)
        require(type(self.issue_identifier) is str and type(self.stage) is str
                and self.stage == 'investigate' and type(self.predecessor) is ReleasedOrdinaryPredecessor
                and type(self.assignment) is NativeAssignment and type(self.grant) is SuccessorOrdinaryGrant,
                'ordinary_successor_admission')
        pinned_sha(self.replacement_evidence_sha256)
        prior = self.predecessor
        assignment = self.assignment
        require(len(assignment.attempts) == 1 and assignment.first_intent_sha256 is None
                and assignment.previous == prior.lease
                and assignment.previous_completion_sha256 == prior.completion.receipt_sha256
                and assignment.reconstruction_sha256 != prior.reconstruction_sha256
                and assignment.scope == prior.lease.fence.scope,
                'ordinary_successor_assignment')
        require((self.grant.scope, self.grant.source, self.grant.attempt_id,
                 self.grant.reconstruction_sha256,
                 self.grant.previous_grant_sha256)
                == (assignment.scope, assignment.source, assignment.attempts[0],
                    assignment.reconstruction_sha256, prior.grant_sha256),
                'ordinary_successor_grant')


def successor_reconstruction(*, predecessor, source, stage, attempt_id, coordinator_epoch,
                             replacement_evidence_sha256):
    """Canonical distinct reconstruction bound to the released generation.

    The caller supplies independently observed new stage/source evidence; this
    function does not inspect Linear, Git, or any protected authority store.
    """
    require(type(predecessor) is ReleasedOrdinaryPredecessor and type(source) is SourcePin
            and type(stage) is str and stage == 'investigate'
            and type(coordinator_epoch) is int and coordinator_epoch > 0,
            'ordinary_successor_reconstruction')
    token(attempt_id)
    pinned_sha(replacement_evidence_sha256)
    return digest({'schema': _SCHEMA, 'predecessor_fence': asdict(predecessor.lease.fence),
                   'predecessor_completion_sha256': predecessor.completion.receipt_sha256,
                   'predecessor_grant_sha256': predecessor.grant_sha256,
                   'predecessor_reconstruction_sha256': predecessor.reconstruction_sha256,
                   'source': asdict(source), 'stage': stage, 'attempt_id': attempt_id,
                   'coordinator_epoch': coordinator_epoch,
                   'replacement_evidence_sha256': replacement_evidence_sha256})


def prepare_reclaimed_ordinary_admission(*, project, issue_identifier, source, scope_sha256,
                                         predecessor, coordinator_epoch, worker_session, attempt_id,
                                         valid_until, retention_evidence_sha256,
                                         replacement_evidence_sha256):
    """Prepare, but never transmit, one authority-fenced reclaim successor."""
    require(type(source) is SourcePin and type(predecessor) is ReleasedOrdinaryPredecessor
            and type(coordinator_epoch) is int and coordinator_epoch > 0,
            'ordinary_successor_inputs')
    token(worker_session)
    token(attempt_id)
    pinned_sha(scope_sha256)
    pinned_sha(retention_evidence_sha256)
    pinned_sha(replacement_evidence_sha256)
    wire_seconds(valid_until)
    scope = predecessor.lease.fence.scope
    reconstruction = successor_reconstruction(predecessor=predecessor, source=source,
        stage='investigate', attempt_id=attempt_id, coordinator_epoch=coordinator_epoch,
        replacement_evidence_sha256=replacement_evidence_sha256)
    assignment = NativeAssignment(scope, source, reconstruction, scope_sha256, coordinator_epoch,
        (attempt_id,), previous=predecessor.lease,
        previous_completion_sha256=predecessor.completion.receipt_sha256)
    grant = SuccessorOrdinaryGrant('ordinary-reclaim-' + attempt_id, scope, source, worker_session,
        attempt_id, reconstruction, valid_until, retention_evidence_sha256, 256 * 1024,
        predecessor.grant_sha256)
    return ReclaimedOrdinaryAdmission(project, issue_identifier, 'investigate', predecessor,
                                      assignment, grant, replacement_evidence_sha256)
