"""Fixed Foo site adapter for the commissioned standing Control listener.

This module is deliberately a composition boundary.  The host binding supplies
the already enrolled Native observations and the existing reviewer custody;
this site turns those typed sources into the two Control listeners and its
bounded recovery tick.  It does not derive an approval from Linear, load a
credential value, or turn an empty standing-policy snapshot into a grant.
"""

from dataclasses import dataclass
from dataclasses import asdict
import os
from pathlib import Path
import re

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import require
from .ordinary_completion_recovery import bind_control_completion_recovery
from .ordinary_completion_reconcile import bind_completion_reconciliation
from .ordinary_completion_recovery_transport import (
    bind_native_completion_page_client,
    bind_native_completion_result_client,
)
from .ordinary_control_approved_plan_transport import bind_control_approved_plan_completion_ingress
from .ordinary_control_inputs import bind_snapshot_policy_reader
from .ordinary_control_inputs import ApprovedPolicyHead
from .ordinary_control_launch import (
    BoundedControlWakeInbox, ControlLaunchBinding, bind_control_settlement_recovery,
)
from .ordinary_owner_transport import (
    CONTROL_OUTCOME_WAKE, REVIEWER_DECISION_WAKE, OwnerEndpoint, _ADMISSION, _notify,
    settlement_wake_ingress, settlement_wake_port,
)
from .ordinary_review_evidence import resolve_ordinary_review
from .ordinary_review_journal import ReviewCustody
from .ordinary_review_read_transport import bind_reviewer_verdict_read_client
from .remote_authority import AccessTransport, UnixAuthorityTransport
from .standing_policy_store import bind_standing_policy_snapshot


def _path(value):
    require(isinstance(value, Path) and value.is_absolute() and value != Path('/')
            and '..' not in value.parts, 'ordinary_foo_control_site_path')
    return value


