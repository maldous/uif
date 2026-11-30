"""Protected approved-plan provider for the existing installed Control runtime."""
from dataclasses import asdict
from pathlib import Path

from ..effect_authority import Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, digest, require, wire
from ..quota_handoff import LinearKey
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_evidence import ApprovedOrdinaryAdmission, OrdinaryAdmissionEvidence
from .ordinary_admission_reconcile import WorkspaceAbsent
from .ordinary_grant_caller import FirstOrdinaryGrant
from .ordinary_provisioning import OrdinaryPlan
from .ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from .remote_authority import NativeAssignment, protected_record

_SCHEMA = 'uif.ordinary-approved-plans/1'


def _absolute(raw):
    require(type(raw) is str, 'ordinary_policy_path')
    path = Path(raw)
    require(path.is_absolute() and path != Path('/') and '..' not in path.parts and str(path) == raw,
            'ordinary_policy_path')
    return path


def _scope(raw):
    return Scope(repository_id=raw['repository_id'], key=LinearKey(**raw['key']))


def _plan(raw):
    try:
        plan = dict(raw['plan'])
        attempt = dict(plan['attempt'])
        attempt.update(scope=_scope(attempt['scope']), source=SourcePin(**attempt['source']),
                       attempts=tuple(attempt['attempts']))
        plan.update(attempt=NativeAssignment(**attempt), read_paths=tuple(plan['read_paths']))
        grant = dict(raw['grant'])
        grant.update(scope=_scope(grant['scope']), source=SourcePin(**grant['source']))
        entry = ApprovedOrdinaryAdmission(OrdinaryPlan(**plan), FirstOrdinaryGrant(**grant),
            _absolute(raw['workspace_root']), pinned_sha(raw['approved_workspace_sha256']),
            pinned_sha(raw['installation_sha256']))
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_policy_entry') from None
    plan, grant = entry.plan, entry.grant
    require(wire({**asdict(entry), 'workspace_root': str(entry.workspace_root)}) == wire(raw)
            and (grant.scope, grant.source, grant.reconstruction_sha256, grant.attempt_id)
            == (plan.attempt.scope, plan.attempt.source, plan.attempt.reconstruction_sha256,
                plan.attempt.attempts[0]), 'ordinary_policy_entry_changed')
    return entry


def bind_approved_policy_reader(*, policy_path, policy_sha256, installation_sha256):
    """Install one independently approved immutable plan envelope, not a grant."""
    require(isinstance(policy_path, Path), 'ordinary_policy_path')
    path = _absolute(str(policy_path))
    pin, installation = pinned_sha(policy_sha256), pinned_sha(installation_sha256)

    def read(hint):
        require(type(hint) is OrdinaryAdmissionCandidate, 'ordinary_policy_hint')
        scope_sha256 = pinned_sha(hint.scope_sha256)
        envelope = protected_record(path)
        require(type(envelope) is dict and envelope.keys() == {'schema', 'installation_sha256', 'entries'}
                and envelope['schema'] == _SCHEMA and envelope['installation_sha256'] == installation
                and type(envelope['entries']) is list and digest(envelope) == pin,
                'ordinary_policy_envelope_changed')
        scoped = {}
        for raw in envelope['entries']:
            entry = _plan(raw)
            key = (entry.plan.project, entry.plan.attempt.scope.key.issue_id)
            require(key not in scoped and entry.installation_sha256 == installation,
                    'ordinary_policy_scope_conflict')
            scoped[key] = entry
        entry = scoped.get((hint.project, hint.issue_id))
        if entry is not None:
            require(entry.plan.attempt.scope_sha256 == scope_sha256, 'ordinary_policy_scope_changed')
        return entry

    return read


def bind_control_inputs(*, policy_path, policy_sha256, installation_sha256, observe_native,
                        observe_native_scope, observe_authority_issue, observe_source):
    """Use the pre-pinned plan and installed mutually authenticated native port.

    Returns the existing admission evidence and Control observation callback.
    observe_native must authenticate the installed native socket peer; this
    adapter validates its semantics, not the transport's credentials or ACLs.
    """
    require(callable(observe_native), 'ordinary_control_native_observer')
    authorization = bind_approved_policy_reader(policy_path=policy_path, policy_sha256=policy_sha256,
                                               installation_sha256=installation_sha256)
    # Workspace evidence enters via the separately bound, two-argument observer.
    evidence = OrdinaryAdmissionEvidence.from_owner_observations(authorization=authorization,
        observe_native_scope=observe_native_scope, observe_authority_issue=observe_authority_issue,
        observe_source=observe_source, observe_workspace=lambda _: None)

    def observe(hint, reviewed):
        require(type(hint) is OrdinaryAdmissionCandidate and type(reviewed) is ReviewedOrdinaryWorkspace
                and (reviewed.plan.project, reviewed.plan.attempt.scope.key.issue_id,
                     reviewed.plan.attempt.scope_sha256) == (hint.project, hint.issue_id, hint.scope_sha256)
                and digest(reviewed.preimage()) == reviewed.approved_workspace_sha256,
                'ordinary_control_native_scope')
        observed = observe_native(hint, reviewed)
        if type(observed) is WorkspaceAbsent:
            require(observed == WorkspaceAbsent(hint, reviewed.approved_workspace_sha256),
                    'ordinary_control_native_absence')
        else:
            require(observed is None or (type(observed) is dict
                    and observed.keys() == {'workspace', 'workspace_receipt_sha256'}
                    and type(observed['workspace']) is dict
                    and digest(observed['workspace']) == pinned_sha(observed['workspace_receipt_sha256'])),
                    'ordinary_control_native_receipt')
        return observed

    return evidence, observe
