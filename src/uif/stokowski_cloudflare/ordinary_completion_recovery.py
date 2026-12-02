"""Bounded native, reviewer and Control recovery without a notification replay."""

from dataclasses import dataclass
import os

from ..effect_authority import ClaimFence, pinned_sha
from ..handoff_store import Hold, require
from ..quota_handoff import token
from .native_composition import OrdinaryCompletionSignal
from .ordinary_completion_reconcile import CompletionReconcileOutcome
from .ordinary_review_evidence import AuthenticatedOrdinaryReview, ProtectedOrdinaryResult
from .ordinary_review_journal import ReviewCustody, _same_realm

_MAX_PAGE = 64


@dataclass(frozen=True)
class CompletionRecoveryPage:
    """An exact bounded page from the installed owner runtime's reader."""

    items: tuple
    next_cursor: str | None = None
    held: int = 0


@dataclass(frozen=True)
class NativeCompletionCandidate:
    """Internal references from the enrolled native lifecycle; never a wire hint."""

    owner: object
    issue: object
    attempt: object
    grant: object
    original: object


@dataclass(frozen=True)
class ReviewRecoveryOutcome:
    signal: OrdinaryCompletionSignal
    status: str


def _uid(value):
    require(type(value) is int and 0 <= value < 2**32-1, 'ordinary_completion_recovery_role')
    return value


def _roster(projects):
    require(type(projects) in (tuple, list, set, frozenset) and bool(projects)
            and len(projects) <= _MAX_PAGE, 'ordinary_completion_recovery_roster')
    return frozenset(token(project) for project in projects)


def _page(read, limit, cursor):
    require(type(limit) is int and 1 <= limit <= _MAX_PAGE, 'ordinary_completion_recovery_limit')
    if cursor is not None:
        token(cursor)
    page = read(limit, cursor)
    require(type(page) is CompletionRecoveryPage and type(page.items) is tuple
            and type(page.held) is int and 0 <= page.held <= limit
            and len(page.items) + page.held <= limit, 'ordinary_completion_recovery_page')
    if page.next_cursor is not None:
        require(token(page.next_cursor) != cursor, 'ordinary_completion_recovery_cursor')
    return page


def _signal(signal, enabled):
    require(type(signal) is OrdinaryCompletionSignal and type(signal.fence) is ClaimFence
            and token(signal.project) in enabled and type(signal.run) is int
            and 0 < signal.run <= 2**53-1, 'ordinary_completion_recovery_signal')
    token(signal.attempt_id)
    for pin in (signal.claim_request_id, signal.grant_sha256, signal.scope_sha256,
                signal.completion_sha256):
        pinned_sha(pin)
    return signal.claim_request_id, signal.attempt_id


def _unique_signals(items, enabled):
    seen = {}
    for signal in items:
        key = _signal(signal, enabled)
        original = seen.setdefault(key, signal)
        require(original == signal, 'ordinary_completion_recovery_original_changed')
    return tuple(seen.values())


