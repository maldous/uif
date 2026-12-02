"""Deterministic no-write standing intake for already authenticated Native facts.

This is deliberately not a standing-policy snapshot reader.  An explicit
snapshot entry remains the higher-precedence input at composition time.
"""
from dataclasses import asdict, dataclass
from pathlib import Path
import os
import stat
import time

from ..effect_authority import SourcePin, pinned_sha, wire_seconds
from ..handoff_store import Hold, decode, digest, require, wire
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_evidence import ApprovedOrdinaryAdmission, CurrentOrdinaryIssue, CurrentOrdinarySource
from .ordinary_grant_caller import FirstOrdinaryGrant
from .ordinary_provisioning import OrdinaryPlan
from .ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from .remote_authority import NativeAssignment

_SCHEMA = 'uif.ordinary-standing-admission/1'
_LIMIT = 32 * 1024
_MAX_VALIDITY = 2 * 60 * 60


@dataclass(frozen=True)
class StandingIntakeRule:
    """Root-pinned project rule: investigate only, with no writable paths."""
    project: str
    workspace_root: Path
    installation_sha256: str
    maximum_valid_until: int
    roster_sha256: str

    def __post_init__(self):
        require(type(self.project) is str and self.project
                and isinstance(self.workspace_root, Path) and self.workspace_root.is_absolute()
                and self.workspace_root != Path('/') and '..' not in self.workspace_root.parts,
                'standing_intake_rule')
        pinned_sha(self.installation_sha256)
        pinned_sha(self.roster_sha256)
        wire_seconds(self.maximum_valid_until)


@dataclass(frozen=True)
class StandingAdmissionInputs:
    """Authenticated Native/authority observations, not a human approval entry."""
    issue: CurrentOrdinaryIssue
    source: CurrentOrdinarySource
    assignment: NativeAssignment
    grant: FirstOrdinaryGrant
    reconstruction_evidence_sha256: str
    approved_workspace_sha256: str

    def __post_init__(self):
        require(type(self.issue) is CurrentOrdinaryIssue and type(self.source) is CurrentOrdinarySource
                and type(self.assignment) is NativeAssignment and type(self.grant) is FirstOrdinaryGrant,
                'standing_intake_inputs')
        pinned_sha(self.reconstruction_evidence_sha256); pinned_sha(self.approved_workspace_sha256)


def render_standing_admission(*, hint, rule, inputs):
    """Render one candidate; it has no filesystem, authority, or Linear effect."""
    require(type(hint) is OrdinaryAdmissionCandidate and type(rule) is StandingIntakeRule
            and type(inputs) is StandingAdmissionInputs, 'standing_intake_render')
    issue, source, assignment, grant = inputs.issue, inputs.source, inputs.assignment, inputs.grant
    require((hint.project, hint.issue_id, hint.scope_sha256) ==
            (rule.project, issue.scope.key.issue_id, issue.scope_sha256)
            and issue.eligible is True and issue.claim_disposition == 'claim_absent'
            and issue.installation_sha256 == rule.installation_sha256
            and assignment.scope == issue.scope and assignment.scope_sha256 == issue.scope_sha256
            and assignment.expected_coordinator_epoch == issue.coordinator_epoch
            and assignment.source == source.source and source.current_develop == source.source.base
            and (grant.scope, grant.source, grant.reconstruction_sha256, grant.attempt_id) ==
                (assignment.scope, assignment.source, assignment.reconstruction_sha256, assignment.attempts[0])
            and grant.worker_session and grant.valid_until <= rule.maximum_valid_until
            and grant.reconstruction_sha256 == inputs.reconstruction_evidence_sha256
            and grant.max_response_bytes > 0, 'standing_intake_current_facts')
    plan = OrdinaryPlan(rule.project, issue.issue_identifier, 'investigate', assignment, ())
    return ApprovedOrdinaryAdmission(plan, grant, rule.workspace_root,
                                     inputs.approved_workspace_sha256, rule.installation_sha256)


