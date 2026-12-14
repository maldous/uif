"""Fixed Foo Native site for live ordinary-control evidence.

The protected host binding supplies only fixed paths, endpoint identities and
callbacks rooted in installed owner custody. This module never lets a manifest
select a Python callback and never treats a Linear state as approval.
"""

from dataclasses import asdict, dataclass
from pathlib import Path

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, require
from .ordinary_admission_evidence import OrdinaryAdmissionEvidence
from .ordinary_native_evidence_transport import bind_native_control_evidence_ingress
from .ordinary_native_source import ApprovedNativeScope
from .ordinary_owner_transport import OwnerEndpoint


def _path(value):
    require(isinstance(value, Path) and value.is_absolute() and value != Path('/')
            and '..' not in value.parts, 'ordinary_foo_native_site_path')
    return value


@dataclass(frozen=True)
class FooNativeMaterial:
    release_binding_sha256: str
    installation_sha256: str
    native_uid: int
    control_uid: int
    projects: tuple
    workspace_roots: dict
    journal_root: Path
    control_workspace_endpoint: OwnerEndpoint
    candidate_batch: bool = False
    settlement_wake: bool = False

    def __post_init__(self):
        release, installation = (pinned_sha(self.release_binding_sha256),
                                 pinned_sha(self.installation_sha256))
        require((release, installation) == (self.release_binding_sha256, self.installation_sha256)
                and type(self.native_uid) is int and type(self.control_uid) is int
                and self.native_uid != self.control_uid
                and type(self.projects) is tuple and bool(self.projects)
                and set(self.projects) == set(self.workspace_roots)
                and type(self.control_workspace_endpoint) is OwnerEndpoint
                and self.control_workspace_endpoint.uid == self.control_uid
                and type(self.candidate_batch) is bool and type(self.settlement_wake) is bool,
                'ordinary_foo_native_site_material')
        _path(self.journal_root)
        require(all(isinstance(root, Path) and _path(root) for root in self.workspace_roots.values()),
                'ordinary_foo_native_site_material')


@dataclass(frozen=True)
class FooNativeSources:
    """Pinned installed callbacks, never request-selected callbacks."""

    authorization: object
    observe_source: object
    observe_workspace: object

    def __post_init__(self):
        require(all(callable(item) for item in (
            self.authorization, self.observe_source, self.observe_workspace,
        )), 'ordinary_foo_native_site_sources')


def build_native_inputs(*, material, sources, composition):
    """Bind live Native tracker/authority reads to separate protected approval."""
    require(type(material) is FooNativeMaterial and type(sources) is FooNativeSources,
            'ordinary_foo_native_site_binding')

    def approved_scope(hint):
        entry = sources.authorization(hint)
        if entry is None:
            # An empty protected policy store remains empty; it does not become
            # an eligible issue merely because the tracker currently has one.
            raise Hold('ordinary_foo_native_site_approval_absent')
        attempt = entry.plan.attempt
        require(entry.installation_sha256 == material.installation_sha256
                and (attempt.project if hasattr(attempt, 'project') else entry.plan.project) == hint.project
                and attempt.scope.key.issue_id == hint.issue_id
                and attempt.scope_sha256 == hint.scope_sha256,
                'ordinary_foo_native_site_approval_changed')
        return ApprovedNativeScope(attempt.scope, attempt.source, entry.installation_sha256,
                                   attempt.expected_coordinator_epoch, True)

    broker = composition.install_ordinary_native_broker(
        projects=material.projects, approved_scope=approved_scope,
        observe_source=sources.observe_source, timeout=25)
    observe_raw_candidates = None
    if material.candidate_batch:
        from .ordinary_candidate_authority_batch import OrdinaryCandidateAuthorityBatch
        epoch = composition.installation()['coordinator_epoch']
        batch = OrdinaryCandidateAuthorityBatch(composition.remote.transport,
            installation_sha256=material.installation_sha256,
            coordinator_epoch=epoch)
        broker.install_raw_candidate_batch(batch.read_raw,
            installation_sha256=material.installation_sha256,
            coordinator_epoch=epoch)
        observe_raw_candidates = broker.observe_raw_ordinary_candidates
    settlement_wake = broker.install_settlement_wake() if material.settlement_wake else None
    evidence = OrdinaryAdmissionEvidence.from_owner_observations(
        authorization=sources.authorization, observe_native_scope=broker.observe_native_scope,
        observe_authority_issue=broker.observe_authority_issue,
        observe_source=broker.observe_source, observe_workspace=sources.observe_workspace)
    ingress = bind_native_control_evidence_ingress(
        native_uid=material.native_uid, control_uid=material.control_uid,
        release_sha256=material.release_binding_sha256,
        observe_native_scope=broker.observe_native_scope,
        observe_authority_issue=broker.observe_authority_issue,
        observe_source=broker.observe_source,
        observe_raw_candidate=broker.observe_raw_ordinary_candidate,
        observe_raw_candidates=observe_raw_candidates)
    return {'evidence': evidence, 'journal_root': material.journal_root,
            'workspace_roots': dict(material.workspace_roots), 'projects': material.projects,
            'evidence_ingress': ingress, 'settlement_wake': settlement_wake}


