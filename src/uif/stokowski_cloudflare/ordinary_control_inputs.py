"""Protected approved-plan provider for the existing installed Control runtime."""
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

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
        return _read_policy(protected_record(path), hint, pin, installation)

    return read


def _read_policy(envelope, hint, pin, installation, projects=None):
    require(type(hint) is OrdinaryAdmissionCandidate, 'ordinary_policy_hint')
    scope_sha256 = pinned_sha(hint.scope_sha256)
    require(type(envelope) is dict and envelope.keys() == {'schema', 'installation_sha256', 'entries'}
            and envelope['schema'] == _SCHEMA and envelope['installation_sha256'] == installation
            and type(envelope['entries']) is list and digest(envelope) == pin,
            'ordinary_policy_envelope_changed')
    scoped = {}
    for raw in envelope['entries']:
        entry = _plan(raw)
        key = (entry.plan.project, entry.plan.attempt.scope.key.issue_id)
        require(key not in scoped and entry.installation_sha256 == installation
                and (projects is None or entry.plan.project in projects),
                'ordinary_policy_scope_conflict')
        scoped[key] = entry
    entry = scoped.get((hint.project, hint.issue_id))
    if entry is not None:
        require(entry.plan.attempt.scope_sha256 == scope_sha256, 'ordinary_policy_scope_changed')
    return entry


@dataclass(frozen=True)
class ApprovedPolicyHead:
    """Exact current revision from a separately authenticated approval owner."""
    installation_sha256: str
    generation: int
    policy_sha256: str

    def __post_init__(self):
        pinned_sha(self.installation_sha256)
        pinned_sha(self.policy_sha256)
        require(type(self.generation) is int and 0 < self.generation <= (1 << 53) - 1,
                'ordinary_policy_generation')


def bind_refreshing_policy_reader(*, policy_path, baseline, projects, observe_approved_head):
    """Read refreshed immutable approvals; never generate them or fall back.

    The installed resolver must freshly read the rollback-protected current
    head from the authenticated approval owner's original store, not derive it
    from the envelope or a cached request. The pinned baseline is the restart
    floor; in-process monotonicity alone does not protect same-installation
    restart against an older but above-floor head from a replaying source.
    """
    require(isinstance(policy_path, Path) and type(baseline) is ApprovedPolicyHead
            and callable(observe_approved_head) and not isinstance(projects, str),
            'ordinary_policy_refresh_binding')
    path = _absolute(str(policy_path))
    allowed = frozenset(projects)
    require(bool(allowed) and all(type(p) is str and bool(p) for p in allowed),
            'ordinary_policy_refresh_binding')
    latest = baseline
    lock = Lock()

    def read(hint):
        nonlocal latest
        require(type(hint) is OrdinaryAdmissionCandidate, 'ordinary_policy_hint')
        if hint.project not in allowed:
            return None
        with lock:
            head = observe_approved_head()
            require(type(head) is ApprovedPolicyHead
                    and head.installation_sha256 == baseline.installation_sha256
                    and (head.generation > latest.generation or head == latest),
                    'ordinary_policy_head_unverified')
            # A valid newer authority head prevents falling back even if its
            # corresponding protected envelope has not become available yet.
            latest = head
            entry = _read_policy(protected_record(path), hint, head.policy_sha256,
                                 head.installation_sha256, allowed)
            require(observe_approved_head() == head, 'ordinary_policy_head_changed')
            return entry

    return read


def bind_snapshot_policy_reader(*, snapshot_path, baseline, projects):
    """Consume atomic head/envelope from the enrolled owner publisher."""
    from .standing_policy_store import bind_standing_policy_snapshot

    require(type(baseline) is ApprovedPolicyHead and not isinstance(projects, str),
            'ordinary_policy_refresh_binding')
    allowed = frozenset(projects)
    snapshot = bind_standing_policy_snapshot(snapshot_path=snapshot_path,
        installation_sha256=baseline.installation_sha256, projects=allowed)
    latest = baseline
    lock = Lock()

    def read(hint):
        nonlocal latest
        require(type(hint) is OrdinaryAdmissionCandidate, 'ordinary_policy_hint')
        if hint.project not in allowed:
            return None
        with lock:
            head, envelope = snapshot()
            require(head.generation > latest.generation or head == latest,
                    'ordinary_policy_head_unverified')
            latest = head
            result = _read_policy(envelope, hint, head.policy_sha256,
                                  head.installation_sha256, allowed)
            require(snapshot()[0] == head, 'ordinary_policy_head_changed')
            return result

    return read


def bind_snapshot_control_inputs(*, snapshot_path, baseline, projects, observe_native,
                                 observe_native_scope, observe_authority_issue, observe_source,
                                 resolve_approved=None, coalesce_native_scope=False):
    authorization = resolve_approved
    if authorization is None:
        authorization = bind_snapshot_policy_reader(snapshot_path=snapshot_path,
                                                    baseline=baseline, projects=projects)
    require(callable(authorization), 'ordinary_control_authorization_reader')
    return _bind_from_authorization(authorization, observe_native, observe_native_scope,
                                    observe_authority_issue, observe_source,
                                    coalesce_native_scope=coalesce_native_scope)


def bind_control_inputs(*, policy_path, policy_sha256, installation_sha256, observe_native,
                        observe_native_scope, observe_authority_issue, observe_source,
                        coalesce_native_scope=False):
    """Use the pre-pinned plan and installed mutually authenticated native port.

    Returns the existing admission evidence and Control observation callback.
    observe_native must authenticate the installed native socket peer; this
    adapter validates its semantics, not the transport's credentials or ACLs.
    """
    authorization = bind_approved_policy_reader(policy_path=policy_path, policy_sha256=policy_sha256,
                                               installation_sha256=installation_sha256)
    return _bind_from_authorization(authorization, observe_native, observe_native_scope,
                                    observe_authority_issue, observe_source,
                                    coalesce_native_scope=coalesce_native_scope)


def bind_refreshing_control_inputs(*, policy_path, baseline, projects, observe_approved_head,
                                   observe_native, observe_native_scope, observe_authority_issue,
                                   observe_source, coalesce_native_scope=False):
    """Construct the same Control input ports using the authenticated policy head."""
    authorization = bind_refreshing_policy_reader(policy_path=policy_path, baseline=baseline,
        projects=projects, observe_approved_head=observe_approved_head)
    return _bind_from_authorization(authorization, observe_native, observe_native_scope,
                                    observe_authority_issue, observe_source,
                                    coalesce_native_scope=coalesce_native_scope)


def _bind_from_authorization(authorization, observe_native, observe_native_scope, observe_authority_issue,
                             observe_source, *, coalesce_native_scope=False):
    require(callable(observe_native) and type(coalesce_native_scope) is bool,
            'ordinary_control_native_observer')
    # Workspace evidence enters via the separately bound, two-argument observer.
    evidence = OrdinaryAdmissionEvidence.from_owner_observations(authorization=authorization,
        observe_native_scope=observe_native_scope, observe_authority_issue=observe_authority_issue,
        observe_source=observe_source, observe_workspace=lambda _: None,
        coalesce_native_scope=coalesce_native_scope)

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