@dataclass(frozen=True)
class FooControlMaterial:
    """Pinned non-secret Foo values from the enrolled host binding.

    ``credential_file`` is a protected *reference*.  ``AccessTransport`` reads
    it only during its authenticated request; this adapter neither reads nor
    copies the credential.
    """

    release_binding_sha256: str
    installation_sha256: str
    coordinator_epoch: int
    native_uid: int
    control_uid: int
    identity: AuthorityIdentity
    control_identity: AuthorityIdentity
    authority_origin: str | None
    credential_file: Path | None
    systemd_credential_unit: str | None
    workspace_roots: dict
    native_prepare_endpoint: OwnerEndpoint
    native_workspace_endpoint: OwnerEndpoint
    native_completion_endpoint: OwnerEndpoint
    reviewer_verdict_endpoint: OwnerEndpoint
    writer_endpoint: OwnerEndpoint
    writer_journal_root: Path
    decision_root: Path
    completion_root: Path
    standing_policy_snapshot: Path
    baseline: ApprovedPolicyHead
    projects: tuple
    custody: ReviewCustody
    native_completion_ready_endpoint: OwnerEndpoint | None = None
    local_authority_endpoint: OwnerEndpoint | None = None
    local_authority_directory_uid: int | None = None

    def __post_init__(self):
        release, installation = (pinned_sha(self.release_binding_sha256),
                                 pinned_sha(self.installation_sha256))
        require(release == self.release_binding_sha256 and installation == self.installation_sha256
                and type(self.coordinator_epoch) is int and self.coordinator_epoch > 0
                and type(self.native_uid) is int and type(self.control_uid) is int
                and self.native_uid != self.control_uid
                and type(self.identity) is AuthorityIdentity
                and type(self.control_identity) is AuthorityIdentity
                and ((self.local_authority_endpoint is None
                      and self.local_authority_directory_uid is None
                      and type(self.authority_origin) is str and self.authority_origin.startswith('https://')
                      and isinstance(self.credential_file, Path))
                     or (type(self.local_authority_endpoint) is OwnerEndpoint
                         and type(self.local_authority_directory_uid) is int
                         and self.local_authority_directory_uid >= 0
                         and self.authority_origin is None and self.credential_file is None
                         and self.systemd_credential_unit is None))
                and (self.systemd_credential_unit is None or
                     (type(self.systemd_credential_unit) is str
                      and re.fullmatch(r'[A-Za-z0-9_.@-]+\.service', self.systemd_credential_unit)))
                and type(self.native_prepare_endpoint) is OwnerEndpoint
                and self.native_prepare_endpoint.uid == self.native_uid
                and type(self.native_workspace_endpoint) is OwnerEndpoint
                and self.native_workspace_endpoint.uid == self.native_uid
                and type(self.native_completion_endpoint) is OwnerEndpoint
                and self.native_completion_endpoint.uid == self.native_uid
                and (self.native_completion_ready_endpoint is None or (
                    type(self.native_completion_ready_endpoint) is OwnerEndpoint
                    and self.native_completion_ready_endpoint.uid == self.native_uid))
                and len({self.native_prepare_endpoint.path, self.native_workspace_endpoint.path,
                         self.native_completion_endpoint.path,
                         *( () if self.native_completion_ready_endpoint is None
                             else (self.native_completion_ready_endpoint.path,))}) ==
                    (3 if self.native_completion_ready_endpoint is None else 4)
                and type(self.reviewer_verdict_endpoint) is OwnerEndpoint
                and type(self.writer_endpoint) is OwnerEndpoint and self.writer_endpoint.uid == 0
                and type(self.baseline) is ApprovedPolicyHead
                and self.baseline.installation_sha256 == installation
                and type(self.projects) is tuple and bool(self.projects)
                and len(set(self.projects)) == len(self.projects)
                and set(self.projects) == set(self.workspace_roots)
                and type(self.custody) is ReviewCustody
                and self.reviewer_verdict_endpoint.uid == self.custody.reviewer_uid
                and (self.custody.native_uid, self.custody.reviewer_uid) !=
                    (self.native_uid, self.control_uid), 'ordinary_foo_control_site_material')
        if self.credential_file is not None:
            _path(self.credential_file)
        for path in (self.writer_journal_root, self.decision_root,
                     self.completion_root, self.standing_policy_snapshot, self.custody.directory):
            _path(path)
        require(all(isinstance(root, Path) and _path(root) for root in self.workspace_roots.values()),
                'ordinary_foo_control_site_material')
        if self.systemd_credential_unit is not None:
            require(self.credential_file == Path('/run/credentials') / self.systemd_credential_unit /
                    'authority-access.json', 'ordinary_foo_control_site_credential_mount')


@dataclass(frozen=True)
class FooControlSources:
    """Actual owner-installed readers/actions; no caller supplies these.

    Native scope and authority issue/source reads must be authenticated callbacks from the enrolled host
    runtime.  Passing a tracker client, a Linear status reader, or a generic
    callable discovered from a request is intentionally not supported here.
    """

    observe_native_scope: object
    observe_authority_issue: object
    observe_source: object
    resolve_approved: object = None
    prepare_candidate: object = None
    prepare_candidates: object = None

    def __post_init__(self):
        require(all(callable(value) for value in (
            self.observe_native_scope, self.observe_authority_issue, self.observe_source,
        )), 'ordinary_foo_control_site_sources')
        require((self.resolve_approved is None and self.prepare_candidate is None
                 and self.prepare_candidates is None)
                or (callable(self.resolve_approved) and callable(self.prepare_candidate)
                    and (self.prepare_candidates is None or callable(self.prepare_candidates))),
                'ordinary_foo_control_site_standing_sources')