def bind_foo_historical_review(*, historical, installation_sha256, profile_sha256, pool_prepare):
    """Bind the sealed original to its current result and Native Pool preparation."""
    from .ordinary_completion_recovery import CompletionRecoveryPage
    from .ordinary_native_source import (prepare_historical_native_review_from_disk,
        read_historical_native_review_custody, read_historical_ordinary_review_bootstrap,
        read_historical_review_request)
    from .ordinary_foo_reviewer_host_binding import (
        _HISTORICAL_CASES, historical_review_packet_root, read_foo_historical_review_packet,
    )
    require(type(historical) is dict and set(historical) == {
        'native_input', 'control_proof', 'lease', 'request', 'assignment', 'first_guarded_sha256'}
        and all(type(value) is str for value in historical.values()),
        'ordinary_foo_native_historical_bootstrap')
    paths = {key: _path(Path(historical[key]))
             for key in ('native_input', 'control_proof', 'lease', 'request', 'assignment')}
    expected_roots = {case.root for case in _HISTORICAL_CASES}
    packet_root = next((root for root in expected_roots if all(
        paths[key] == root / (filename + '.json')
        for key, filename in (('native_input','native-verified-input'),
                              ('control_proof','control-verified-proof'),
                              ('lease','native-historical-lease'),
                              ('request','reviewer-verified-intent')))), None)
    require(packet_root is not None, 'ordinary_foo_native_historical_packet_path')
    packet, expected_request, _, native = read_foo_historical_review_packet(
        historical['first_guarded_sha256'])
    require(historical_review_packet_root(packet) == packet_root,
            'ordinary_foo_native_historical_packet_path')
    for key, filename in (('native_input','native-verified-input'),
                          ('control_proof','control-verified-proof'),
                          ('lease','native-historical-lease'),
                          ('request','reviewer-verified-intent')):
        require(paths[key] == packet_root / (filename + '.json'),
                'ordinary_foo_native_historical_packet_path')
    require(native.get('authority_installation_sha256') == installation_sha256,
            'ordinary_foo_native_historical_installation')
    bootstrap = read_historical_ordinary_review_bootstrap(
        paths['native_input'], paths['control_proof'])
    custody = read_historical_native_review_custody(bootstrap=bootstrap,
        assignment_path=paths['assignment'], lease_path=paths['lease'])
    request = read_historical_review_request(custody=custody,
        request_path=paths['request'])
    require(callable(pool_prepare) and asdict(request) == expected_request
            and request.original_id == bootstrap.review_original_id == packet['review_original']
            and profile_sha256 == packet['reviewer_profile_sha256'],
            'ordinary_foo_native_historical_bootstrap')

    def result(signal):
        require(signal == request.signal, 'ordinary_foo_native_historical_signal')
        return prepare_historical_native_review_from_disk(custody=custody, request=request).current

    def prepare(value):
        require(value == request, 'ordinary_foo_native_historical_request')
        return pool_prepare(prepare_historical_native_review_from_disk(custody=custody, request=request))

    def page(limit, cursor):
        require(type(limit) is int and 1 <= limit <= 4 and cursor is None,
                'ordinary_foo_native_historical_page')
        result(request.signal)
        return CompletionRecoveryPage((request.signal,), None, 0)

    return dict(signal=request.signal, read_native=page, read_result=result,
        prepare=prepare, profile_sha256=profile_sha256)


