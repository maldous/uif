from dataclasses import asdict, replace
from pathlib import Path
import sys
import unittest

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest

import test_ordinary_review_evidence as fixtures

TOOLS = Path(__file__).resolve().parents[2] / 'tools' / 'delivery'
sys.path.insert(0, str(TOOLS))
import bootstrap_historical_reviewer as bootstrap
sys.path.remove(str(TOOLS))


class HistoricalReviewerBootstrapTest(unittest.TestCase):
    def setUp(self):
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp(); self.case = case
        self.owner = AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner')
        self.request = ReviewEvaluationRequest(
            digest({'schema':'uif.ordinary-review-run/1','signal':asdict(case.signal)}),
            'e'*64, case.signal, case.reviewer, 'f'*64)
        self.bootstrap = bootstrap.HistoricalReviewerBootstrap(
            self.owner, 'sealed-bootstrap', 'a'*64, self.request.original_id,
            case.signal.scope_sha256, 'b'*64, self.request.evidence_sha256,
            self.request.evaluator_profile_sha256, case.reviewer)

    def proof(self):
        return bootstrap.HistoricalUnstartedGuardProof(
            self.owner, self.bootstrap.bootstrap_original_sha256, self.request.original_id,
            self.case.signal.scope_sha256, self.bootstrap.intent_sha256,
            self.request.evidence_sha256, self.request.evaluator_profile_sha256,
            True, True, True, True)

    def test_exact_proof_and_durable_create_only_reservation_make_worker_binding(self):
        reservation = bootstrap.HistoricalFirstLaunchReservation(
            self.owner, self.bootstrap.bootstrap_original_sha256, self.request.original_id,
            self.case.signal.scope_sha256, self.bootstrap.intent_sha256,
            self.request.evidence_sha256, self.request.evaluator_profile_sha256,
            'bootstrap-1', True, True)
        binding = bootstrap.bind_historical_first_guarded(
            bootstrap=self.bootstrap, observe_unstarted=lambda original, request: self.proof(),
            reserve_create_only=lambda original, evidence: reservation)
        evidence = binding.observe_first_guarded(self.request, self.bootstrap.intent_sha256)
        self.assertEqual(evidence.request, self.request)
        eligibility = binding.reserve_first_guarded(evidence)
        self.assertEqual((eligibility.original_id, eligibility.created), (self.request.original_id, True))

    def test_missing_or_cross_scope_proof_does_not_authorize_a_first_submission(self):
        binding = bootstrap.bind_historical_first_guarded(
            bootstrap=self.bootstrap, observe_unstarted=lambda original, request: None,
            reserve_create_only=lambda *_: self.fail('must not reserve without proof'))
        self.assertIsNone(binding.observe_first_guarded(self.request, self.bootstrap.intent_sha256))
        binding = bootstrap.bind_historical_first_guarded(
            bootstrap=self.bootstrap,
            observe_unstarted=lambda original, request: replace(self.proof(), scope_sha256='0'*64),
            reserve_create_only=lambda *_: self.fail('must not reserve cross scope'))
        with self.assertRaisesRegex(Hold, 'bootstrap_proof'):
            binding.observe_first_guarded(self.request, self.bootstrap.intent_sha256)


if __name__ == '__main__':
    unittest.main()