def standing_record(*, admission, rule):
    """Canonical retained candidate for a separate root owner to publish once."""
    require(type(admission) is ApprovedOrdinaryAdmission and type(rule) is StandingIntakeRule
            and admission.plan.project == rule.project and admission.workspace_root == rule.workspace_root
            and admission.installation_sha256 == rule.installation_sha256, 'standing_intake_record')
    return wire({'schema': _SCHEMA, 'rule_roster_sha256': rule.roster_sha256,
                 'admission': {**asdict(admission), 'workspace_root': str(admission.workspace_root)}})


def lookup_retained_standing_admission(*, record_path, hint, rule):
    """Read only a root-owned immutable owner record; absence is not creation."""
    require(isinstance(record_path, Path) and record_path.is_absolute()
            and type(hint) is OrdinaryAdmissionCandidate and type(rule) is StandingIntakeRule,
            'standing_intake_lookup')
    try:
        fd = os.open(record_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == 0 and before.st_gid == 0
                and before.st_nlink == 1 and stat.S_IMODE(before.st_mode) == 0o444
                and 0 < before.st_size <= _LIMIT, 'standing_intake_record_custody')
        raw = stream.read(_LIMIT + 1)
        require(len(raw) == before.st_size and os.fstat(stream.fileno()) == before, 'standing_intake_record_changed')
    value = decode(raw, limit=_LIMIT)
    require(type(value) is dict and value.keys() == {'schema', 'rule_roster_sha256', 'admission'}
            and value['schema'] == _SCHEMA and value['rule_roster_sha256'] == rule.roster_sha256
            and raw == wire(value), 'standing_intake_record')
    from .ordinary_control_inputs import _plan
    admission = _plan(value['admission'])
    require(admission.plan.project == hint.project and admission.plan.attempt.scope.key.issue_id == hint.issue_id
            and admission.plan.attempt.scope_sha256 == hint.scope_sha256
            and admission.workspace_root == rule.workspace_root
            and admission.installation_sha256 == rule.installation_sha256, 'standing_intake_record_scope')
    return admission


def _key(hint, installation):
    return digest({'project': hint.project, 'issue_id': hint.issue_id,
                   'installation_sha256': pinned_sha(installation)})


def _record_path(root, hint, installation, *, record_key=None):
    key = _key(hint, installation) if record_key is None else record_key
    require(type(key) is str and key, 'standing_intake_record_key')
    return Path(root) / (key + '.standing-admission')


def _read_control_record(path, *, control_uid, hint, rule, coordinator_epoch, worker_session,
                         retained_release_sha256, record_key=None, return_raw=False):
    """Credential-free reader for the Control-owned one-original journal."""
    root = path.parent
    root_info = root.lstat()
    require(stat.S_ISDIR(root_info.st_mode) and root_info.st_uid == control_uid
            and stat.S_IMODE(root_info.st_mode) == 0o700 and root == root.resolve(strict=True),
            'standing_intake_journal_root')
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == control_uid
                and before.st_nlink == 1 and stat.S_IMODE(before.st_mode) == 0o600
                and 0 < before.st_size <= _LIMIT, 'standing_intake_journal_custody')
        raw = stream.read(_LIMIT + 1)
        require(len(raw) == before.st_size and os.fstat(stream.fileno()) == before, 'standing_intake_journal_changed')
    value = decode(raw, limit=_LIMIT)
    key = _key(hint, rule.installation_sha256) if record_key is None else record_key
    require(type(value) is dict and value.keys() == {'schema', 'key', 'record'}
            and value['schema'] == _SCHEMA and value['key'] == key
            and type(value['record']) is dict and raw == wire(value), 'standing_intake_journal')
    from .ordinary_control_inputs import _plan
    record = value['record']
    accepted_releases = {rule.roster_sha256}
    if retained_release_sha256 is not None:
        accepted_releases.add(retained_release_sha256)
    require(record.get('schema') == _SCHEMA and record.get('rule_roster_sha256') in accepted_releases
            and type(record.get('admission')) is dict, 'standing_intake_journal_binding')
    admission = _plan(record['admission'])
    if record_key is not None:
        require((admission.grant.attempt_id, admission.grant.request_id) == (key, 'standing-' + key),
                'standing_intake_withdrawal_successor_binding')
    require(admission.plan.project == hint.project and admission.plan.attempt.scope.key.issue_id == hint.issue_id
            and admission.plan.attempt.scope_sha256 == hint.scope_sha256
            and admission.workspace_root == rule.workspace_root
            and admission.installation_sha256 == rule.installation_sha256
            and admission.plan.attempt.expected_coordinator_epoch == coordinator_epoch
            and admission.grant.worker_session == worker_session and admission.grant.valid_until > 0,
            'standing_intake_journal_scope')
    # Withdrawal lineage binds the canonical standing-admission bytes, not the
    # enclosing Control journal envelope whose private custody is checked here.
    return (admission, wire(record)) if return_raw else admission