def build_control_binding(*, material, sources):
    """Compose the real Control binding from fixed host material and sources."""
    require(type(material) is FooControlMaterial and type(sources) is FooControlSources,
            'ordinary_foo_control_site_binding')
    transport = _transport(material)
    resolve_current_result = bind_native_completion_result_client(
        endpoint=material.native_completion_endpoint, owner_uid=material.control_uid,
        release_sha256=material.release_binding_sha256)

    def prepare_workspace(hint, reviewed):
        """Ask enrolled Native to prepare its exact workspace; ACK is not evidence."""
        del reviewed
        _notify(material.native_prepare_endpoint, material.release_binding_sha256,
                _ADMISSION, hint, 50 if sources.prepare_candidate is not None else 5)

    verdict = bind_reviewer_verdict_read_client(
        endpoint=material.reviewer_verdict_endpoint, reviewer=material.custody.reviewer,
        control_uid=material.control_uid, release_sha256=material.release_binding_sha256)
    read_approved = sources.resolve_approved
    if read_approved is None:
        read_approved = bind_snapshot_policy_reader(snapshot_path=material.standing_policy_snapshot,
            baseline=material.baseline, projects=material.projects)
    def resolve_reviewed(signal):
        approval = verdict(signal)
        if approval is None:
            return None
        return resolve_ordinary_review(
            signal, resolve_current=resolve_current_result,
            resolve_approval=lambda _: approval, reviewer_identity=material.custody.reviewer)

    completion_wake = None
    if material.native_completion_ready_endpoint is not None:
        completion_wake = settlement_wake_port(
            endpoint=material.native_completion_ready_endpoint,
            release_sha256=material.release_binding_sha256, kind=CONTROL_OUTCOME_WAKE)
    reconcile = bind_completion_reconciliation(
        root=material.completion_root, transport=transport,
        control_identity=material.control_identity,
        installation_sha256=material.installation_sha256, projects=material.projects,
        resolve_reviewed=resolve_reviewed,
        on_retained_completion=(None if completion_wake is None
                                else lambda event: completion_wake(event.signal)),
    )
    completion = bind_control_approved_plan_completion_ingress(
        control_uid=material.control_uid, native_uid=material.native_uid,
        release_sha256=material.release_binding_sha256, root=material.completion_root,
        projects=material.projects, transport=transport,
        control_identity=material.control_identity,
        installation_sha256=material.installation_sha256,
        read_approved=read_approved, resolve_reviewed=resolve_reviewed)
    read_native = bind_native_completion_page_client(
        endpoint=material.native_completion_endpoint, owner_uid=material.control_uid,
        release_sha256=material.release_binding_sha256)
    recovery = bind_control_completion_recovery(
        control_uid=material.control_uid, custody=material.custody,
        projects=material.projects, read_native=read_native, reconcile=reconcile)
    inbox = BoundedControlWakeInbox(projects=material.projects)
    review_ready = settlement_wake_ingress(
        kind=REVIEWER_DECISION_WAKE, sender_uid=material.reviewer_verdict_endpoint.uid,
        release_sha256=material.release_binding_sha256, receive=inbox.enqueue)
    recovery = bind_control_settlement_recovery(
        recovery=recovery, reconcile=reconcile, inbox=inbox)
    return ControlLaunchBinding(
        release_binding_sha256=material.release_binding_sha256,
        installation_sha256=material.installation_sha256,
        expected_coordinator_epoch=material.coordinator_epoch,
        native_uid=material.native_uid, control_uid=material.control_uid,
        identity=material.identity, control_identity=material.control_identity,
        transport=transport, workspace_roots=dict(material.workspace_roots),
        native_endpoint=material.native_workspace_endpoint,
        writer_endpoint=material.writer_endpoint,
        writer_journal_root=material.writer_journal_root,
        decision_root=material.decision_root,
        standing_policy_snapshot=material.standing_policy_snapshot,
        baseline=material.baseline, projects=material.projects,
        observe_native_scope=sources.observe_native_scope,
        observe_authority_issue=sources.observe_authority_issue,
        observe_source=sources.observe_source,
        prepare_workspace=prepare_workspace,
        completion_ingress=completion, recovery_tick=recovery,
        reviewer_uid=material.reviewer_verdict_endpoint.uid,
        review_ready_ingress=review_ready,
        resolve_approved=sources.resolve_approved, prepare_candidate=sources.prepare_candidate,
        prepare_candidates=sources.prepare_candidates)


