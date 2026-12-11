"""Production composition for the enrolled standing Control role.

The role reads an atomic, root-published approval snapshot and connects it to
the already authenticated native workspace observer and file-only assignment
writer.  It deliberately contains no approval publisher, credential loader,
or grant invocation.  A zero-entry snapshot is therefore a useful authenticated
commissioning state without authorising any issue.
"""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
import os
from pathlib import Path
from threading import Event, Lock

from ..effect_authority import AuthorityIdentity, ClaimFence, pinned_sha
from ..handoff_store import Hold, require
from .ordinary_control_inputs import ApprovedPolicyHead, bind_snapshot_policy_reader
from .ordinary_completion_reconcile import CompletionReconcileOutcome
from .ordinary_completion_recovery import CompletionRecoveryPage
from .ordinary_owner_transport import AssessAdmissionHint, OwnerEndpoint
from .ordinary_owner_runtime import bind_split_control_admission
from .native_composition import OrdinaryCompletionSignal
from .remote_authority import AccessTransport, UnixAuthorityTransport, is_authority_transport
from .standing_policy_store import bind_standing_policy_snapshot


def _protected_directory(path):
    require(isinstance(path, Path) and path.is_absolute() and path != Path('/')
            and '..' not in path.parts, 'ordinary_control_launch_path')
    return path


class BoundedControlWakeInbox:
    """Deduplicate advisory reviewer wakes for the existing Control tick."""

    def __init__(self, *, projects, limit=16):
        enabled = frozenset(projects)
        require(bool(enabled) and type(limit) is int and 1 <= limit <= 64,
                'ordinary_control_wake_inbox_binding')
        self._projects = enabled
        self._limit = limit
        self._lock = Lock()
        self._pending = OrderedDict()
        self.wake_event = Event()

    def enqueue(self, signal):
        """Retain one exact wake and return before any Control reconciliation."""
        require(type(signal) is OrdinaryCompletionSignal and type(signal.fence) is ClaimFence
                and signal.project in self._projects,
                'ordinary_control_wake_inbox_signal')
        key = (signal.fence.scope.key, signal.claim_request_id, signal.attempt_id)
        with self._lock:
            previous = self._pending.get(key)
            if previous is None:
                require(len(self._pending) < self._limit,
                        'ordinary_control_wake_inbox_full')
                self._pending[key] = signal
            else:
                require(previous == signal, 'ordinary_control_wake_inbox_changed')
            # The incoming listener ACKs only after this event is set.  The
            # existing Control owner thread performs the actual verdict read.
            self.wake_event.set()

    def take(self, limit):
        require(type(limit) is int and 0 <= limit <= self._limit,
                'ordinary_control_wake_inbox_limit')
        with self._lock:
            keys = tuple(self._pending)[:limit]
            values = tuple(self._pending.pop(key) for key in keys)
            if not self._pending:
                self.wake_event.clear()
            return values