def bind_native_completion_recovery_source(*, native_uid, projects, composition, read_current):
    """Produce exact retained notices from enrolled current native custody.

    The installed native lifecycle supplies a bounded read of its verified
    current owner/attempt/grant references. The composition independently
    checks the retained result, workspace, report disposition, no-write
    claim and retained notice. A missing notice is not reconstructed or
    re-sent. Do not mount this reader over writable paths or work catalogues.
    Any cross-UID use goes through the deployed authenticated owner reader.
    """
    uid, enabled = _uid(native_uid), _roster(projects)
    require(uid > 0 and callable(getattr(composition, 'read_only_completion_inputs', None))
            and callable(read_current), 'ordinary_completion_recovery_binding')

    def read(limit, cursor=None):
        require(os.geteuid() == uid, 'ordinary_completion_recovery_role')
        page = _page(read_current, limit, cursor)
        signals = []
        held = page.held
        for candidate in page.items:
            require(type(candidate) is NativeCompletionCandidate,
                    'ordinary_completion_recovery_candidate')
            owner, issue, attempt, grant, original = (
                candidate.owner, candidate.issue, candidate.attempt, candidate.grant, candidate.original,
            )
            try:
                require(token(owner.project_name) in enabled and original.project == owner.project_name
                        and original.attempt_id == attempt.session_id
                        and grant.attempts == (original.attempt_id,),
                        'ordinary_completion_recovery_candidate')
                record = getattr(attempt, 'settlement_record', None)
                run = record.get('run') if isinstance(record, dict) else None
                require(type(run) is int and 0 < run <= 2**53-1,
                        'ordinary_completion_recovery_candidate')
                _, result = composition.read_only_completion_inputs(owner, issue, attempt, grant, original)
                signal = OrdinaryCompletionSignal(owner.project_name, original.lease.fence,
                    original.attempt_id, grant.claim(composition.remote.identity).request_id,
                    grant.expected_grant_sha256, grant.scope_sha256, run, result)
                _signal(signal, enabled)
                observed = composition.read_only_completion_inputs(
                    owner, issue, attempt, grant, original, evidence_for=signal)
                require(type(observed) is ProtectedOrdinaryResult and observed.retained_signal == signal,
                        'ordinary_completion_recovery_original_changed')
                signals.append(signal)
            except (Hold, OSError, KeyError):
                # An unresolved individual original cannot hold other projects.
                # Protected retained inputs can be removed or reshaped while a
                # Native reader is paging.  That candidate is unavailable for
                # this read, not evidence that its siblings are unavailable.
                held += 1
        return CompletionRecoveryPage(_unique_signals(tuple(signals), enabled), page.next_cursor, held)

    return read


def bind_reviewer_completion_recovery(*, custody, projects, read_native, review):
    """Existing reviewer tick: bound first review or same-original recovery."""
    enabled = _roster(projects)
    require(type(custody) is ReviewCustody and callable(read_native) and callable(review),
            'ordinary_completion_recovery_binding')

    def recover(*, limit=16, cursor=None):
        require(os.geteuid() == custody.reviewer_uid, 'ordinary_completion_recovery_role')
        page = _page(read_native, limit, cursor)
        signals = _unique_signals(page.items, enabled)
        outcomes = []
        for signal in signals:
            try:
                _same_realm(custody, signal)
                result = review(signal)
                if result is None:
                    status = 'awaiting-evaluation'
                else:
                    require(type(result) is AuthenticatedOrdinaryReview and result.signal == signal
                            and result.reviewer == custody.reviewer and type(result.accepted) is bool,
                            'ordinary_completion_recovery_verdict')
                    status = 'reviewed' if result.accepted else 'rejected'
            except (Hold, OSError):
                status = 'held'
            outcomes.append(ReviewRecoveryOutcome(signal, status))
        return CompletionRecoveryPage(tuple(outcomes), page.next_cursor, page.held)

    return recover


def bind_control_completion_recovery(*, control_uid, custody, projects, read_native, reconcile):
    """Existing Control tick: same retained original; never derive a verdict."""
    uid, enabled = _uid(control_uid), _roster(projects)
    require(type(custody) is ReviewCustody and uid not in (custody.native_uid, custody.reviewer_uid)
            and callable(read_native) and callable(reconcile), 'ordinary_completion_recovery_binding')

    def recover(*, limit=16, cursor=None):
        require(os.geteuid() == uid, 'ordinary_completion_recovery_role')
        page = _page(read_native, limit, cursor)
        signals = _unique_signals(page.items, enabled)
        outcomes = []
        for signal in signals:
            try:
                _same_realm(custody, signal)
                # Existing Control reconciliation observes any reserved
                # original and atomically submits only an unreserved original.
                returned = reconcile((signal,))
                require(type(returned) is tuple and len(returned) == 1
                        and type(returned[0]) is CompletionReconcileOutcome
                        and returned[0].signal == signal
                        and returned[0].status in ('accepted', 'awaiting-review', 'held'),
                        'ordinary_completion_recovery_control_receipt')
                outcomes.append(returned[0])
            except (Hold, OSError):
                outcomes.append(CompletionReconcileOutcome(signal, 'held'))
        return CompletionRecoveryPage(tuple(outcomes), page.next_cursor, page.held)

    return recover