def _transport(material):
    require(type(material) is FooControlMaterial, 'ordinary_foo_control_site_binding')
    if material.local_authority_endpoint is not None:
        return UnixAuthorityTransport(material.local_authority_endpoint.path,
            peer_uid=material.local_authority_endpoint.uid,
            directory_uid=material.local_authority_directory_uid)
    args = {} if material.systemd_credential_unit is None else {
        'systemd_credential_unit': material.systemd_credential_unit,
    }
    return AccessTransport(material.authority_origin, material.credential_file, **args)


def verify_control_startup(material):
    """Verify the actual Control authority and policy before listeners bind.

    This is a read-only GET plus an atomic policy read.  In particular an empty
    snapshot is returned as zero entries, not converted into eligibility or an
    approval.  It needs none of the Native issue/result callbacks, so an
    enrolled host can prove its Control credential mount before completing the
    separate Native source adapter.
    """
    require(type(material) is FooControlMaterial
            and os.getuid() == os.geteuid() == material.control_uid,
            'ordinary_foo_control_site_role')
    status = _transport(material).request('/v1/status')
    require(type(status) is dict
            and all(status.get(key) == value for key, value in asdict(material.control_identity).items())
            and status.get('role') == 'control'
            and status.get('installation_sha256') == material.installation_sha256
            and status.get('commissioned_sha256') == material.installation_sha256
            and status.get('coordinator_epoch') == material.coordinator_epoch
            and status.get('stopped') is False,
            'ordinary_foo_control_site_authority')
    head, envelope = bind_standing_policy_snapshot(
        snapshot_path=material.standing_policy_snapshot,
        installation_sha256=material.installation_sha256,
        projects=material.projects)()
    require(head.generation > material.baseline.generation or head == material.baseline,
            'ordinary_foo_control_site_policy_rollback')
    return {'role': 'control', 'installation_sha256': material.installation_sha256,
            'coordinator_epoch': material.coordinator_epoch,
            'policy_generation': head.generation, 'policy_sha256': head.policy_sha256,
            'approved_entries': len(envelope['entries'])}