def bind_control_settlement_recovery(*, recovery, reconcile, inbox):
    """Drain wakes on the existing owner thread without replacing recovery.

    ``wake_only`` is called by the role driver's event wait.  It never starts a
    full native scan: it drains only already authenticated, bounded wake hints.
    Regular ticks reserve a page slot for native discovery, so busy wake traffic
    cannot starve normal missed-event recovery.
    """
    require(callable(recovery) and callable(reconcile)
            and type(inbox) is BoundedControlWakeInbox,
            'ordinary_control_wake_recovery_binding')

    def drain(signals):
        outcomes = []
        for signal in signals:
            try:
                returned = reconcile((signal,))
                require(type(returned) is tuple and len(returned) == 1
                        and type(returned[0]) is CompletionReconcileOutcome
                        and returned[0].signal == signal
                        and returned[0].status in ('accepted', 'awaiting-review', 'held'),
                        'ordinary_control_wake_recovery_outcome')
                outcomes.append(returned[0])
            except (Hold, OSError):
                outcomes.append(CompletionReconcileOutcome(signal, 'held'))
        return tuple(outcomes)

    def tick(*, limit=16, cursor=None, wake_only=False):
        require(type(limit) is int and 1 <= limit <= 64 and type(wake_only) is bool,
                'ordinary_control_wake_recovery_limit')
        if wake_only:
            return CompletionRecoveryPage(drain(inbox.take(min(limit, inbox._limit))), cursor, 0)
        signals = inbox.take(min(inbox._limit, max(0, limit - 1)))
        page = recovery(limit=limit-len(signals), cursor=cursor)
        require(type(page) is CompletionRecoveryPage,
                'ordinary_control_wake_recovery_page')
        return CompletionRecoveryPage(drain(signals) + page.items,
                                      page.next_cursor, page.held)

    tick.wake_event = inbox.wake_event
    return tick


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
    transport: AccessTransport | UnixAuthorityTransport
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
    reviewer_uid: int | None = None
    review_ready_ingress: object = None
    resolve_approved: object = None
    prepare_candidate: object = None
    prepare_candidates: object = None
    assess_wake_ingress: object = None
    author_settlement_ingress: object = None
    normal_admission_mount: object = None

    def __post_init__(self):
        release = pinned_sha(self.release_binding_sha256)
        installation = pinned_sha(self.installation_sha256)
        require(release == self.release_binding_sha256 and installation == self.installation_sha256
                and type(self.native_uid) is int and type(self.control_uid) is int
                and 0 < self.native_uid < 2**32 - 1 and 0 < self.control_uid < 2**32 - 1
                and (self.reviewer_uid is None or (
                    type(self.reviewer_uid) is int and 0 < self.reviewer_uid < 2**32 - 1
                    and len({self.native_uid, self.control_uid, self.reviewer_uid}) == 3))
                and type(self.expected_coordinator_epoch) is int
                and self.expected_coordinator_epoch > 0
                and self.native_uid != self.control_uid
                and type(self.identity) is AuthorityIdentity
                and type(self.control_identity) is AuthorityIdentity
                and is_authority_transport(self.transport)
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
        require((self.review_ready_ingress is None and self.reviewer_uid is None)
                or (callable(self.review_ready_ingress) and self.reviewer_uid is not None),
                'ordinary_control_launch_review_ready_binding')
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


def bind_explicit_assess_admission(*, read_explicit, ordinary_resolver):
    """Scope approved-plan reads to the exact admin original, with no standing fallback."""
    from .launcher import OrdinaryAdmissionCandidate
    from .ordinary_admission_evidence import ApprovedOrdinaryAdmission

    marker = ContextVar('ordinary_explicit_admin_assess', default=None)

    def resolve(candidate):
        current = marker.get()
        if current is None:
            return ordinary_resolver(candidate)
        hint, expected, first = current
        require(candidate == expected, 'ordinary_admin_assess_scope_changed')
        approved = read_explicit(candidate)
        require(type(approved) is ApprovedOrdinaryAdmission
                and approved.plan.project == 'UIF' and approved.plan.stage == 'assess'
                and approved.plan.read_paths == ()
                and approved.plan.attempt.attempts == (hint.attempt_id,)
                and approved.grant.attempt_id == hint.attempt_id
                and (first is None or approved == first),
                'ordinary_admin_assess_approval_absent_or_changed')
        return approved

    @contextmanager
    def assess_scope(hint):
        require(type(hint) is AssessAdmissionHint and marker.get() is None,
                'ordinary_admin_assess_scope')
        selected = OrdinaryAdmissionCandidate('UIF', hint.issue_id, hint.scope_sha256)
        saved = marker.set((hint, selected, None))
        try:
            first = resolve(selected)  # Reject before custody or grant actions.
            pinned = marker.set((hint, selected, first))
            try:
                yield selected
            finally:
                marker.reset(pinned)
        finally:
            marker.reset(saved)

    return resolve, assess_scope


def build_control_admission(binding, *, mount_assess_admin=False):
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
    require(type(mount_assess_admin) is bool, 'ordinary_admin_assess_scope')
    standing = {} if binding.resolve_approved is None else {
        'resolve_approved': binding.resolve_approved, 'prepare_candidate': binding.prepare_candidate}
    if binding.prepare_candidates is not None:
        standing['prepare_candidates'] = binding.prepare_candidates
    if mount_assess_admin and 'UIF' in binding.projects:
        explicit = bind_snapshot_policy_reader(snapshot_path=binding.standing_policy_snapshot,
            baseline=binding.baseline, projects=binding.projects)
        resolve, scope = bind_explicit_assess_admission(
            read_explicit=explicit, ordinary_resolver=binding.resolve_approved or explicit)
        standing['resolve_approved'] = resolve
        standing['assess_scope'] = scope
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
    """Return Control's served interfaces and bounded recovery tick.

    Completion and recovery are already independently bound by their existing
    custodian.  This composition keeps their input authority explicit and does
    not merge them with admission or use a synthetic replacement callback.
    """
    from .ordinary_role_assembly import AUTHOR_SETTLEMENT_SCHEMA, EnrolledAssembly

    require(type(assembly) is EnrolledAssembly and assembly.role == 'control'
            and assembly.uid == binding.control_uid
            and assembly.release_sha256 == binding.release_binding_sha256
            and assembly.installation_sha256 == binding.installation_sha256,
            'ordinary_control_launch_assembly')
    peers = dict(assembly.peer_uids)
    old = {'admission': binding.native_uid, 'completion': binding.native_uid}
    author_settlement = assembly.schema == AUTHOR_SETTLEMENT_SCHEMA
    assess_wake = author_settlement or assembly.schema == 'uif.ordinary-role-assembly/7'
    review_ready = assess_wake or assembly.schema == 'uif.ordinary-role-assembly/6'
    if review_ready:
        expected = {**old, 'review-ready': binding.reviewer_uid}
        if assess_wake:
            require(callable(binding.assess_wake_ingress), 'assess_wake_control_binding')
            expected['assess-wake'] = binding.native_uid
        if author_settlement:
            from .author_terminal_lifecycle import CONTROL_AUTHOR_SETTLEMENT
            require(dict(assembly.endpoints).get('author-settlement') ==
                    OwnerEndpoint(CONTROL_AUTHOR_SETTLEMENT, binding.control_uid)
                    and callable(binding.author_settlement_ingress), 'author_settlement_control_binding')
            expected['author-settlement'] = binding.native_uid
        require(peers == expected
                and callable(binding.review_ready_ingress),
                'ordinary_control_launch_review_ready_assembly')
    else:
        # A current site can prepare the dormant optional inlet while an old
        # protected assembly still exposes only its historical two ports.
        # Do not make that non-served callable a new startup requirement.
        require(peers == old, 'ordinary_control_launch_assembly')
    admission = build_control_admission(binding, mount_assess_admin=assess_wake)
    if binding.normal_admission_mount is not None:
        require(callable(binding.normal_admission_mount), 'ordinary_control_normal_admission_mount')
        admission = binding.normal_admission_mount(admission)
        require(callable(admission), 'ordinary_control_normal_admission_ingress')
    ports = {'admission': admission, 'completion': binding.completion_ingress}
    if review_ready:
        ports['review-ready'] = binding.review_ready_ingress
    if assess_wake:
        ports['assess-wake'] = binding.assess_wake_ingress
    if author_settlement:
        ports['author-settlement'] = binding.author_settlement_ingress
    return ports, binding.recovery_tick
