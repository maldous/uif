"""One guarded exact-result independent review, using the existing role lifecycle."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import os

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import require, decode, digest, wire
from ..quota_handoff import token
from .native_composition import OrdinaryCompletionSignal, _retain_handoff_original, _retained_handoff_bytes
from .ordinary_review_evidence import AuthenticatedOrdinaryReview, ProtectedOrdinaryResult
from .ordinary_review_journal import (
    ReviewCustody, _directory, observe_review_verdict, retain_review_verdict, verified_review_verdict,
)

_LIMIT = 16_384


@dataclass(frozen=True)
class ReviewEvaluationRequest:
    original_id: str
    evidence_sha256: str
    signal: OrdinaryCompletionSignal
    reviewer: AuthorityIdentity
    evaluator_profile_sha256: str


@dataclass(frozen=True)
class ReviewEvaluationReceipt:
    """Only from an authenticated installed evaluator, never from result text."""

    request: ReviewEvaluationRequest
    evaluator_run_id: str
    accepted: bool


@dataclass(frozen=True)
class ReviewerVerdictRetainedEvent:
    """Non-authoritative wake hint emitted only after a verified verdict exists.

    The event carries the exact completion signal and a pin of the retained
    review, but never the decision itself. A recipient must independently
    re-read the retained verdict; its acknowledgement is not a verdict or a
    release.
    """

    signal: OrdinaryCompletionSignal
    verdict_sha256: str

    def __post_init__(self):
        require(type(self.signal) is OrdinaryCompletionSignal
                and pinned_sha(self.verdict_sha256) == self.verdict_sha256,
                'ordinary_review_worker_retained_event')


@dataclass(frozen=True)
class FirstGuardedRecoveryEvidence:
    """Authenticated owner evidence that this exact intent never entered guard custody."""

    owner: AuthorityIdentity
    request: ReviewEvaluationRequest
    intent_sha256: str
    evidence_sha256: str
    evaluator_profile_sha256: str
    authenticated: bool
    no_guard_reservation: bool
    no_guard_start: bool


@dataclass(frozen=True)
class FirstGuardedBootstrapEligibility:
    """One durable create-only eligibility, separate from guard reservation."""

    owner: AuthorityIdentity
    original_id: str
    intent_sha256: str
    evidence_sha256: str
    evaluator_profile_sha256: str
    eligibility_id: str
    created: bool


@dataclass(frozen=True)
class FirstGuardedRecoveryBinding:
    """Optional protected owner port; this worker never manufactures this authority."""

    owner: AuthorityIdentity
    observe_first_guarded: object
    reserve_first_guarded: object
    # A first-launch exception must be named, not inferred from a missing
    # observation for an unrelated ordinary review.
    original_id: str = None
    confirm_prefork: object = None


def _retained_receipt(custody, request):
    fd = _directory(custody)
    try:
        try:
            raw = _retained_handoff_bytes(fd, request.original_id+'.evaluation-receipt', _LIMIT)
        except FileNotFoundError:
            return None
    finally:
        os.close(fd)
    saved = decode(raw,limit=_LIMIT)
    require(type(saved) is dict and saved.keys()=={'schema','receipt'}
            and saved['schema']=='uif.ordinary-review-evaluation-receipt/1'
            and raw==wire(saved) and type(saved['receipt']) is dict,
            'ordinary_review_worker_receipt')
    receipt = saved['receipt']
    require(receipt.keys()=={'request','evaluator_run_id','accepted'}
            and receipt['request']==asdict(request) and type(receipt['accepted']) is bool,
            'ordinary_review_worker_receipt')
    return ReviewEvaluationReceipt(request,token(receipt['evaluator_run_id']),receipt['accepted'])


def bind_ordinary_review_worker(*, custody, evaluator_profile_sha256, resolve_current,
                                submit_evaluation, observe_evaluation,
                                first_guarded_recovery=None, on_retained_verdict=None,
                                resume_reserved_evaluation=None):
    """Resolve, reserve, evaluate or observe under the existing reviewer UID.

    The installed resolver obtains the authorized native original. Submit
    receives the request and verified private bytes for its first execution.
    Observe receives only the stable request, and must never start a run.
    Authentication of the evaluator and its run receipt belongs to their
    installed role adapter; no public endpoint or privilege is introduced.
    """
    require(type(custody) is ReviewCustody and all(callable(p) for p in (
        resolve_current,submit_evaluation,observe_evaluation)), 'ordinary_review_worker_binding')
    require(first_guarded_recovery is None or (
        type(first_guarded_recovery) is FirstGuardedRecoveryBinding
        and type(first_guarded_recovery.owner) is AuthorityIdentity
        and first_guarded_recovery.owner != custody.reviewer
        and callable(first_guarded_recovery.observe_first_guarded)
        and callable(first_guarded_recovery.reserve_first_guarded)
        and (first_guarded_recovery.original_id is None
             or type(first_guarded_recovery.original_id) is str)
        and (first_guarded_recovery.confirm_prefork is None or (
            first_guarded_recovery.original_id is not None
            and callable(first_guarded_recovery.confirm_prefork)))),
        'ordinary_review_worker_first_guarded_binding')
    require(on_retained_verdict is None or callable(on_retained_verdict),
            'ordinary_review_worker_retained_hook')
    require(resume_reserved_evaluation is None or (
        callable(resume_reserved_evaluation) and first_guarded_recovery is None),
        'ordinary_review_worker_resume_binding')
    profile = pinned_sha(evaluator_profile_sha256)

    def notify_retained(verdict):
        """Best-effort one-way wake after durable retention.

        The supplied hook must enqueue/ACK only. It must not synchronously
        reconcile through Control while this reviewer handler owns its listener
        or custody lock; the separately scheduled Control receiver does that.
        """
        require(type(verdict) is AuthenticatedOrdinaryReview,
                'ordinary_review_worker_retained_verdict')
        if on_retained_verdict is None:
            return
        event = ReviewerVerdictRetainedEvent(verdict.signal, digest(asdict(verdict)))
        try:
            on_retained_verdict(event)
        except Exception:
            # Delivery is non-authoritative. Keep the durable verdict for the
            # existing reconciliation pass; never repeat provider review.
            return

    def recover_first_guarded(request, current, intent_sha256):
        """Permit only a proven, never-started preexisting exact intent once."""
        if first_guarded_recovery is None:
            return None
        evidence = first_guarded_recovery.observe_first_guarded(request, intent_sha256)
        if evidence is None:
            return None
        require(type(evidence) is FirstGuardedRecoveryEvidence
                and evidence.owner == first_guarded_recovery.owner
                and evidence.request == request
                and evidence.intent_sha256 == intent_sha256
                and evidence.evidence_sha256 == request.evidence_sha256
                and evidence.evaluator_profile_sha256 == request.evaluator_profile_sha256
                and evidence.authenticated is True
                and evidence.no_guard_reservation is True
                and evidence.no_guard_start is True,
                'ordinary_review_worker_first_guarded_evidence')
        eligibility = first_guarded_recovery.reserve_first_guarded(evidence)
        if eligibility is None:
            return None
        require(type(eligibility) is FirstGuardedBootstrapEligibility
                and eligibility.owner == first_guarded_recovery.owner
                and eligibility.original_id == request.original_id
                and eligibility.intent_sha256 == intent_sha256
                and eligibility.evidence_sha256 == request.evidence_sha256
                and eligibility.evaluator_profile_sha256 == request.evaluator_profile_sha256
                and type(eligibility.created) is bool,
                'ordinary_review_worker_first_guarded_eligibility')
        token(eligibility.eligibility_id)
        if not eligibility.created:
            # A retained bootstrap can precede a failed Pool preparation. The
            # current enrolled Controller must independently prove that the
            # exact sealed launch has not entered the guard. The evaluator
            # still uses its existing durable one-shot run reservation.
            confirm = first_guarded_recovery.confirm_prefork
            if (confirm is None or request.original_id != first_guarded_recovery.original_id
                    or confirm(request) is not True):
                return None
        try:
            return submit_evaluation(request, current)
        except OSError:
            # The durable bootstrap eligibility closes retry; only the exact
            # evaluator observation can reconcile a lost first-send reply.
            return observe_evaluation(request)

    def review(signal):
        require(type(signal) is OrdinaryCompletionSignal and os.geteuid()==custody.reviewer_uid,
                'ordinary_review_worker_role')
        stored = observe_review_verdict(custody,signal)
        if stored is not None:
            notify_retained(stored)
            return stored
        current = resolve_current(signal)
        require(type(current) is ProtectedOrdinaryResult and current.retained_signal==signal,
                'ordinary_review_worker_original')
        # Take the exact input pins. False is a placeholder here, not a verdict.
        pins = asdict(verified_review_verdict(custody,current,verdict=False))
        del pins['accepted']
        request = ReviewEvaluationRequest(
            digest({'schema':'uif.ordinary-review-run/1','signal':asdict(signal)}),
            digest(pins),signal,custody.reviewer,profile)
        name = request.original_id + '.evaluation-intent'
        raw = wire({'schema': 'uif.ordinary-review-evaluation/1', 'request': asdict(request)})
        fd = _directory(custody)
        try:
            if first_guarded_recovery is not None and request.original_id == first_guarded_recovery.original_id:
                # A scoped historical launch requires the *old* intent. Never
                # recreate it and let the ordinary first-send branch run.
                retained = _retained_handoff_bytes(fd, name, _LIMIT)
                require(retained == raw, 'ordinary_review_worker_historical_intent')
                intent_created, intent_sha256 = False, sha256(retained).hexdigest()
            else:
                intent = _retain_handoff_original(custody.directory, name, raw, _LIMIT)
                intent_created, intent_sha256 = intent.created, intent.producer_sha256
            current_directory = custody.directory.stat(follow_symlinks=False)
            prior_directory = os.fstat(fd)
            require((current_directory.st_dev,current_directory.st_ino)==
                    (prior_directory.st_dev,prior_directory.st_ino),'ordinary_review_worker_directory')
        finally:
            os.close(fd)
        receipt = _retained_receipt(custody,request)
        require(not intent_created or receipt is None,'ordinary_review_worker_receipt_unreserved')
        if intent_created:
            try:
                receipt = submit_evaluation(request,current)
            except OSError:
                pass
        if receipt is None and not intent_created:
            receipt = observe_evaluation(request)
            if receipt is None:
                if resume_reserved_evaluation is None:
                    receipt = recover_first_guarded(request, current, intent_sha256)
                else:
                    resume_reserved_evaluation(request, intent_sha256)
        if receipt is None and intent_created:
            receipt = observe_evaluation(request)
        if receipt is None:
            return None
        require(type(receipt) is ReviewEvaluationReceipt and receipt.request==request
                and type(receipt.accepted) is bool,'ordinary_review_worker_receipt')
        token(receipt.evaluator_run_id)
        fd = _directory(custody)
        try:
            _retain_handoff_original(custody.directory,request.original_id+'.evaluation-receipt',
                wire({'schema':'uif.ordinary-review-evaluation-receipt/1','receipt':asdict(receipt)}),_LIMIT)
            current_directory = custody.directory.stat(follow_symlinks=False)
            prior_directory = os.fstat(fd)
            require((current_directory.st_dev,current_directory.st_ino)==
                    (prior_directory.st_dev,prior_directory.st_ino),'ordinary_review_worker_directory')
        finally:
            os.close(fd)
        verdict = retain_review_verdict(custody,current,verdict=receipt.accepted)
        notify_retained(verdict)
        return verdict

    return review
