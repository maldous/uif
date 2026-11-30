"""One guarded exact-result independent review, using the existing role lifecycle."""
from dataclasses import asdict, dataclass
import os

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import require, decode, digest, wire
from ..quota_handoff import token
from .native_composition import OrdinaryCompletionSignal, _retain_handoff_original, _retained_handoff_bytes
from .ordinary_review_evidence import ProtectedOrdinaryResult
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
                                submit_evaluation, observe_evaluation):
    """Resolve, reserve, evaluate or observe under the existing reviewer UID.

    The installed resolver obtains the authorized native original. Submit
    receives the request and verified private bytes for its first execution.
    Observe receives only the stable request, and must never start a run.
    Authentication of the evaluator and its run receipt belongs to their
    installed role adapter; no public endpoint or privilege is introduced.
    """
    require(type(custody) is ReviewCustody and all(callable(p) for p in (
        resolve_current,submit_evaluation,observe_evaluation)), 'ordinary_review_worker_binding')
    profile = pinned_sha(evaluator_profile_sha256)

    def review(signal):
        require(type(signal) is OrdinaryCompletionSignal and os.geteuid()==custody.reviewer_uid,
                'ordinary_review_worker_role')
        stored = observe_review_verdict(custody,signal)
        if stored is not None:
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
        fd = _directory(custody)
        try:
            intent = _retain_handoff_original(custody.directory,request.original_id+'.evaluation-intent',
                wire({'schema':'uif.ordinary-review-evaluation/1','request':asdict(request)}),_LIMIT)
            current_directory = custody.directory.stat(follow_symlinks=False)
            prior_directory = os.fstat(fd)
            require((current_directory.st_dev,current_directory.st_ino)==
                    (prior_directory.st_dev,prior_directory.st_ino),'ordinary_review_worker_directory')
        finally:
            os.close(fd)
        receipt = _retained_receipt(custody,request)
        require(not intent.created or receipt is None,'ordinary_review_worker_receipt_unreserved')
        if intent.created:
            try:
                receipt = submit_evaluation(request,current)
            except OSError:
                pass
        if receipt is None:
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
        return retain_review_verdict(custody,current,verdict=receipt.accepted)

    return review
