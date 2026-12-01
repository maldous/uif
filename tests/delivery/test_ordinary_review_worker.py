from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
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

    def worker(self, profile='f'*64):
        return worker.bind_ordinary_review_worker(custody=self.custody,evaluator_profile_sha256=profile,
            resolve_current=self.current,submit_evaluation=self.submit,observe_evaluation=self.observe)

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

    def test_unverified_original_cannot_use_evaluator(self):
        self.current.return_value=replace(self.case.current,result_text='not original')
        with self.assertRaises(Hold):
            self.worker()(self.case.signal)
        self.submit.assert_not_called()
        self.observe.assert_not_called()
        self.assertFalse(list(self.root.iterdir()))