def _standing_withdrawal(value):
    if value is None:
        return {}
    from .ordinary_standing_withdrawal import StandingPregrantWithdrawal
    require(type(value) is dict and all(type(key) is tuple and len(key) == 2
            and type(key[0]) is str and type(key[1]) is str
            and type(item) is StandingPregrantWithdrawal
            and (item.project, item.issue_id) == key for key, item in value.items()),
            'standing_intake_withdrawals')
    return dict(value)


def _lookup_standing(*, hint, allowed, roots, installation, release, coordinator_epoch,
                     worker_session, journal_root, control_uid, retained_release_sha256,
                     withdrawals):
    """Read one immutable original or its sealed successor, never both as current."""
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project in allowed, 'standing_intake_hint')
    rule = StandingIntakeRule(hint.project, roots[hint.project], installation, 8_640_000_000_000, release)
    base_key = _key(hint, installation)
    withdrawal = withdrawals.get((hint.project, hint.issue_id))
    if withdrawal is None:
        return (_read_control_record(_record_path(journal_root, hint, installation), control_uid=control_uid,
                hint=hint, rule=rule, coordinator_epoch=coordinator_epoch, worker_session=worker_session,
                retained_release_sha256=retained_release_sha256), None)

    # The old journal is lineage only. Its own historical roster is exact: a
    # current or retained roster must not silently rewrite the old original.
    prior_rule = StandingIntakeRule(hint.project, roots[hint.project], installation,
                                    8_640_000_000_000, withdrawal.standing_release_sha256)
    prior = _read_control_record(_record_path(journal_root, hint, installation), control_uid=control_uid,
        hint=hint, rule=prior_rule, coordinator_epoch=coordinator_epoch, worker_session=worker_session,
        retained_release_sha256=None, return_raw=True)
    require(prior is not None, 'standing_intake_withdrawal_prior_absent')
    admission, raw = prior
    withdrawal.validate_prior(hint=hint, raw=raw, admission=admission)
    successor_key = withdrawal.successor_key(base_key)
    successor = _read_control_record(_record_path(journal_root, hint, installation, record_key=successor_key),
        control_uid=control_uid, hint=hint, rule=rule, coordinator_epoch=coordinator_epoch,
        worker_session=worker_session, retained_release_sha256=retained_release_sha256,
        record_key=successor_key)
    return successor, (withdrawal, admission, successor_key)


