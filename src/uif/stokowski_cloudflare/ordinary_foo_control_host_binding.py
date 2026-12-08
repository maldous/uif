"""Root-pinned Foo Control host binding, with no credential values or grants."""

from dataclasses import dataclass
import os
from pathlib import Path

from ..effect_authority import AuthorityIdentity, SourcePin, pinned_sha
from ..handoff_store import Hold, digest, require
from .ordinary_control_inputs import ApprovedPolicyHead
from .ordinary_control_inputs import bind_snapshot_policy_reader
from .ordinary_admission_evidence import CurrentOrdinaryIssue
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_foo_control_site import FooControlMaterial, FooControlSources
from .ordinary_native_evidence_transport import (
    ApprovedNativeScope,
    bind_native_control_evidence_client,
    bind_native_raw_candidate_client,
)
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_review_journal import ReviewCustody
from .ordinary_role_assembly import EnrolledAssembly
from .remote_authority import protected_record


_CONFIG = Path('/etc/uif/ordinary-uif1348/control.json')
_PIN_ENV = 'UIF_FOO_CONTROL_CONFIG_SHA256'
_SCHEMA = 'uif.ordinary-foo-control-host/1'
_LOCAL_SCHEMA = 'uif.ordinary-foo-control-local-host/1'


def _path(value):
    require(type(value) is str and Path(value).is_absolute() and value != '/'
            and '..' not in Path(value).parts, 'ordinary_foo_control_host_path')
    return Path(value)


def _identity(value):
    require(type(value) is dict and set(value) == {
        'authority_id', 'deployment_sha256', 'policy_sha256', 'session_id'},
        'ordinary_foo_control_host_identity')
    return AuthorityIdentity(**value)


def _endpoint(value):
    require(type(value) is dict and set(value) == {'path', 'uid'}, 'ordinary_foo_control_host_endpoint')
    return OwnerEndpoint(_path(value['path']), value['uid'])


@dataclass(frozen=True)
class NativeControlBroker:
    """Fixed Native-side authenticated evidence callbacks for Control only.

    The installed Native broker creates this object after pinning its endpoint
    and peer identity.  A config file cannot name a module or inject these
    callbacks, so it cannot substitute a tracker response for live evidence.
    """

    observe_native_scope: object
    observe_authority_issue: object
    observe_source: object

    def __post_init__(self):
        require(all(callable(item) for item in (
            self.observe_native_scope, self.observe_authority_issue, self.observe_source)),
            'ordinary_foo_control_native_broker')


def _config():
    pin = pinned_sha(os.environ.get(_PIN_ENV, ''))
    value = protected_record(_CONFIG)
    require(type(value) is dict and value.get('schema') in (_SCHEMA, _LOCAL_SCHEMA) and digest(value) == pin,
            'ordinary_foo_control_host_pin')
    return value


