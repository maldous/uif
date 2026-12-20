"""Generation-addressed, no-replay successor projection material.

This record is intentionally separate from the initial ``<issue>.json``
ordinary provision record.  It preserves the predecessor's released original
and makes a Control/National owner choose one explicit new stage instance
before it can mount a successor.  It is a pure encoder/reader: it issues no
grant, performs no reclaim, and creates no workspace.
"""

from dataclasses import asdict, dataclass
import re
from uuid import UUID

from ..effect_authority import AuthorityIdentity, Completion, Lease, Scope, SourcePin, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import LinearKey, token
from .ordinary_grant_caller import SuccessorOrdinaryGrant
from .ordinary_successor_admission import (
    ReclaimedOrdinaryAdmission,
    ReleasedOrdinaryPredecessor,
)
from .remote_authority import NativeAssignment, _lease

_SCHEMA = 'uif.ordinary-successor-projection/1'
_UUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')
_LIMIT = 32 * 1024


@dataclass(frozen=True)
class ProtectedSuccessorStage:
    """Owner-issued new stage instance; status or a previous result is not one."""

    stage: str
    instance: str
    evidence_sha256: str
    predecessor_stage_evidence_sha256: str

    def __post_init__(self):
        require(self.stage == 'investigate', 'ordinary_successor_stage')
        token(self.instance)
        pinned_sha(self.evidence_sha256)
        pinned_sha(self.predecessor_stage_evidence_sha256)
        require(self.evidence_sha256 != self.predecessor_stage_evidence_sha256,
                'ordinary_successor_stage_not_distinct')


@dataclass(frozen=True)
class SuccessorStageProjection:
    """One protected generation + stage instance, preserving both originals."""

    admission: ReclaimedOrdinaryAdmission
    stage: ProtectedSuccessorStage
    native_identity: AuthorityIdentity

    def __post_init__(self):
        require(type(self.admission) is ReclaimedOrdinaryAdmission
                and type(self.stage) is ProtectedSuccessorStage
                and type(self.native_identity) is AuthorityIdentity
                and self.stage.stage == self.admission.stage
                and self.stage.evidence_sha256 == self.admission.replacement_evidence_sha256
                and self.native_identity.session_id == self.admission.grant.worker_session,
                'ordinary_successor_projection')

    @property
    def generation(self):
        return self.admission.predecessor.lease.fence.generation + 1

    def key(self):
        issue = self.admission.assignment.scope.key.issue_id
        require(_UUID.fullmatch(issue) and str(UUID(issue)) == issue,
                'ordinary_successor_projection_issue')
        return {'issue_id': issue, 'generation': self.generation,
                'stage': self.stage.stage, 'stage_instance': self.stage.instance}

    def filename(self):
        """One immutable successor record per issue generation, never overwrite initial."""
        return f"{self.key()['issue_id']}.g{self.generation}.json"

    def record(self):
        admission = self.admission
        return {'schema': _SCHEMA, 'key': self.key(), 'stage': asdict(self.stage),
                'predecessor': {'lease': asdict(admission.predecessor.lease),
                                'completion': asdict(admission.predecessor.completion),
                                'grant_sha256': admission.predecessor.grant_sha256,
                                'reconstruction_sha256': admission.predecessor.reconstruction_sha256},
                'successor': {'project': admission.project,
                              'issue_identifier': admission.issue_identifier,
                              'replacement_evidence_sha256': admission.replacement_evidence_sha256,
                              'native_identity': asdict(self.native_identity),
                              'assignment': asdict(admission.assignment),
                              'grant': asdict(admission.grant),
                              'grant_sha256': digest(admission.grant.body()['grant']),
                              'reclaim_original_id': admission.assignment.claim(
                                  self.native_identity).request_id}}


def successor_projection_bytes(admission, stage, native_identity):
    """Return canonical immutable bytes suitable for an owner no-replace journal."""
    projection = SuccessorStageProjection(admission, stage, native_identity)
    raw = wire(projection.record())
    require(len(raw) <= _LIMIT, 'ordinary_successor_projection_size')
    return raw


def read_successor_projection(raw, *, issue_id):
    """Read an exact successor record without treating it as live authority."""
    require(type(raw) is bytes and type(issue_id) is str and _UUID.fullmatch(issue_id)
            and len(raw) <= _LIMIT, 'ordinary_successor_projection_record')
    value = decode(raw, limit=_LIMIT)
    require(type(value) is dict and raw == wire(value)
            and value.keys() == {'schema', 'key', 'stage', 'predecessor', 'successor'}
            and value['schema'] == _SCHEMA and value['key']['issue_id'] == issue_id,
            'ordinary_successor_projection_record')
    predecessor = value['predecessor']
    successor = value['successor']
    prior_lease = _lease(predecessor['lease'])
    previous = ReleasedOrdinaryPredecessor(prior_lease,
        Completion(prior_lease.fence, predecessor['completion']['accepted'],
                   predecessor['completion']['receipt_sha256']),
        predecessor['grant_sha256'], predecessor['reconstruction_sha256'])
    assignment_data = successor['assignment']
    scope_data = assignment_data['scope']
    scope = Scope(scope_data['repository_id'], LinearKey.from_record(scope_data['key']))
    assignment = NativeAssignment(scope, SourcePin(**assignment_data['source']),
        assignment_data['reconstruction_sha256'], assignment_data['scope_sha256'],
        assignment_data['expected_coordinator_epoch'], tuple(assignment_data['attempts']),
        _lease(assignment_data['previous']) if assignment_data['previous'] is not None else None,
        assignment_data['previous_completion_sha256'], assignment_data['first_intent_sha256'],
        assignment_data['expected_grant_sha256'])
    grant_data = successor['grant']
    grant = SuccessorOrdinaryGrant(
        request_id=grant_data['request_id'],
        scope=Scope(grant_data['scope']['repository_id'], LinearKey.from_record(grant_data['scope']['key'])),
        source=SourcePin(**grant_data['source']), worker_session=grant_data['worker_session'],
        attempt_id=grant_data['attempt_id'], reconstruction_sha256=grant_data['reconstruction_sha256'],
        valid_until=grant_data['valid_until'], retention_evidence_sha256=grant_data['retention_evidence_sha256'],
        max_response_bytes=grant_data['max_response_bytes'],
        previous_grant_sha256=grant_data['previous_grant_sha256'])
    admission = ReclaimedOrdinaryAdmission(successor['project'], successor['issue_identifier'],
        value['key']['stage'], previous, assignment, grant,
        successor['replacement_evidence_sha256'])
    stage = ProtectedSuccessorStage(**value['stage'])
    projection = SuccessorStageProjection(admission, stage, AuthorityIdentity(**successor['native_identity']))
    require(projection.key() == value['key']
            and successor['grant_sha256'] == digest(grant.body()['grant'])
            and successor['reclaim_original_id'] == assignment.claim(
                projection.native_identity).request_id
            and raw == successor_projection_bytes(admission, stage, projection.native_identity),
            'ordinary_successor_projection_changed')
    return projection