def get_inputs(*, assembly, stop, composition=None, observe_delivery_candidate=None,
               observe_retired_terminal=None, observe_publication_completion=None,
               custody_evidence=None, selected_normal_workspace=None):
    """Load only fixed, root-pinned Native host material for this assembly."""
    del stop
    require(composition is not None, 'ordinary_foo_native_site_composition')
    from .ordinary_foo_native_host_binding import (
        _config, load_native_host_binding, normal_workspace_reference,
    )

    config = _config()
    normal_workspace = normal_workspace_reference(config)
    if selected_normal_workspace is not None:
        from ..stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration

        require(type(selected_normal_workspace) is tuple and len(selected_normal_workspace) == 2
                and _path(selected_normal_workspace[0]) and
                pinned_sha(selected_normal_workspace[1])
                and normal_workspace in (None, selected_normal_workspace),
                'ordinary_native_normal_workspace_selected_reference')
        path, pin = selected_normal_workspace
        selected = read_foo_normal_owner_configuration(path, pin)
        require(assembly.role == 'native'
                and (selected.installation_sha256, selected.release_sha256) ==
                    (assembly.installation_sha256, assembly.release_sha256)
                and dict(assembly.endpoints).get('workspace-read') == selected.native_workspace_endpoint,
                'ordinary_native_normal_workspace_selected_scope')
        normal_workspace = selected_normal_workspace
    material, sources = load_native_host_binding(assembly=assembly, config=config)
    inputs = build_native_inputs(material=material, sources=sources, composition=composition)
    if normal_workspace is not None:
        inputs['normal_workspace'] = (*normal_workspace, sources.observe_source)
    if observe_delivery_candidate is not None:
        from ..stokowski_foo_normal_candidate_transport import bind_foo_native_normal_candidate_ingress
        inputs['evidence_ingress'] = bind_foo_native_normal_candidate_ingress(
            native_uid=material.native_uid, control_uid=material.control_uid,
            release_sha256=material.release_binding_sha256, observe=observe_delivery_candidate,
            prior=inputs['evidence_ingress'])
    if observe_retired_terminal is not None:
        from ..stokowski_foo_normal_terminal_transport import bind_foo_native_retired_terminal_ingress
        inputs['evidence_ingress'] = bind_foo_native_retired_terminal_ingress(
            native_uid=material.native_uid, control_uid=material.control_uid,
            release_sha256=material.release_binding_sha256, observe=observe_retired_terminal,
            prior=inputs['evidence_ingress'])
    if observe_publication_completion is not None:
        from ..stokowski_foo_normal_terminal_transport import bind_foo_native_retired_terminal_ingress
        inputs['evidence_ingress'] = bind_foo_native_retired_terminal_ingress(
            native_uid=material.native_uid, control_uid=material.control_uid,
            release_sha256=material.release_binding_sha256, observe=observe_publication_completion,
            prior=inputs['evidence_ingress'], publication_only=True)
    if custody_evidence is not None:
        from ..stokowski_foo_normal_git_custody_evidence import bind_native_custody_evidence
        require(type(custody_evidence) is tuple and len(custody_evidence) == 2
                and all(callable(port) for port in custody_evidence) and normal_workspace is not None,
                'ordinary_foo_native_custody_evidence')
        observe_root, observe_custody = custody_evidence
        # Custody originates at the enrolled root service, not Control. It
        # must traverse the root lane, whose fallback is the bounded source
        # and placement reader, never Control's more privileged evidence API.
        def root_evidence(peer, raw, record, prior):
            return bind_native_custody_evidence(
                native_uid=material.native_uid, release_sha256=material.release_binding_sha256,
                observe_root_process=observe_root, observe=observe_custody, prior=prior)(peer, raw, record)
        inputs['root_publisher_evidence'] = root_evidence
    if assembly.schema in ('uif.ordinary-role-assembly/5',
                           'uif.ordinary-role-assembly/6'):
        from .ordinary_foo_native_pool import bind_foo_native_pool

        inputs['review_pool'] = bind_foo_native_pool(config=config.get('review_pool'),
            composition=composition, projects=material.projects)
        historical = config.get('historical_review_bootstrap')
        if historical is not None:
            profile, _, _ = inputs['review_pool']
            inputs['historical_review'] = bind_foo_historical_review(historical=historical,
                installation_sha256=material.installation_sha256, profile_sha256=profile,
                pool_prepare=getattr(composition, '_ordinary_pool_review_preparer', None))
    else:
        require('review_pool' not in config, 'ordinary_foo_native_site_review_pool')
    return inputs


def bind_stopped_author_owner(*, assembly, material, composition, observe_disposition):
    """Mount the negative-release readback under the selected Native owner.

    The fixed owner supplies the protected disposition reader. No RPC client
    passes a Completion, and this function does not dispatch a successor.
    """
    import os

    from .native_composition import NativeComposition
    from .ordinary_role_assembly import EnrolledAssembly
    from ..stokowski_native_stopped_author_release import bind_native_stopped_author_release

    def verify_owner():
        require(type(assembly) is EnrolledAssembly and type(material) is FooNativeMaterial
                and type(composition) is NativeComposition and assembly.role == 'native'
                and os.getuid() == os.geteuid() == assembly.uid == material.native_uid
                and os.getegid() == assembly.gid
                and (assembly.release_sha256, assembly.installation_sha256) ==
                    (material.release_binding_sha256, material.installation_sha256),
                'foo_stopped_author_native_owner')
        composition.installation()

    verify_owner()
    release = bind_native_stopped_author_release(
        transport=composition.remote.transport, identity=composition.remote.identity,
        journal_root=material.journal_root, installation_sha256=material.installation_sha256,
        observe_disposition=observe_disposition)

    def process():
        verify_owner()
        return release()

    return process
