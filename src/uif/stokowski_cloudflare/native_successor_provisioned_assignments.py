"""Read one explicitly projected ordinary successor without reopening gen-1."""

from dataclasses import dataclass
from pathlib import Path

from ..effect_authority import AuthorityIdentity, Completion, Scope
from ..handoff_store import require
from .native_provisioned_assignments import _read
from .ordinary_successor_projection import read_successor_projection
from .remote_authority import NativeAssignment


@dataclass(frozen=True)
class SuccessorAdmissionView:
    assignment: NativeAssignment
    project: str
    stage: str
    stage_instance: str

    def admissions(self):
        return {self.stage: {'project': self.project,
                             'scope_sha256': self.assignment.scope_sha256,
                             'attempt': self.assignment.attempts[0],
                             'read_paths': [], 'write_roots': []}}


def successor_owner_record(root, issue_id, generation, *, identity, epoch, workspace_id,
                           project_scope, read_prior_release, observe_reclaim, limit=32 * 1024):
    """Read only an explicit next generation after authenticated release proof.

    ``read_prior_release`` and ``observe_reclaim`` are existing authenticated
    authority reads supplied by the Native owner.  Neither callback may create
    a release, claim, grant, or successor.  ``None`` from observe is the sole
    unstarted state; a different generation is never inferred from absence.
    """
    require(type(identity) is AuthorityIdentity and type(generation) is int and generation > 1
            and type(workspace_id) is str and callable(project_scope)
            and callable(read_prior_release) and callable(observe_reclaim),
            'ordinary_successor_consumer_inputs')
    try:
        raw = _read(Path(root) / f'{issue_id}.g{generation}.json', limit)
        projection = read_successor_projection(raw, issue_id=issue_id)
        admission = projection.admission
        assignment = admission.assignment
        require(projection.generation == generation and projection.native_identity == identity
                and assignment.expected_coordinator_epoch == epoch
                and assignment.scope.key.workspace_id == workspace_id
                and assignment.scope == project_scope(admission.project, issue_id, assignment.source)
                and assignment.previous is not None
                and assignment.previous.fence.generation + 1 == generation,
                'ordinary_successor_consumer_projection')
        released = read_prior_release(assignment.previous, admission.predecessor.completion)
        require(type(released) is Completion and released == admission.predecessor.completion
                and released.accepted is False and released.fence == assignment.previous.fence,
                'ordinary_successor_consumer_release')
        current = observe_reclaim(assignment)
        require(current is None or (current.fence.generation == generation
                and current.fence.scope == assignment.scope and current.fence.source == assignment.source
                and current.fence.owner_session == identity.session_id),
                'ordinary_successor_consumer_generation')
        return SuccessorAdmissionView(assignment, admission.project, projection.stage.stage,
                                      projection.stage.instance)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return None