def bind_standing_intake_reader(*, projects, workspace_roots, installation_sha256, release_sha256,
                                coordinator_epoch, worker_session, journal_root, control_uid,
                                retained_release_sha256=None, withdrawals=None):
    """Return only retained plans.  This writer-safe port cannot mint originals."""
    allowed, roots = frozenset(projects), {k: Path(v) for k, v in dict(workspace_roots).items()}
    installation, release = pinned_sha(installation_sha256), pinned_sha(release_sha256)
    if retained_release_sha256 is not None:
        retained_release_sha256 = pinned_sha(retained_release_sha256)
    require(allowed == roots.keys() and allowed and type(coordinator_epoch) is int and coordinator_epoch > 0
            and type(worker_session) is str and worker_session and isinstance(journal_root, Path)
            and journal_root.is_absolute() and type(control_uid) is int and control_uid > 0,
            'standing_intake_binding')
    withdrawals = _standing_withdrawal(withdrawals)
    def lookup(hint):
        return _lookup_standing(hint=hint, allowed=allowed, roots=roots, installation=installation,
            release=release, coordinator_epoch=coordinator_epoch, worker_session=worker_session,
            journal_root=journal_root, control_uid=control_uid,
            retained_release_sha256=retained_release_sha256, withdrawals=withdrawals)[0]
    lookup._standing_withdrawal_lookup = lambda hint: _lookup_standing(hint=hint, allowed=allowed,
        roots=roots, installation=installation, release=release, coordinator_epoch=coordinator_epoch,
        worker_session=worker_session, journal_root=journal_root, control_uid=control_uid,
        retained_release_sha256=retained_release_sha256, withdrawals=withdrawals)
    return lookup