def get_inputs(*, assembly, stop, normal_owner=None, successor=None):
    """Return Control launch inputs from the fixed enrolled Foo host adapter.

    The adapter is fixed in the installed package rather than selected by a
    manifest or site record.  It is responsible for returning the protected
    non-secret material plus the real Native/authority callbacks above.
    """
    del stop
    require(successor is None or normal_owner is not None, 'ordinary_foo_successor_owner')
    from .ordinary_foo_control_host_binding import load_control_host_binding

    material, sources = load_control_host_binding(assembly=assembly)
    binding = build_control_binding(material=material, sources=sources)
    from .ordinary_role_assembly import AUTHOR_SETTLEMENT_SCHEMA
    if assembly.schema in ('uif.ordinary-role-assembly/7', AUTHOR_SETTLEMENT_SCHEMA):
        from dataclasses import replace
        from .assess_only_completion import bind_foo_assess_control_wake
        binding = replace(binding, assess_wake_ingress=bind_foo_assess_control_wake(material=material))
    if assembly.schema == AUTHOR_SETTLEMENT_SCHEMA:
        from .author_terminal_lifecycle import build_foo_author_settlement_lane
        binding = replace(binding, author_settlement_ingress=build_foo_author_settlement_lane(
            material=material, transport=binding.transport))
    if normal_owner is not None:
        from ..stokowski_foo_normal_owner_configuration import (
            build_foo_configured_normal_control, read_foo_normal_owner_configuration,
        )
        # Provided by the pinned site wrapper, never by host JSON or RPC.
        optional = {'observe_issue', 'resolve_delivery_policy_pin', 'observe_candidate', 'read_terminal'}
        retained = {'read_retained_plan', 'pin_retained_plan', 'observe_retained_source'}
        metadata = {'path', 'sha256', 'clock'}
        mode = normal_owner.get('publication_only', False) if type(normal_owner) is dict else None
        require(type(normal_owner) is dict and type(mode) is bool
                and set(normal_owner) - optional - {'publication_only'} in (
                    metadata | retained, metadata | {'retained_source_records'})
                and all(callable(normal_owner[key]) for key in normal_owner.keys() - {
                    'path', 'sha256', 'retained_source_records', 'publication_only'}),
                'ordinary_foo_control_normal_owner')
        config = read_foo_normal_owner_configuration(normal_owner['path'], normal_owner['sha256'])
        from ..stokowski_foo_normal_control_readers import (
            bind_fresh_control_issue_reader, bind_foo_stage_policy_head,
            bind_foo_normal_control_retained_ports,
        )
        from ..stokowski_foo_normal_owner_configuration import _site
        ports = {key: value for key, value in normal_owner.items()
                 if key not in {'path', 'sha256', 'retained_source_records', 'publication_only'}}
        if 'retained_source_records' in normal_owner:
            ports.update(bind_foo_normal_control_retained_ports(
                material=material, source_records=normal_owner['retained_source_records']))
        if 'observe_issue' not in ports:
            ports['observe_issue'] = bind_fresh_control_issue_reader(material=material,
                read_writable_plan=_site(config, sources.observe_source)['read_writable_plan'])
        if 'resolve_delivery_policy_pin' not in ports:
            ports['resolve_delivery_policy_pin'] = bind_foo_stage_policy_head(
                directory=config.stage_policies, installation_sha256=config.installation_sha256)
        if 'observe_candidate' not in ports:
            from ..stokowski_foo_normal_candidate_transport import bind_foo_control_normal_candidate_reader
            ports['observe_candidate'] = bind_foo_control_normal_candidate_reader(
                endpoint=material.native_workspace_endpoint, control_uid=material.control_uid,
                release_sha256=material.release_binding_sha256)
        if 'read_terminal' not in ports:
            from ..stokowski_foo_normal_terminal_transport import bind_foo_control_retired_terminal_reader
            ports['read_terminal'] = bind_foo_control_retired_terminal_reader(
                endpoint=material.native_workspace_endpoint, control_uid=material.control_uid,
                release_sha256=material.release_binding_sha256, publication_only=mode)
        binding = build_foo_configured_normal_control(
            config=config, assembly=assembly, material=material, binding=binding,
            observe_source=sources.observe_source, publication_only=mode,
            **ports, **({} if successor is None else {'successor': successor}),
        )
    return {'binding': binding}


def bind_stopped_author_owner(*, assembly, binding, read_retained_plan,
                              read_native_no_start, workspace_observer,
                              read_quiescence, clock, expected_fence_sha256=None):
    """Mount only under the selected Control owner, outside normal intake.

    The fixed owner site supplies these readers from the enrolled custody
    bindings. A maintenance request cannot select them or supply evidence.
    """
    from .ordinary_role_assembly import EnrolledAssembly
    from ..stokowski_control_stopped_author import bind_enrolled_stopped_author_control

    def verify_owner():
        require(type(assembly) is EnrolledAssembly and type(binding) is ControlLaunchBinding
                and assembly.role == 'control'
                and os.getuid() == os.geteuid() == assembly.uid == binding.control_uid
                and os.getegid() == assembly.gid
                and (assembly.release_sha256, assembly.installation_sha256) ==
                    (binding.release_binding_sha256, binding.installation_sha256),
                'foo_stopped_author_control_owner')

    verify_owner()
    attest = bind_enrolled_stopped_author_control(
        binding=binding, read_retained_plan=read_retained_plan,
        read_native_no_start=read_native_no_start, workspace_observer=workspace_observer,
        read_quiescence=read_quiescence, clock=clock, expected_fence_sha256=expected_fence_sha256)

    def process(hint, attempt, claim_request, admission_original):
        verify_owner()
        return attest(hint, attempt, claim_request, admission_original)

    return process
