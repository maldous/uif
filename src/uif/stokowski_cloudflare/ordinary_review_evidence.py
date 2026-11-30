"""Map independently authenticated approval into exact ordinary Control evidence."""
from dataclasses import asdict, dataclass

from ..effect_authority import AuthorityIdentity, ClaimFence, Operation
from ..handoff_store import digest, require
from .native_composition import OrdinaryCompletionSignal
from .ordinary_completion_caller import ReviewedOrdinaryCompletion


@dataclass(frozen=True)
class ProtectedOrdinaryResult:
    """Return only from the installed native-custody/readback adapter.

    The adapter must freshly verify the current no-write claim/grant and
    report disposition, including authoritative exact absence for a retained
    report operation. It reads the actual retained notice with
    observe_ordinary_completion_signal; it must never simply echo the hint.
    """

    retained_signal: OrdinaryCompletionSignal
    native_original_id: str
    intent_raw: bytes
    result_raw: bytes
    result_text: str
    report_operation: Operation | None
    report_disposition: str


@dataclass(frozen=True)
class AuthenticatedOrdinaryReview:
    """Return from protected reviewer custody, never decode from a native hint."""

    reviewer: AuthorityIdentity
    signal: OrdinaryCompletionSignal
    native_original_id: str
    intent_sha256: str
    result_sha256: str
    report_sha256: str
    accepted: bool


def resolve_ordinary_review(signal, *, resolve_current, resolve_approval, reviewer_identity):
    """Resolve one existing approval; do not review, send or request new authority."""
    require(type(signal) is OrdinaryCompletionSignal and type(signal.fence) is ClaimFence
            and type(reviewer_identity) is AuthorityIdentity
            and (reviewer_identity.authority_id, reviewer_identity.deployment_sha256,
                 reviewer_identity.policy_sha256) == (signal.fence.authority_id,
                signal.fence.deployment_sha256, signal.fence.policy_sha256)
            and reviewer_identity.session_id != signal.fence.owner_session
            and callable(resolve_current) and callable(resolve_approval),
            'ordinary_review_independent_identity')
    current = resolve_current(signal)
    native_id = digest({'kind': 'uif.native-codex-turn/1',
                        'issue_id': signal.fence.scope.key.issue_id, 'attempt_id': signal.attempt_id})
    require(type(current) is ProtectedOrdinaryResult and current.retained_signal == signal
            and current.native_original_id == native_id,
            'ordinary_review_current_original')
    operation = current.report_operation
    require((operation is None and current.report_disposition == 'suppressed')
            or (type(operation) is Operation and current.report_disposition == 'exact-original-absent'),
            'ordinary_review_report_disposition')

    approval = resolve_approval(signal)
    require(type(approval) is AuthenticatedOrdinaryReview and approval.accepted is True
            and approval.reviewer == reviewer_identity and approval.signal == signal
            and approval.native_original_id == native_id,
            'ordinary_review_approved_original')
    request_id = digest({'kind': 'uif.ordinary-review-attestation/1', 'signal': asdict(signal)})
    reviewed = ReviewedOrdinaryCompletion(request_id, signal.fence, signal.attempt_id,
        signal.claim_request_id, signal.grant_sha256, signal.run, native_id,
        current.intent_raw, current.result_raw, current.result_text, approval.intent_sha256,
        approval.result_sha256, operation, approval.report_sha256)
    require(reviewed.request()[1] == signal.completion_sha256, 'ordinary_review_completion_changed')
    return signal.project, signal.scope_sha256, reviewed