def _material(value):
    try:
        local = value.get('schema') == _LOCAL_SCHEMA
        common = {
            'schema', 'release_binding_sha256', 'installation_sha256', 'coordinator_epoch',
            'native_uid', 'control_uid', 'identity', 'control_identity', 'workspace_roots',
            'endpoints', 'writer_journal_root', 'decision_root', 'completion_root',
            'standing_policy_snapshot', 'baseline', 'projects', 'custody'}
        fields = ({'local_authority_endpoint', 'local_authority_directory_uid'} if local else
                  {'authority_origin', 'credential_file', 'systemd_credential_unit'})
        require(value.get('schema') in (_SCHEMA, _LOCAL_SCHEMA)
                and set(value) - {'automatic_intake'} == common | fields,
                'ordinary_foo_control_host_shape')
        endpoints = value['endpoints']
        required_endpoints = {
            'native_prepare', 'native_workspace', 'native_completion',
            'reviewer_verdict', 'writer'}
        require(type(endpoints) is dict and set(endpoints) in (
            required_endpoints, required_endpoints | {'native_completion_ready'}),
            'ordinary_foo_control_host_endpoints')
        roots = value['workspace_roots']
        require(type(roots) is dict and all(type(key) is str for key in roots),
                'ordinary_foo_control_host_roots')
        custody = value['custody']
        require(type(custody) is dict and set(custody) == {
            'directory', 'reviewer', 'reviewer_uid', 'native_uid'},
            'ordinary_foo_control_host_custody')
        baseline = value['baseline']
        require(type(baseline) is dict and set(baseline) == {
            'installation_sha256', 'generation', 'policy_sha256'},
            'ordinary_foo_control_host_baseline')
        return FooControlMaterial(
            release_binding_sha256=pinned_sha(value['release_binding_sha256']),
            installation_sha256=pinned_sha(value['installation_sha256']),
            coordinator_epoch=value['coordinator_epoch'], native_uid=value['native_uid'],
            control_uid=value['control_uid'], identity=_identity(value['identity']),
            control_identity=_identity(value['control_identity']),
            authority_origin=None if local else value['authority_origin'],
            credential_file=None if local else _path(value['credential_file']),
            systemd_credential_unit=None if local else value['systemd_credential_unit'],
            local_authority_endpoint=_endpoint(value['local_authority_endpoint']) if local else None,
            local_authority_directory_uid=value['local_authority_directory_uid'] if local else None,
            workspace_roots={key:_path(path) for key, path in roots.items()},
            native_prepare_endpoint=_endpoint(endpoints['native_prepare']),
            native_workspace_endpoint=_endpoint(endpoints['native_workspace']),
            native_completion_endpoint=_endpoint(endpoints['native_completion']),
            native_completion_ready_endpoint=(
                _endpoint(endpoints['native_completion_ready'])
                if 'native_completion_ready' in endpoints else None),
            reviewer_verdict_endpoint=_endpoint(endpoints['reviewer_verdict']),
            writer_endpoint=_endpoint(endpoints['writer']),
            writer_journal_root=_path(value['writer_journal_root']),
            decision_root=_path(value['decision_root']), completion_root=_path(value['completion_root']),
            standing_policy_snapshot=_path(value['standing_policy_snapshot']),
            baseline=ApprovedPolicyHead(**baseline), projects=tuple(value['projects']),
            custody=ReviewCustody(_path(custody['directory']), _identity(custody['reviewer']),
                                  custody['reviewer_uid'], custody['native_uid']))
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_foo_control_host_shape') from None


