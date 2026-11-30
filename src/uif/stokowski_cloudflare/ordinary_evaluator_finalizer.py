"""One durable guarded no-write run assignment and exact terminal decision."""

from dataclasses import asdict, dataclass
import os
from pathlib import Path

from ..effect_authority import AuthorityIdentity, ClaimFence, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from ..shared_issue_coordinator import _fence
from .native_composition import (
    OrdinaryCompletionSignal, _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .ordinary_evaluator_receipts import (
    GuardedEvaluatorReservation, publish_guarded_evaluator_terminal,
)
from .ordinary_review_worker import ReviewEvaluationReceipt, ReviewEvaluationRequest

_RUN_SCHEMA = 'uif.ordinary-guarded-run/1'
_TERMINAL_SCHEMA = 'uif.ordinary-guarded-run-decision/1'
_LIMIT = 16_384


@dataclass(frozen=True)
class GuardedNoWriteLaunch:
    """Receipt projection from the enrolled guard's approved launch selection."""

    request: ReviewEvaluationRequest
    launch_sha256: str
    lease_id: str
    role_policy_sha256: str

    def __post_init__(self):
        require(type(self.request) is ReviewEvaluationRequest,
                'ordinary_evaluator_finalizer_request')
        pinned_sha(self.launch_sha256)
        pinned_sha(self.role_policy_sha256)
        token(self.lease_id)

    @property
    def run_id(self):
        # Stable and release-specific: a new lease or launch is not another
        # allowed attempt for this original.
        return digest({'schema': _RUN_SCHEMA, **asdict(self)})


@dataclass(frozen=True)
class GuardedNoWriteExit:
    """Exact readback from the enrolled guard and trusted role broker."""

    launch_sha256: str
    lease_id: str
    role_policy_sha256: str
    mode: str
    state: str
    child_tree_gone: bool
    turn_completed: bool
    evaluator_session: str
    terminal_sha256: str
    outputs_sha256: str
    no_write_scope_verified: bool


@dataclass(frozen=True)
class GuardedNoWriteDecision:
    """Authenticated evaluator decision, never a parsed runner ACK or exit code."""

    request: ReviewEvaluationRequest
    run_id: str
    terminal_sha256: str
    outputs_sha256: str
    decision_sha256: str
    reviewer: AuthorityIdentity
    evaluator_session: str
    accepted: bool


def bind_guarded_no_write_finalizer(*, directory, evaluator_uid, native_uid, reviewer,
                                   profile_sha256, resolve_launch, observe_exit, observe_decision):
    """Owner runtime API: reserve before launch, resolve and finalize readback.

    Resolver ports are installed by the enrolled guard. `resolve_launch`
    observes the protected launch and policy selected for a request;
    `observe_exit` authenticates the exact role broker terminal, cleanup, and
    independently checked zero-write scope; `observe_decision` authenticates
    the evaluator's authoritative no-write decision for that same run. None
    reads eligibility, approval, status, or verdict from a caller packet.
    Mount the finalizer only in the existing evaluator custody. The evaluator
    can hand the returned exact receipt to the existing enrolled publisher.
    """
    profile = pinned_sha(profile_sha256)
    require(isinstance(directory, Path) and directory.is_absolute() and directory != Path('/')
            and '..' not in directory.parts and type(evaluator_uid) is int
            and type(native_uid) is int and 0 < evaluator_uid < 2**32 - 1
            and 0 <= native_uid < 2**32 - 1 and native_uid != evaluator_uid
            and type(reviewer) is AuthorityIdentity
            and all(callable(port) for port in (resolve_launch, observe_exit, observe_decision)),
            'ordinary_evaluator_finalizer_binding')

    def in_role():
        require(os.getuid() == os.geteuid() == evaluator_uid,
                'ordinary_evaluator_finalizer_role')

    def checked_launch(request):
        in_role()
        require(type(request) is ReviewEvaluationRequest and request.reviewer == reviewer
                and type(request.signal) is OrdinaryCompletionSignal
                and request.evaluator_profile_sha256 == profile,
                'ordinary_evaluator_finalizer_request')
        fence = request.signal.fence
        require(type(fence) is ClaimFence and (reviewer.authority_id, reviewer.deployment_sha256, reviewer.policy_sha256) ==
                (fence.authority_id, fence.deployment_sha256, fence.policy_sha256)
                and reviewer.session_id != fence.owner_session
                and request.original_id == digest({'schema': 'uif.ordinary-review-run/1',
                                                    'signal': asdict(request.signal)}),
                'ordinary_evaluator_finalizer_request')
        pinned_sha(request.evidence_sha256)
        launch = resolve_launch(request)
        require(type(launch) is GuardedNoWriteLaunch and launch.request == request,
                'ordinary_evaluator_finalizer_launch')
        return launch

    def run_bytes(launch):
        return wire({'schema': _RUN_SCHEMA, 'run_id': launch.run_id, 'launch': asdict(launch)})

    def reserve(request):
        """Returns the bound run plus whether this caller may start it once."""
        launch = checked_launch(request)
        with _handoff_directory(directory) as fd:
            created = persist(fd, request.original_id + '.guarded-run', run_bytes(launch))
        return GuardedEvaluatorReservation(request, launch.run_id), created

    def persist(fd, name, raw):
        require(0 < len(raw) <= _LIMIT, 'ordinary_evaluator_finalizer_record_size')
        try:
            _publish_private_original(fd, name, raw, prefix='.guarded-no-write-')
            created = True
        except FileExistsError:
            created = False
        require(_retained_handoff_bytes(fd, name, _LIMIT) == raw,
                'ordinary_evaluator_finalizer_record_changed')
        os.fsync(fd)
        return created

    def read_member(name):
        with _handoff_directory(directory) as fd:
            try:
                return _retained_handoff_bytes(fd, name, _LIMIT)
            except FileNotFoundError:
                return None

    def reserved(request):
        launch = checked_launch(request)
        raw = read_member(request.original_id + '.guarded-run')
        require(raw is None or raw == run_bytes(launch),
                'ordinary_evaluator_finalizer_reservation_changed')
        return None if raw is None else launch

    def resolve_reserved(original_id):
        """Read-only callback inside the evaluator UID's existing custody.

        The reviewer may call it directly if both are the same enrolled UID
        distinct from Native and Control. Distinct UIDs need the installed
        authenticated exact-original read bridge, not shared write access.
        """
        in_role()
        original_id = pinned_sha(original_id)
        raw = read_member(original_id + '.guarded-run')
        if raw is None:
            return None
        try:
            record = decode(raw, limit=_LIMIT)
            fields = record['launch']['request']
            signal = fields['signal']
            request = ReviewEvaluationRequest(**{
                **fields, 'reviewer': AuthorityIdentity(**fields['reviewer']),
                'signal': OrdinaryCompletionSignal(**{**signal, 'fence': _fence(signal['fence'])}),
            })
        except (TypeError, KeyError, ValueError):
            require(False, 'ordinary_evaluator_finalizer_reservation_changed')
        launch = checked_launch(request)
        require(request.original_id == original_id and raw == run_bytes(launch),
                'ordinary_evaluator_finalizer_reservation_changed')
        return GuardedEvaluatorReservation(request, launch.run_id)

    def finalize(request):
        """Join terminal guard and authenticated decision; never launches a run."""
        launch = reserved(request)
        if launch is None:
            return None
        leaf = request.original_id + '.guarded-decision'
        old = read_member(leaf)
        if old is not None:
            record = decode(old, limit=_LIMIT)
            require(type(record) is dict and record.keys() == {
                'schema', 'run_id', 'terminal_sha256', 'outputs_sha256', 'decision_sha256',
                'evaluator_session', 'accepted',
            } and record['schema'] == _TERMINAL_SCHEMA and record['run_id'] == launch.run_id
                    and type(record['accepted']) is bool and wire(record) == old,
                    'ordinary_evaluator_finalizer_retained_decision')
            for field in ('terminal_sha256', 'outputs_sha256', 'decision_sha256'):
                pinned_sha(record[field])
            require(token(record['evaluator_session']) != request.signal.fence.owner_session,
                    'ordinary_evaluator_finalizer_independence')
            return ReviewEvaluationReceipt(request, launch.run_id, record['accepted'])
        stopped = observe_exit(launch)
        if stopped is None:
            return None
        require(type(stopped) is GuardedNoWriteExit
                and (stopped.launch_sha256, stopped.lease_id, stopped.role_policy_sha256) ==
                (launch.launch_sha256, launch.lease_id, launch.role_policy_sha256)
                and stopped.mode == 'read-only' and stopped.state == 'exited-clean'
                and stopped.child_tree_gone is True and stopped.turn_completed is True
                and stopped.no_write_scope_verified is True,
                'ordinary_evaluator_finalizer_guard')
        require(token(stopped.evaluator_session) != request.signal.fence.owner_session,
                'ordinary_evaluator_finalizer_independence')
        pinned_sha(stopped.terminal_sha256)
        pinned_sha(stopped.outputs_sha256)
        decision = observe_decision(launch, stopped)
        if decision is None:
            return None
        require(type(decision) is GuardedNoWriteDecision and decision.request == request
                and decision.run_id == launch.run_id and decision.reviewer == reviewer
                and decision.evaluator_session == stopped.evaluator_session
                and (decision.terminal_sha256, decision.outputs_sha256) ==
                (stopped.terminal_sha256, stopped.outputs_sha256)
                and type(decision.accepted) is bool,
                'ordinary_evaluator_finalizer_decision')
        terminal = wire({
            'schema': _TERMINAL_SCHEMA, 'run_id': launch.run_id,
            'terminal_sha256': stopped.terminal_sha256, 'outputs_sha256': stopped.outputs_sha256,
            'decision_sha256': pinned_sha(decision.decision_sha256),
            'evaluator_session': decision.evaluator_session, 'accepted': decision.accepted,
        })
        with _handoff_directory(directory) as fd:
            require(_retained_handoff_bytes(fd, request.original_id + '.guarded-run', _LIMIT)
                    == run_bytes(launch), 'ordinary_evaluator_finalizer_reservation_changed')
            persist(fd, leaf, terminal)
        return ReviewEvaluationReceipt(request, launch.run_id, decision.accepted)

    return reserve, resolve_reserved, finalize


def bind_guarded_no_write_runtime(*, binding_sha256, reviewer_uid, open_reviewer_connection,
                                  observe_reviewer_receipt, **guard):
    """Return reserve, resolve and an enrolled terminal hook that can publish.

    The guarded executor reserves before starting and starts only on a
    create-new result. Its finalization hook calls the third returned port.
    The destination socket locator and authenticated same-original receipt
    reader come from the enrolled runtime, never from evaluation input.
    Publication reserves a single send; uncertain acknowledgement recovers
    through destination readback without resending or evaluating again.
    """
    binding = pinned_sha(binding_sha256)
    require(type(reviewer_uid) is int and 0 < reviewer_uid < 2**32-1
            and reviewer_uid != guard.get('native_uid')
            and callable(open_reviewer_connection) and callable(observe_reviewer_receipt),
            'ordinary_evaluator_finalizer_transport')
    reserve, resolve, finalize = bind_guarded_no_write_finalizer(**guard)
    directory = guard['directory']

    def publish(request):
        receipt = finalize(request)
        if receipt is None:
            return None
        raw = wire({'schema': 'uif.guarded-evaluator-terminal-publication/1',
                    'binding_sha256': binding, 'receipt': asdict(receipt)})
        name = request.original_id + '.guarded-publication'
        with _handoff_directory(directory) as fd:
            try:
                _publish_private_original(fd, name, raw, prefix='.guarded-publication-')
                fresh = True
            except FileExistsError:
                fresh = False
            require(_retained_handoff_bytes(fd, name, _LIMIT) == raw,
                    'ordinary_evaluator_finalizer_publication_changed')
            os.fsync(fd)
        if fresh:
            publish_guarded_evaluator_terminal(open_reviewer_connection(),
                binding_sha256=binding, reviewer_uid=reviewer_uid, receipt=receipt)
            # A transport retention ACK alone is not the destination verdict.
        observed = observe_reviewer_receipt(request)
        require(observed is None or type(observed) is ReviewEvaluationReceipt
                and observed == receipt, 'ordinary_evaluator_finalizer_publication_readback')
        return observed

    return reserve, resolve, publish