def bind_standing_intake(*, projects, workspace_roots, installation_sha256, release_sha256,
                         coordinator_epoch, worker_session, observe_candidate, select_source,
                         journal_root, control_uid, retained_release_sha256=None, clock=time.time,
                         observe_candidates=None, withdrawals=None, decision_root=None):
    """Build one deterministic first-turn candidate and retain it once as Control."""
    lookup = bind_standing_intake_reader(projects=projects, workspace_roots=workspace_roots,
        installation_sha256=installation_sha256, release_sha256=release_sha256,
        coordinator_epoch=coordinator_epoch, worker_session=worker_session,
        journal_root=journal_root, control_uid=control_uid,
        retained_release_sha256=retained_release_sha256, withdrawals=withdrawals)
    require(callable(observe_candidate) and callable(select_source)
            and (observe_candidates is None or callable(observe_candidates)), 'standing_intake_observers')
    require(not withdrawals or (isinstance(decision_root, Path) and decision_root.is_absolute()),
            'standing_intake_withdrawal_decision_root')
    installation, release = pinned_sha(installation_sha256), pinned_sha(release_sha256)
    roots = {k: Path(v) for k, v in dict(workspace_roots).items()}

    def require_unissued(old):
        old_key = digest({'scope': asdict(old.plan.attempt.scope), 'attempt': old.grant.attempt_id})
        # The writer must retain its original locally before attempting any authority send.
        for path in (journal_root / old_key, decision_root / (old_key + '.placement-decision')):
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            raise Hold('standing_intake_withdrawal_writer_effect')

    def retain(hint, selected, issue, now, *, record_key=None):
        require(type(issue) is CurrentOrdinaryIssue, 'standing_intake_issue')
        reconstruction = digest({'release_sha256': release, 'scope_sha256': hint.scope_sha256,
                                 'source': asdict(selected.source), 'epoch': coordinator_epoch,
                                 'worker_session': worker_session})
        attempt = _key(hint, installation) if record_key is None else record_key
        assignment = NativeAssignment(issue.scope, selected.source, reconstruction, hint.scope_sha256,
                                      coordinator_epoch, (attempt,))
        grant = FirstOrdinaryGrant('standing-' + attempt, issue.scope, selected.source, worker_session,
            attempt, reconstruction, int(now) + _MAX_VALIDITY,
            digest({'release_sha256': release, 'project': hint.project, 'issue_id': hint.issue_id}), 256 * 1024)
        rule = StandingIntakeRule(hint.project, roots[hint.project], installation, grant.valid_until, release)
        plan = OrdinaryPlan(hint.project, issue.issue_identifier, 'investigate', assignment, ())
        workspace_pin = digest(ReviewedOrdinaryWorkspace(plan, selected.bundle, selected.bundle_sha256,
                                                         '0' * 64).preimage())
        admission = render_standing_admission(hint=hint, rule=rule, inputs=StandingAdmissionInputs(
            issue, selected, assignment, grant, reconstruction, workspace_pin))
        raw = wire({'schema': _SCHEMA, 'key': attempt,
                    'record': decode(standing_record(admission=admission, rule=rule), limit=_LIMIT)})
        from .native_composition import _retain_handoff_original
        _retain_handoff_original(journal_root, _record_path(journal_root, hint, installation,
                                   record_key=attempt).name, raw, _LIMIT)
        retained = lookup(hint)
        require(retained == admission, 'standing_intake_retained_changed')
        return retained

    def prepare(hint):
        require(os.geteuid() == control_uid and hint.project in roots, 'standing_intake_control_identity')
        prior, lineage = lookup._standing_withdrawal_lookup(hint)
        if prior is not None:
            return prior
        record_key = None
        if lineage is not None:
            withdrawal, old, record_key = lineage
            require_unissued(old)
        selected = select_source(hint.project)
        require(type(selected) is CurrentOrdinarySource, 'standing_intake_source')
        if lineage is not None:
            require(selected.source != old.plan.attempt.source
                    and selected.source.head != withdrawal.source_head,
                    'standing_intake_withdrawal_source_reused')
        issue = observe_candidate(hint, selected.source)
        now = clock(); require(type(now) in (int, float) and now >= 0, 'standing_intake_clock')
        return retain(hint, selected, issue, now, record_key=record_key)

    def prepare_candidates(hints):
        """Retain up to sixteen independently re-observed raw candidates.

        Source selection is local and may be shared only within this one call.
        Every non-retained hint still receives exactly one Native observation;
        there is no batch fallback to the singleton transport.
        """
        require(type(hints) is tuple and 1 <= len(hints) <= 16
                and all(type(hint) is OrdinaryAdmissionCandidate and hint.project in roots for hint in hints)
                and len({(hint.project, hint.issue_id, hint.scope_sha256) for hint in hints}) == len(hints),
                'standing_intake_candidate_batch')
        if len(hints) == 1 and observe_candidates is None:
            return (prepare(hints[0]),)
        require(os.geteuid() == control_uid and callable(observe_candidates),
                'standing_intake_candidate_batch')
        selected_records = [lookup._standing_withdrawal_lookup(hint) for hint in hints]
        retained = [admission for admission, _ in selected_records]
        pending = []
        for index, (hint, (admission, lineage)) in enumerate(zip(hints, selected_records)):
            if admission is None:
                pending.append((index, hint, lineage))
        if not pending:
            return tuple(retained)
        selected_by_project = {}
        selected = []
        for index, hint, lineage in pending:
            source = selected_by_project.get(hint.project)
            if source is None:
                source = select_source(hint.project)
                require(type(source) is CurrentOrdinarySource, 'standing_intake_source')
                selected_by_project[hint.project] = source
            if lineage is not None:
                withdrawal, old, _ = lineage
                require_unissued(old)
                require(source.source != old.plan.attempt.source and source.source.head != withdrawal.source_head,
                        'standing_intake_withdrawal_source_reused')
            selected.append((index, hint, source, lineage))
        issues = observe_candidates(tuple((hint, source.source) for _, hint, source, _ in selected))
        require(type(issues) is tuple and len(issues) == len(selected)
                and all(issue is None or type(issue) is CurrentOrdinaryIssue for issue in issues),
                'standing_intake_candidate_batch')
        # Validate every accepted response before any local record is retained.
        for (index, hint, source, _), issue in zip(selected, issues):
            if issue is None:
                continue
            require((issue.project, issue.scope.key.issue_id, issue.scope_sha256)
                    == (hint.project, hint.issue_id, hint.scope_sha256),
                    'standing_intake_candidate_batch')
        now = clock(); require(type(now) in (int, float) and now >= 0, 'standing_intake_clock')
        for (index, hint, source, lineage), issue in zip(selected, issues):
            if issue is None:
                continue
            retained[index] = retain(hint, source, issue, now,
                                     record_key=None if lineage is None else lineage[2])
        return tuple(retained)
    # Keep the long-standing two-value factory contract.  The optional batch
    # entry point hangs off the existing Control-only callable so legacy
    # singleton installations keep their exact construction path.
    prepare.candidates = prepare_candidates
    return lookup, prepare