def load_control_host_binding(*, assembly, broker=None):
    """Return pinned material and only an authenticated Native evidence broker."""
    require(type(assembly) is EnrolledAssembly, 'ordinary_foo_control_native_broker')
    config = _config()
    material = _material(config)
    require(assembly.role == 'control' and assembly.uid == material.control_uid
            and assembly.release_sha256 == material.release_binding_sha256
            and assembly.installation_sha256 == material.installation_sha256,
            'ordinary_foo_control_host_assembly')
    ready = material.native_completion_ready_endpoint
    require((ready is not None) == (assembly.schema in ('uif.ordinary-role-assembly/6', 'uif.ordinary-role-assembly/7',
                                                       'uif.ordinary-role-assembly/8'))
            and (ready is None or ready.path == material.native_completion_endpoint.path.with_name(
                'completion-ready.sock')), 'ordinary_foo_control_host_settlement_wake')
    if broker is None:
        broker = NativeControlBroker(*bind_native_control_evidence_client(
            endpoint=material.native_workspace_endpoint, control_uid=material.control_uid,
            release_sha256=material.release_binding_sha256,
            timeout=25 if 'automatic_intake' in config else 5))
    require(type(broker) is NativeControlBroker, 'ordinary_foo_control_native_broker')
    read_explicit = bind_snapshot_policy_reader(snapshot_path=material.standing_policy_snapshot,
        baseline=material.baseline, projects=material.projects)
    approved = read_explicit
    standing = {}
    candidate_batch = False
    if 'automatic_intake' in config:
        from .ordinary_standing_intake import bind_standing_intake
        from .ordinary_standing_source import SourceAuthority, bind_standing_source_selector
        from .ordinary_standing_withdrawal import parse_standing_withdrawals

        policy = config['automatic_intake']
        require(type(policy) is dict and set(policy) - {'retained_release_sha256', 'candidate_batch', 'withdrawals'}
                    == {'source_root', 'repositories'}
                and type(policy['repositories']) is dict
                and set(policy['repositories']) == set(material.projects),
                'ordinary_foo_control_automatic_intake_policy')
        candidate_batch = policy.get('candidate_batch', False)
        require(type(candidate_batch) is bool, 'ordinary_foo_control_automatic_intake_policy')
        withdrawals = parse_standing_withdrawals(policy.get('withdrawals', []),
            projects=material.projects, installation_sha256=material.installation_sha256)
        select_source = bind_standing_source_selector(source_root=_path(policy['source_root']),
            authorities={name: SourceAuthority(repository) for name, repository in policy['repositories'].items()},
            observe_source=broker.observe_source)
        observe_candidate = bind_native_raw_candidate_client(endpoint=material.native_workspace_endpoint,
            control_uid=material.control_uid, release_sha256=material.release_binding_sha256, timeout=25)
        observe_candidates = None
        if candidate_batch:
            from .ordinary_native_evidence_transport import (
                RawOrdinaryCandidateExpectation, RawOrdinaryCandidateResult,
                bind_native_raw_candidates_client,
            )
            read_raw = bind_native_raw_candidates_client(
                endpoint=material.native_workspace_endpoint, control_uid=material.control_uid,
                release_sha256=material.release_binding_sha256, timeout=25)

            def observe_candidates(items):
                require(type(items) is tuple and 1 <= len(items) <= 16
                        and all(type(hint) is OrdinaryAdmissionCandidate and type(source) is SourcePin
                                for hint, source in items),
                        'ordinary_foo_control_candidate_batch')
                expectations = tuple(RawOrdinaryCandidateExpectation(hint, source, None)
                                     for hint, source in items)
                results = read_raw(expectations)
                require(type(results) is tuple and len(results) == len(expectations)
                        and all(type(result) is RawOrdinaryCandidateResult
                                for result in results),
                        'ordinary_foo_control_candidate_batch')
                accepted = []
                for expected, result in zip(expectations, results):
                    require(result.expectation == expected
                            and ((type(result.current) is CurrentOrdinaryIssue and result.hold is None)
                                 or (result.current is None and type(result.hold) is str and result.hold)),
                            'ordinary_foo_control_candidate_batch')
                    accepted.append(result.current)
                return tuple(accepted)

        lookup, prepare = bind_standing_intake(projects=material.projects,
            workspace_roots=material.workspace_roots, installation_sha256=material.installation_sha256,
            release_sha256=material.release_binding_sha256, coordinator_epoch=material.coordinator_epoch,
            worker_session=material.identity.session_id, observe_candidate=observe_candidate,
            select_source=select_source, journal_root=material.writer_journal_root,
            control_uid=material.control_uid, retained_release_sha256=policy.get('retained_release_sha256'),
            observe_candidates=observe_candidates, withdrawals=withdrawals, decision_root=material.decision_root)

        def approved(hint):
            entry = read_explicit(hint)
            return lookup(hint) if entry is None else entry

        def prepare_candidate(hint):
            if read_explicit(hint) is None:
                prepare(hint)

        def prepare_candidates(hints):
            require(type(hints) is tuple and 1 <= len(hints) <= 16
                    and all(type(hint) is OrdinaryAdmissionCandidate for hint in hints),
                    'ordinary_foo_control_candidate_batch')
            entries = tuple(read_explicit(hint) for hint in hints)
            pending = tuple(hint for hint, entry in zip(hints, entries) if entry is None)
            prepared = iter(prepare.candidates(pending)) if pending else iter(())
            return tuple(entry if entry is not None else next(prepared) for entry in entries)

        standing = {'resolve_approved': approved, 'prepare_candidate': prepare_candidate}
        if candidate_batch:
            standing['prepare_candidates'] = prepare_candidates

    def observe_issue(hint):
        entry = approved(hint)
        require(entry is not None and entry.installation_sha256 == material.installation_sha256,
                'ordinary_foo_control_host_approval_absent')
        attempt = entry.plan.attempt
        expected = ApprovedNativeScope(attempt.scope, attempt.source,
            entry.installation_sha256, attempt.expected_coordinator_epoch, True)
        return broker.observe_authority_issue(hint, expected)

    return material, FooControlSources(
        broker.observe_native_scope, observe_issue, broker.observe_source, **standing)
