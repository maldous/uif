"""Build a source-only first-guarded-review recovery binding from sealed owner proof.

This module neither opens reviewer custody, starts a guard, reserves a pool
slot, nor writes an original.  The enrolled owner supplies the separately
durable bootstrap port and its authenticated readback.
"""

from dataclasses import dataclass
from hashlib import sha256

from uif.effect_authority import AuthorityIdentity, pinned_sha
from uif.handoff_store import require
from uif.quota_handoff import token
from uif.stokowski_cloudflare.ordinary_review_worker import (
    FirstGuardedBootstrapEligibility, FirstGuardedRecoveryBinding,
    FirstGuardedRecoveryEvidence, ReviewEvaluationRequest,
)


@dataclass(frozen=True)
class HistoricalReviewerBootstrap:
    """The owner-sealed original that identifies one possible historical retry."""

    owner: AuthorityIdentity
    bootstrap_original_id: str
    bootstrap_original_sha256: str
    original_id: str
    scope_sha256: str
    intent_sha256: str
    evidence_sha256: str
    evaluator_profile_sha256: str
    reviewer: AuthorityIdentity

    def __post_init__(self):
        require(type(self.owner) is AuthorityIdentity and type(self.reviewer) is AuthorityIdentity
                and self.owner != self.reviewer, 'historical_reviewer_bootstrap_owner')
        token(self.bootstrap_original_id)
        for value in (self.bootstrap_original_sha256, self.original_id, self.scope_sha256,
                      self.intent_sha256, self.evidence_sha256, self.evaluator_profile_sha256):
            pinned_sha(value)


@dataclass(frozen=True)
class HistoricalUnstartedGuardProof:
    """Positive authenticated evidence, never an inference from an absent verdict."""

    owner: AuthorityIdentity
    bootstrap_original_sha256: str
    original_id: str
    scope_sha256: str
    intent_sha256: str
    evidence_sha256: str
    evaluator_profile_sha256: str
    authenticated: bool
    eligible: bool
    no_guard_reservation: bool
    no_guard_start: bool


@dataclass(frozen=True)
class HistoricalFirstLaunchReservation:
    """Owner's durable create-only fence for one historical guarded submission."""

    owner: AuthorityIdentity
    bootstrap_original_sha256: str
    original_id: str
    scope_sha256: str
    intent_sha256: str
    evidence_sha256: str
    evaluator_profile_sha256: str
    eligibility_id: str
    durable: bool
    created: bool


def _exact(value, bootstrap, request):
    return (type(value.owner) is AuthorityIdentity and value.owner == bootstrap.owner
            and value.bootstrap_original_sha256 == bootstrap.bootstrap_original_sha256
            and value.original_id == bootstrap.original_id == request.original_id
            and value.scope_sha256 == bootstrap.scope_sha256 == request.signal.scope_sha256
            and value.intent_sha256 == bootstrap.intent_sha256
            and value.evidence_sha256 == bootstrap.evidence_sha256 == request.evidence_sha256
            and value.evaluator_profile_sha256 == bootstrap.evaluator_profile_sha256
            == request.evaluator_profile_sha256)


def bind_historical_first_guarded(*, bootstrap, observe_unstarted, reserve_create_only):
    """Adapt the protected owner port to the worker's optional recovery seam."""
    require(type(bootstrap) is HistoricalReviewerBootstrap
            and callable(observe_unstarted) and callable(reserve_create_only),
            'historical_reviewer_bootstrap_binding')

    def observe(request, intent_sha256):
        require(type(request) is ReviewEvaluationRequest and intent_sha256 == bootstrap.intent_sha256,
                'historical_reviewer_bootstrap_request')
        proof = observe_unstarted(bootstrap, request)
        if proof is None:
            return None
        require(type(proof) is HistoricalUnstartedGuardProof and _exact(proof, bootstrap, request)
                and proof.authenticated is True and proof.eligible is True
                and proof.no_guard_reservation is True and proof.no_guard_start is True,
                'historical_reviewer_bootstrap_proof')
        return FirstGuardedRecoveryEvidence(
            bootstrap.owner, request, intent_sha256, request.evidence_sha256,
            request.evaluator_profile_sha256, True, True, True)

    def reserve(evidence):
        require(type(evidence) is FirstGuardedRecoveryEvidence
                and evidence.owner == bootstrap.owner and evidence.intent_sha256 == bootstrap.intent_sha256
                and evidence.request.original_id == bootstrap.original_id
                and evidence.request.signal.scope_sha256 == bootstrap.scope_sha256
                and evidence.evidence_sha256 == bootstrap.evidence_sha256
                and evidence.evaluator_profile_sha256 == bootstrap.evaluator_profile_sha256,
                'historical_reviewer_bootstrap_evidence')
        reservation = reserve_create_only(bootstrap, evidence)
        if reservation is None:
            return None
        require(type(reservation) is HistoricalFirstLaunchReservation
                and _exact(reservation, bootstrap, evidence.request)
                and reservation.durable is True and type(reservation.created) is bool,
                'historical_reviewer_bootstrap_reservation')
        token(reservation.eligibility_id)
        return FirstGuardedBootstrapEligibility(
            bootstrap.owner, reservation.original_id, reservation.intent_sha256,
            reservation.evidence_sha256, reservation.evaluator_profile_sha256,
            reservation.eligibility_id, reservation.created)

    return FirstGuardedRecoveryBinding(bootstrap.owner, observe, reserve, bootstrap.original_id)
