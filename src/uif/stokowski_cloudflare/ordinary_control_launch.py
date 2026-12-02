"""Production composition for the enrolled standing Control role.

The role reads an atomic, root-published approval snapshot and connects it to
the already authenticated native workspace observer and file-only assignment
writer.  It deliberately contains no approval publisher, credential loader,
or grant invocation.  A zero-entry snapshot is therefore a useful authenticated
commissioning state without authorising any issue.
"""
from dataclasses import asdict, dataclass
import os
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import require
from .ordinary_control_inputs import ApprovedPolicyHead
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_owner_runtime import bind_split_control_admission
from .remote_authority import AccessTransport
from .standing_policy_store import bind_standing_policy_snapshot


def _protected_directory(path):
    require(isinstance(path, Path) and path.is_absolute() and path != Path('/')
            and '..' not in path.parts, 'ordinary_control_launch_path')
    return path


@dataclass(frozen=True)
class ControlLaunchBinding:
    """Inputs supplied by the enrolled Control owner’s protected manifest.

    Callback values are installed owner actions.  The launcher accepts them as
    dependencies so it neither opens a second authority route nor derives an
    approval from Linear status or a local request.
    """

    release_binding_sha256: str
    installation_sha256: str
    expected_coordinator_epoch: int
    native_uid: int
    control_uid: int
    identity: AuthorityIdentity
    control_identity: AuthorityIdentity
    transport: AccessTransport
    workspace_roots: dict
    native_endpoint: OwnerEndpoint
    writer_endpoint: OwnerEndpoint
    writer_journal_root: Path
    decision_root: Path
    standing_policy_snapshot: Path
    baseline: ApprovedPolicyHead
    projects: tuple
    observe_native_scope: object
    observe_authority_issue: object
    observe_source: object
    prepare_workspace: object
    completion_ingress: object
    recovery_tick: object
    resolve_approved: object = None
    prepare_candidate: object = None
    prepare_candidates: object = None

    def __post_init__(self):
        release = pinned_sha(self.release_binding_sha256)
        installation = pinned_sha(self.installation_sha256)
        require(release == self.release_binding_sha256 and installation == self.installation_sha256
                and type(self.native_uid) is int and type(self.control_uid) is int
                and 0 < self.native_uid < 2**32 - 1 and 0 < self.control_uid < 2**32 - 1
                and type(self.expected_coordinator_epoch) is int
                and self.expected_coordinator_epoch > 0
                and self.native_uid != self.control_uid
                and type(self.identity) is AuthorityIdentity
                and type(self.control_identity) is AuthorityIdentity
                and type(self.transport) is AccessTransport
                and type(self.native_endpoint) is OwnerEndpoint
                and self.native_endpoint.uid == self.native_uid
                and type(self.writer_endpoint) is OwnerEndpoint
                and self.writer_endpoint.uid == 0
                and type(self.baseline) is ApprovedPolicyHead
                and self.baseline.installation_sha256 == installation
                and type(self.projects) is tuple and bool(self.projects)
                and all(type(project) is str and project for project in self.projects)
                and len(set(self.projects)) == len(self.projects)
                and isinstance(self.workspace_roots, dict)
                and self.workspace_roots.keys() == set(self.projects)
                and all(isinstance(root, Path) for root in self.workspace_roots.values())
                and all(callable(value) for value in (
                    self.observe_native_scope, self.observe_authority_issue,
                    self.observe_source, self.prepare_workspace,
                    self.completion_ingress, self.recovery_tick)),
                'ordinary_control_launch_binding')
        require((self.resolve_approved is None and self.prepare_candidate is None)
                or (callable(self.resolve_approved) and callable(self.prepare_candidate)),
                'ordinary_control_launch_standing_binding')
        require(self.prepare_candidates is None or (callable(self.prepare_candidates)
                and callable(self.prepare_candidate)), 'ordinary_control_launch_batch_binding')
        _protected_directory(self.writer_journal_root)
        _protected_directory(self.decision_root)
        _protected_directory(self.standing_policy_snapshot)


