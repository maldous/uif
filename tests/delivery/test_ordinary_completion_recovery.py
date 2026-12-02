from dataclasses import replace
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_completion_recovery as recovery
from uif.stokowski_cloudflare.ordinary_completion_reconcile import CompletionReconcileOutcome
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationReceipt
import test_ordinary_completion_reconcile as control_fixture
import test_ordinary_review_worker as review_fixture


class CompletionRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.f = review_fixture.OrdinaryReviewWorkerTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.signal = self.f.case.signal
        self.page = recovery.CompletionRecoveryPage
        self.read = Mock(return_value=self.page((self.signal,), 'second-page'))
        self.review = self.f.worker()
        self.projects = ('OffMenu', 'UIF')

    def test_reviewer_recovers_lost_notice_and_late_evidence_without_relaunch(self):
        self.f.submit.side_effect = OSError('evaluator reply lost')
        recover = recovery.bind_reviewer_completion_recovery(custody=self.f.custody,
            projects=self.projects, read_native=self.read, review=self.review)
        first = recover(limit=4)
        self.read.assert_called_with(4, None)
        self.assertEqual(first.next_cursor, 'second-page')
        self.assertEqual(first.items, (recovery.ReviewRecoveryOutcome(
            self.signal, 'awaiting-evaluation'),))
        original = self.f.submit.call_args.args[0]
        self.f.observe.return_value = ReviewEvaluationReceipt(original, 'same-run', True)
        second = recover(limit=4, cursor='resume-token')
        self.read.assert_called_with(4, 'resume-token')
        self.assertEqual(second.items[0].status, 'reviewed')
        self.assertEqual(recover(limit=4).items[0].status, 'reviewed')
        self.f.submit.assert_called_once()

    def test_page_bound_and_changed_duplicate_hold_before_any_review(self):
        review = Mock()
        recover = recovery.bind_reviewer_completion_recovery(custody=self.f.custody,
            projects=self.projects, read_native=self.read, review=review)
        with self.assertRaisesRegex(Hold, 'recovery_limit'):
            recover(limit=65)
        self.read.assert_not_called()
        self.read.return_value = self.page((self.signal, self.signal))
        with self.assertRaisesRegex(Hold, 'recovery_page'):
            recover(limit=1)
        self.read.return_value = self.page((self.signal, replace(self.signal, run=8)))
        with self.assertRaisesRegex(Hold, 'recovery_original_changed'):
            recover(limit=2)
        self.read.return_value = self.page((self.signal,), 'same-token')
        with self.assertRaisesRegex(Hold, 'recovery_cursor'):
            recover(cursor='same-token')
        review.assert_not_called()

    def test_exact_duplicate_coalesces_and_one_held_item_does_not_stop_other(self):
        other = replace(self.signal, project='UIF', attempt_id='second', claim_request_id='0' * 64)
        self.read.return_value = self.page((self.signal, self.signal, other))
        review = Mock(side_effect=[Hold('first held'),
            replace(self.f.case.approval, signal=other, accepted=False)])
        recover = recovery.bind_reviewer_completion_recovery(custody=self.f.custody,
            projects=self.projects, read_native=self.read, review=review)
        self.assertEqual([x.status for x in recover().items], ['held', 'rejected'])
        self.assertEqual(review.call_count, 2)

    def test_native_source_rechecks_exact_notice_and_never_synthesizes_missing_one(self):
        signal = self.signal
        owner = SimpleNamespace(project_name=signal.project)
        issue = SimpleNamespace(id=signal.fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=signal.attempt_id, settlement_record={'run': signal.run})
        grant = SimpleNamespace(attempts=(signal.attempt_id,),
            expected_grant_sha256=signal.grant_sha256, scope_sha256=signal.scope_sha256,
            claim=Mock(return_value=SimpleNamespace(request_id=signal.claim_request_id)))
        original = SimpleNamespace(project=signal.project, attempt_id=signal.attempt_id,
                                   lease=SimpleNamespace(fence=signal.fence))
        candidate = recovery.NativeCompletionCandidate(owner, issue, attempt, grant, original)
        identity = object()
        composition = SimpleNamespace(remote=SimpleNamespace(identity=identity),
            read_only_completion_inputs=Mock(side_effect=[
                (self.f.root, signal.completion_sha256), self.f.case.current,
                (self.f.root, signal.completion_sha256), Hold('notice missing'),
            ]))
        read_current = Mock(return_value=self.page((candidate,), 'more'))
        read = recovery.bind_native_completion_recovery_source(native_uid=os.geteuid(),
            projects=self.projects, composition=composition, read_current=read_current)
        self.assertEqual(read(1), self.page((signal,), 'more'))
        self.assertEqual(composition.read_only_completion_inputs.call_args.kwargs,
                         {'evidence_for': signal})
        grant.claim.assert_called_with(identity)
        read_current.return_value = self.page((candidate,))
        self.assertEqual(read(1, 'more'), self.page((), held=1))
        self.assertEqual(composition.read_only_completion_inputs.call_count, 4)

    def test_native_source_holds_a_keyerror_candidate_without_hiding_healthy_sibling(self):
        signal = self.signal
        other = replace(signal, project='UIF', attempt_id='second', claim_request_id='0' * 64)
        identity = object()

        def candidate(current, record):
            owner = SimpleNamespace(project_name=current.project)
            issue = SimpleNamespace(id=current.fence.scope.key.issue_id)
            attempt = SimpleNamespace(session_id=current.attempt_id, settlement_record=record)
            grant = SimpleNamespace(attempts=(current.attempt_id,),
                expected_grant_sha256=current.grant_sha256, scope_sha256=current.scope_sha256,
                claim=Mock(return_value=SimpleNamespace(request_id=current.claim_request_id)))
            original = SimpleNamespace(project=current.project, attempt_id=current.attempt_id,
                                       lease=SimpleNamespace(fence=current.fence))
            return recovery.NativeCompletionCandidate(owner, issue, attempt, grant, original)

        broken, healthy = candidate(other, {}), candidate(signal, {'run': signal.run})

        def read_inputs(owner, issue, attempt, grant, original, *, evidence_for=None):
            if attempt is broken.attempt:
                raise KeyError('run')
            return self.f.case.current if evidence_for is not None else (self.f.root, signal.completion_sha256)

        composition = SimpleNamespace(remote=SimpleNamespace(identity=identity),
            read_only_completion_inputs=Mock(side_effect=read_inputs))
        read = recovery.bind_native_completion_recovery_source(native_uid=os.geteuid(),
            projects=self.projects, composition=composition,
            read_current=Mock(return_value=self.page((broken, healthy))))

        self.assertEqual(read(2), self.page((signal,), held=1))

    def test_control_recovers_same_authority_original_without_replaying_send(self):
        cf = control_fixture.CompletionReconcileTest()
        cf.setUp()
        self.addCleanup(cf.doCleanups)
        # The older caller fixture uses a symbolic claim; native notice
        # transport and the recovery reader require the real digest shape.
        claim = 'c' * 64
        cf.fixed.original = replace(cf.fixed.original, claim_request_id=claim)
        cf.signal = replace(cf.signal, claim_request_id=claim,
                            completion_sha256=cf.fixed.original.request()[1])
        selected = (cf.signal.project, cf.signal.scope_sha256, cf.fixed.original)
        cf.selected = None
        custody = replace(self.f.custody, reviewer_uid=os.geteuid()+2, native_uid=os.geteuid()+1)
        read = Mock(return_value=self.page((cf.signal,), 'next'))
        recover = recovery.bind_control_completion_recovery(control_uid=os.geteuid(),
            custody=custody, projects=self.projects, read_native=read, reconcile=cf.reconcile)
        self.assertEqual(recover().items[0].status, 'awaiting-review')
        self.assertEqual(cf.fixed.calls, [])
        cf.selected = selected
        self.assertEqual(recover().items[0].status, 'accepted')
        cf.fixed.known, cf.selected = cf.fixed.expected, None
        recovered = recover(cursor='resume')
        self.assertEqual(recovered.items[0].status, 'accepted')
        self.assertEqual(recovered.next_cursor, 'next')
        self.assertEqual(cf.fixed.calls.count(control_fixture.fixture.ROUTE), 1)

    def test_wrong_role_and_control_response_for_other_original_hold(self):
        control = Mock(return_value=(CompletionReconcileOutcome(
            replace(self.signal, run=8), 'accepted', {}),))
        custody = replace(self.f.custody, reviewer_uid=os.geteuid()+2, native_uid=os.geteuid()+1)
        wrong_uid = recovery.bind_control_completion_recovery(control_uid=os.geteuid()+3,
            custody=custody, projects=self.projects, read_native=self.read, reconcile=control)
        with self.assertRaisesRegex(Hold, 'recovery_role'):
            wrong_uid()
        self.read.assert_not_called()
        recover = recovery.bind_control_completion_recovery(control_uid=os.geteuid(),
            custody=custody, projects=self.projects, read_native=self.read, reconcile=control)
        self.assertEqual(recover().items[0].status, 'held')
