from dataclasses import asdict, replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare import ordinary_review_journal as journal
from uif.stokowski_cloudflare import ordinary_review_worker as worker
import test_ordinary_review_evidence as fixtures


class OrdinaryReviewWorkerTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.case = fixtures.OrdinaryReviewEvidenceTest()
        self.case.setUp()
        self.custody = journal.ReviewCustody(self.root,self.case.reviewer,os.geteuid(),os.geteuid()+1)
        for module in (journal,worker):
            patcher=patch.object(module,'_directory',lambda c:os.open(c.directory,os.O_RDONLY|os.O_DIRECTORY))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.submit=Mock()
        self.observe=Mock(return_value=None)
        self.current=Mock(return_value=self.case.current)

    def worker(self, profile='f'*64, recovery=None, on_retained_verdict=None):
        return worker.bind_ordinary_review_worker(custody=self.custody,evaluator_profile_sha256=profile,
            resolve_current=self.current,submit_evaluation=self.submit,observe_evaluation=self.observe,
            first_guarded_recovery=recovery, on_retained_verdict=on_retained_verdict)

    def preexisting(self, profile='f'*64):
        pins = asdict(worker.verified_review_verdict(self.custody, self.case.current, verdict=False))
        del pins['accepted']
        request = worker.ReviewEvaluationRequest(
            digest({'schema':'uif.ordinary-review-run/1','signal':asdict(self.case.signal)}),
            digest(pins), self.case.signal, self.custody.reviewer, profile)
        intent = worker._retain_handoff_original(
            self.custody.directory, request.original_id+'.evaluation-intent',
            wire({'schema':'uif.ordinary-review-evaluation/1','request':asdict(request)}), worker._LIMIT)
        self.assertTrue(intent.created)
        return request, intent

    def recovery(self, observe, reserve):
        return worker.FirstGuardedRecoveryBinding(
            worker.AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner'), observe, reserve)

    def test_lost_reply_observes_same_evaluator_run_without_second_execution(self):
        self.submit.side_effect=OSError('lost reply')
        self.assertIsNone(self.worker()(self.case.signal))
        request,current=self.submit.call_args.args
        self.assertEqual(current,self.case.current)
        self.observe.return_value=worker.ReviewEvaluationReceipt(request,'run-1',True)
        self.assertEqual(self.worker()(self.case.signal),self.case.approval)
        self.assertEqual(self.worker()(self.case.signal),self.case.approval)
        self.submit.assert_called_once()
        self.assertEqual(len(list(self.root.iterdir())),3)

    def test_lost_resume_reply_recovers_the_same_terminal_without_sending_again(self):
        request, intent = self.preexisting()
        resume = Mock(side_effect=OSError('resume acknowledgement lost'))
        review = worker.bind_ordinary_review_worker(custody=self.custody,
            evaluator_profile_sha256=request.evaluator_profile_sha256,
            resolve_current=self.current, submit_evaluation=self.submit,
            observe_evaluation=self.observe, resume_reserved_evaluation=resume)

        with self.assertRaises(OSError):
            review(self.case.signal)
        self.assertIsNone(journal.observe_review_verdict(self.custody, self.case.signal))
        self.observe.return_value = worker.ReviewEvaluationReceipt(request, 'run-1', True)
        self.assertEqual(review(self.case.signal), self.case.approval)
        resume.assert_called_once_with(request, intent.producer_sha256)
        self.submit.assert_not_called()

    def test_reserved_original_refuses_wrong_evaluator_profile_or_stale_receipt(self):
        self.submit.return_value=None
        self.assertIsNone(self.worker()(self.case.signal))
        request=self.submit.call_args.args[0]
        with self.assertRaises(Hold):
            self.worker('0'*64)(self.case.signal)
        self.observe.return_value=worker.ReviewEvaluationReceipt(replace(request,evidence_sha256='9'*64),'run-1',True)
        with self.assertRaisesRegex(Hold,'worker_receipt'):
            self.worker()(self.case.signal)
        self.assertIsNone(journal.observe_review_verdict(self.custody,self.case.signal))
        self.submit.assert_called_once()

    def test_replacement_recovers_persisted_receipt_if_verdict_write_interrupted(self):
        self.submit.side_effect=lambda req,_:worker.ReviewEvaluationReceipt(req,'run-1',False)
        with patch.object(worker,'retain_review_verdict',side_effect=OSError('lost before verdict')):
            with self.assertRaises(OSError):
                self.worker()(self.case.signal)
        result=self.worker()(self.case.signal)
        self.assertFalse(result.accepted)
        self.submit.assert_called_once()
        self.observe.assert_not_called()

    def test_emits_one_way_wake_only_after_fresh_or_recovered_durable_verdict(self):
        events = []
        self.submit.side_effect = lambda req, _: worker.ReviewEvaluationReceipt(req, 'run-1', False)

        def wake(event):
            # The hook observes a record which already exists; it does not
            # receive a decision or turn acknowledgement as its payload.
            retained = journal.observe_review_verdict(self.custody, event.signal)
            self.assertIsNotNone(retained)
            self.assertEqual(event.verdict_sha256, digest(asdict(retained)))
            events.append(event)

        review = self.worker(on_retained_verdict=wake)
        self.assertFalse(review(self.case.signal).accepted)
        # A replacement/recovery read emits the same non-authoritative wake.
        self.assertFalse(review(self.case.signal).accepted)
        self.assertEqual([event.signal for event in events], [self.case.signal, self.case.signal])
        self.submit.assert_called_once()

    def test_wake_outage_cannot_repeat_or_hide_a_durable_verdict(self):
        self.submit.side_effect = lambda req, _: worker.ReviewEvaluationReceipt(req, 'run-1', True)
        wake = Mock(side_effect=OSError('wake unavailable'))
        self.assertEqual(self.worker(on_retained_verdict=wake)(self.case.signal), self.case.approval)
        self.assertEqual(journal.observe_review_verdict(self.custody, self.case.signal), self.case.approval)
        self.submit.assert_called_once()
        wake.assert_called_once()

    def test_preexisting_intent_observes_then_uses_one_create_only_first_guarded_eligibility(self):
        request, intent = self.preexisting()
        calls = []

        def observe_evaluation(candidate):
            self.assertEqual(candidate, request)
            calls.append('evaluate-observe')
            return None

        def observe_first(candidate, intent_sha256):
            self.assertEqual((candidate, intent_sha256), (request, intent.producer_sha256))
            self.assertEqual(calls, ['evaluate-observe'])
            calls.append('first-observe')
            return worker.FirstGuardedRecoveryEvidence(
                recovery.owner, request, intent.producer_sha256, request.evidence_sha256,
                request.evaluator_profile_sha256, True, True, True)

        def reserve_first(evidence):
            self.assertEqual(evidence.request, request)
            self.assertEqual(calls, ['evaluate-observe', 'first-observe'])
            calls.append('bootstrap-reserve')
            return worker.FirstGuardedBootstrapEligibility(
                recovery.owner, request.original_id, intent.producer_sha256, request.evidence_sha256,
                request.evaluator_profile_sha256, 'bootstrap-1', True)

        recovery = replace(self.recovery(observe_first, reserve_first), original_id=request.original_id)
        self.observe.side_effect = observe_evaluation
        self.submit.side_effect = lambda candidate, current: (
            calls.append('submit') or worker.ReviewEvaluationReceipt(candidate, 'run-1', True))
        self.assertEqual(self.worker(recovery=recovery)(self.case.signal), self.case.approval)
        self.assertEqual(calls, ['evaluate-observe', 'first-observe', 'bootstrap-reserve', 'submit'])
        self.submit.assert_called_once_with(request, self.case.current)

    def test_historical_launch_cannot_create_missing_intent_or_rewrite_drifted_intent(self):
        request, intent = self.preexisting()
        recovery = replace(self.recovery(Mock(), Mock()), original_id=request.original_id)
        intent.path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.worker(recovery=recovery)(self.case.signal)
        self.assertFalse(intent.path.exists())
        intent.path.write_bytes(b'changed')
        intent.path.chmod(0o600)
        with self.assertRaisesRegex(Hold, 'historical_intent'):
            self.worker(recovery=recovery)(self.case.signal)
        self.assertEqual(intent.path.read_bytes(), b'changed')
        self.submit.assert_not_called()
        self.observe.assert_not_called()
        recovery.observe_first_guarded.assert_not_called()

    def test_preexisting_intent_never_submits_on_missing_or_uncertain_first_guarded_evidence(self):
        request, intent = self.preexisting()
        self.observe.return_value = None
        self.assertIsNone(self.worker()(self.case.signal))
        self.submit.assert_not_called()
        self.observe.assert_called_once_with(request)

        for evidence, eligibility in (
                (None, None),
                (worker.FirstGuardedRecoveryEvidence(
                    worker.AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner'), request,
                    intent.producer_sha256, request.evidence_sha256, request.evaluator_profile_sha256,
                    True, True, False), None),
        ):
            with self.subTest(evidence=evidence):
                recovery = self.recovery(Mock(return_value=evidence), Mock(return_value=eligibility))
                if evidence is None:
                    self.assertIsNone(self.worker(recovery=recovery)(self.case.signal))
                else:
                    with self.assertRaisesRegex(Hold, 'first_guarded_evidence'):
                        self.worker(recovery=recovery)(self.case.signal)
                self.submit.assert_not_called()

    def test_preexisting_intent_never_resends_when_bootstrap_eligibility_exists_or_crosses_run(self):
        request, intent = self.preexisting()
        owner = worker.AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner')
        evidence = worker.FirstGuardedRecoveryEvidence(
            owner, request, intent.producer_sha256, request.evidence_sha256,
            request.evaluator_profile_sha256, True, True, True)
        self.observe.return_value = None

        existing = worker.FirstGuardedBootstrapEligibility(
            owner, request.original_id, intent.producer_sha256, request.evidence_sha256,
            request.evaluator_profile_sha256, 'bootstrap-1', False)
        self.assertIsNone(self.worker(recovery=self.recovery(Mock(return_value=evidence),
                                                               Mock(return_value=existing)))(self.case.signal))
        self.submit.assert_not_called()

        wrong = replace(existing, created=True, evidence_sha256='0'*64)
        with self.assertRaisesRegex(Hold, 'first_guarded_eligibility'):
            self.worker(recovery=self.recovery(Mock(return_value=evidence),
                                                Mock(return_value=wrong)))(self.case.signal)
        self.submit.assert_not_called()

    def test_recovered_first_send_lost_reply_only_observes_same_original_after_reservation(self):
        request, intent = self.preexisting()
        owner = worker.AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner')
        evidence = worker.FirstGuardedRecoveryEvidence(
            owner, request, intent.producer_sha256, request.evidence_sha256,
            request.evaluator_profile_sha256, True, True, True)
        eligibility = worker.FirstGuardedBootstrapEligibility(
            owner, request.original_id, intent.producer_sha256, request.evidence_sha256,
            request.evaluator_profile_sha256, 'bootstrap-1', True)
        self.observe.side_effect = [None, worker.ReviewEvaluationReceipt(request, 'run-1', False)]
        self.submit.side_effect = OSError('lost guarded reply')
        result = self.worker(recovery=self.recovery(Mock(return_value=evidence),
                                                    Mock(return_value=eligibility)))(self.case.signal)
        self.assertFalse(result.accepted)
        self.submit.assert_called_once_with(request, self.case.current)
        self.assertEqual(self.observe.call_count, 2)
        self.assertEqual(self.observe.call_args.args, (request,))

    def test_consumed_bootstrap_requires_current_prefork_confirmation(self):
        request, intent = self.preexisting()
        owner = worker.AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner')
        evidence = worker.FirstGuardedRecoveryEvidence(
            owner, request, intent.producer_sha256, request.evidence_sha256,
            request.evaluator_profile_sha256, True, True, True)
        retained = worker.FirstGuardedBootstrapEligibility(
            owner, request.original_id, intent.producer_sha256, request.evidence_sha256,
            request.evaluator_profile_sha256, 'bootstrap-1', False)
        confirm = Mock(side_effect=[None, True])
        recovery = worker.FirstGuardedRecoveryBinding(owner, Mock(return_value=evidence),
            Mock(return_value=retained), request.original_id, confirm)
        self.observe.return_value = None
        self.submit.return_value = worker.ReviewEvaluationReceipt(request, 'run-1', True)
        review = self.worker(recovery=recovery)
        self.assertIsNone(review(self.case.signal))
        self.submit.assert_not_called()
        self.assertEqual(review(self.case.signal), self.case.approval)
        self.assertEqual(review(self.case.signal), self.case.approval)
        self.submit.assert_called_once_with(request, self.case.current)
        self.assertEqual([call.args for call in confirm.call_args_list], [(request,), (request,)])

    def test_unverified_original_cannot_use_evaluator(self):
        self.current.return_value=replace(self.case.current,result_text='not original')
        with self.assertRaises(Hold):
            self.worker()(self.case.signal)
        self.submit.assert_not_called()
        self.observe.assert_not_called()
        self.assertFalse(list(self.root.iterdir()))