def observe_standing_policy(binding):
    """Read one atomic policy image under the enrolled Control identity.

    This returns only the public head metadata and entry count.  It cannot
    issue a grant, create an approval, or reveal a protected plan envelope.
    """
    require(type(binding) is ControlLaunchBinding
            and os.getuid() == os.geteuid() == binding.control_uid,
            'ordinary_control_launch_role')
    head, envelope = bind_standing_policy_snapshot(
        snapshot_path=binding.standing_policy_snapshot,
        installation_sha256=binding.installation_sha256,
        projects=binding.projects)()
    require(head.generation > binding.baseline.generation or head == binding.baseline,
            'ordinary_control_launch_policy_rollback')
    return {'generation': head.generation, 'policy_sha256': head.policy_sha256,
            'entries': len(envelope['entries'])}


def verify_control_authority(binding):
    """GET the already-mounted authority identity without issuing an effect."""
    require(type(binding) is ControlLaunchBinding
            and os.getuid() == os.geteuid() == binding.control_uid,
            'ordinary_control_launch_role')
    status = binding.transport.request('/v1/status')
    require(type(status) is dict
            and all(status.get(key) == value for key, value in asdict(binding.control_identity).items())
            and status.get('role') == 'control'
            and status.get('installation_sha256') == binding.installation_sha256
            and status.get('commissioned_sha256') == binding.installation_sha256
            and status.get('stopped') is False
            and type(status.get('coordinator_epoch')) is int
            and status['coordinator_epoch'] == binding.expected_coordinator_epoch,
            'ordinary_control_launch_authority')
    return {'role': 'control', 'installation_sha256': binding.installation_sha256,
            'coordinator_epoch': status['coordinator_epoch']}


def build_control_admission(binding):
    """Build the sole Control admission ingress from the protected binding.

    The returned callback is served by the role driver.  This function only
    composes previously enrolled actions and validates the current empty or
    approved policy state.  It does not call the authority or writer.
    """
    require(type(binding) is ControlLaunchBinding
            and os.getuid() == os.geteuid() == binding.control_uid,
            'ordinary_control_launch_role')
    observe_standing_policy(binding)
    verify_control_authority(binding)
    standing = {} if binding.resolve_approved is None else {
        'resolve_approved': binding.resolve_approved, 'prepare_candidate': binding.prepare_candidate}
    if binding.prepare_candidates is not None:
        standing['prepare_candidates'] = binding.prepare_candidates
    return bind_split_control_admission(
        release_binding_sha256=binding.release_binding_sha256,
        installation_sha256=binding.installation_sha256,
        native_uid=binding.native_uid,
        control_uid=binding.control_uid,
        identity=binding.identity,
        control_identity=binding.control_identity,
        transport=binding.transport,
        workspace_roots=dict(binding.workspace_roots),
        native_endpoint=binding.native_endpoint,
        writer_endpoint=binding.writer_endpoint,
        writer_journal_root=binding.writer_journal_root,
        decision_root=binding.decision_root,
        baseline=binding.baseline,
        projects=binding.projects,
        policy_path=None,
        observe_approved_head=None,
        standing_policy_snapshot=binding.standing_policy_snapshot,
        observe_native_scope=binding.observe_native_scope,
        observe_authority_issue=binding.observe_authority_issue,
        observe_source=binding.observe_source,
        prepare_workspace=binding.prepare_workspace,
        coalesce_native_scope=binding.prepare_candidates is not None, **standing)


def build_control_role_ports(*, assembly, binding):
    """Return the Control role's two served interfaces and recovery tick.

    Completion and recovery are already independently bound by their existing
    custodian.  This composition keeps their input authority explicit and does
    not merge them with admission or use a synthetic replacement callback.
    """
    from .ordinary_role_assembly import EnrolledAssembly

    require(type(assembly) is EnrolledAssembly and assembly.role == 'control'
            and assembly.uid == binding.control_uid
            and assembly.release_sha256 == binding.release_binding_sha256
            and assembly.installation_sha256 == binding.installation_sha256
            and dict(assembly.peer_uids) == {
                'admission': binding.native_uid, 'completion': binding.native_uid},
            'ordinary_control_launch_assembly')
    admission = build_control_admission(binding)
    return ({'admission': admission, 'completion': binding.completion_ingress},
            binding.recovery_tick)
