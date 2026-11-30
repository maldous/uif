from dataclasses import asdict, replace
import os
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_evaluator_finalizer as finalizer
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationReceipt
import test_ordinary_guarded_evaluator as guard_fixture


class GuardedFinalizerTest(unittest.TestCase):
    def setUp(self):
        self.f = guard_fixture.GuardedEvaluatorTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        req = self.f.req
        self.req = replace(req, original_id=digest({
            'schema': 'uif.ordinary-review-run/1', 'signal': asdict(req.signal),
        }))
        self.launch = finalizer.GuardedNoWriteLaunch(self.req, '1' * 64, 'lease-1', '2' * 64)
        self.exit = finalizer.GuardedNoWriteExit(
            self.launch.launch_sha256, self.launch.lease_id, self.launch.role_policy_sha256,
            'read-only', 'exited-clean', True, True, 'review-session-1', '3' * 64, '4' * 64, True,
        )
        self.decision = finalizer.GuardedNoWriteDecision(
            self.req, self.launch.run_id, self.exit.terminal_sha256, self.exit.outputs_sha256,
            '5' * 64, self.req.reviewer, self.exit.evaluator_session, True,
        )
        self.launch_read = Mock(return_value=self.launch)
        self.exit_read = Mock(return_value=None)
        self.decision_read = Mock(return_value=None)
        self.reserve, self.resolve, self.finalize = self.ports()
        self.terminal = self.f.root / (self.req.original_id + '.guarded-decision')

    def ports(self, uid=None):
        return finalizer.bind_guarded_no_write_finalizer(
            directory=self.f.root, evaluator_uid=os.geteuid() if uid is None else uid,
            native_uid=self.f.custody.native_uid, reviewer=self.req.reviewer,
            profile_sha256=self.req.evaluator_profile_sha256, resolve_launch=self.launch_read,
            observe_exit=self.exit_read, observe_decision=self.decision_read)

    def test_reservation_precedes_terminal_and_allows_only_one_start(self):
        self.assertIsNone(self.resolve(self.req.original_id))
        self.assertIsNone(self.finalize(self.req))
        self.exit_read.assert_not_called()
        self.decision_read.assert_not_called()
        assigned, created = self.reserve(self.req)
        self.assertTrue(created)
        self.assertEqual(self.resolve(self.req.original_id), assigned)
        self.assertEqual(self.reserve(self.req), (assigned, False))
        self.assertEqual(assigned.evaluator_run_id, self.launch.run_id)
        self.launch_read.return_value = replace(self.launch, lease_id='other-lease')
        with self.assertRaises(Hold):
            self.reserve(self.req)
        with self.assertRaisesRegex(Hold, 'reservation_changed'):
            self.finalize(self.req)
        self.assertFalse(self.terminal.exists())

    def test_terminal_needs_both_authenticated_sources_and_is_durable(self):
        self.reserve(self.req)
        self.assertIsNone(self.finalize(self.req))
        self.decision_read.assert_not_called()
        self.exit_read.return_value = self.exit
        self.assertIsNone(self.finalize(self.req))
        self.assertFalse(self.terminal.exists())
        self.decision_read.return_value = self.decision
        expected = ReviewEvaluationReceipt(self.req, self.launch.run_id, True)
        self.assertEqual(self.finalize(self.req), expected)
        self.assertEqual(self.terminal.stat().st_mode & 0o777, 0o600)
        self.exit_read.reset_mock()
        self.decision_read.reset_mock()
        _, _, replacement = self.ports()
        self.assertEqual(replacement(self.req), expected)
        self.decision_read.assert_not_called()
        self.exit_read.assert_not_called()

    def test_wrong_guard_identity_or_unresolved_cleanup_does_not_decide(self):
        self.reserve(self.req)
        for name, value in [('launch_sha256', '7' * 64), ('role_policy_sha256', '9' * 64),
                            ('mode', 'workspace-write'), ('state', 'running'),
                            ('child_tree_gone', False), ('turn_completed', False),
                            ('evaluator_session', self.req.signal.fence.owner_session),
                            ('no_write_scope_verified', False)]:
            with self.subTest(field=name), self.assertRaises(Hold):
                self.exit_read.return_value = replace(self.exit, **{name: value})
                self.finalize(self.req)
        self.decision_read.assert_not_called()
        self.assertFalse(self.terminal.exists())

    def test_decision_mismatch_cannot_persist_and_negative_stays_negative(self):
        self.reserve(self.req)
        self.exit_read.return_value = self.exit
        for name, value in [('run_id', 'wrong-run'), ('outputs_sha256', '8' * 64),
                            ('terminal_sha256', '8' * 64), ('accepted', 'true'),
                            ('evaluator_session', 'different-session'),
                            ('reviewer', replace(self.req.reviewer, session_id='unrelated-reviewer'))]:
            with self.subTest(field=name), self.assertRaises(Hold):
                self.decision_read.return_value = replace(self.decision, **{name: value})
                self.finalize(self.req)
        self.assertFalse(self.terminal.exists())
        self.decision_read.return_value = replace(self.decision, accepted=False)
        self.assertFalse(self.finalize(self.req).accepted)

    def test_wrong_uid_or_caller_chosen_original_fails_before_resolution(self):
        reserve, resolve, finalize = self.ports(os.geteuid()+2)
        for invoke, value in [(reserve, self.req), (resolve, self.req.original_id), (finalize, self.req)]:
            with self.assertRaisesRegex(Hold, 'finalizer_role'):
                invoke(value)
        with self.assertRaisesRegex(Hold, 'finalizer_request'):
            self.reserve(replace(self.req, original_id='f' * 64))
        self.launch_read.assert_not_called()

    def test_terminal_hook_recovers_uncertain_send_without_resend(self):
        connect = Mock()
        observe = Mock(return_value=None)
        reserve, resolve, publish = finalizer.bind_guarded_no_write_runtime(
            directory=self.f.root, evaluator_uid=os.geteuid(), native_uid=self.f.custody.native_uid,
            reviewer=self.req.reviewer, profile_sha256=self.req.evaluator_profile_sha256,
            resolve_launch=self.launch_read, observe_exit=self.exit_read,
            observe_decision=self.decision_read, binding_sha256='8' * 64,
            reviewer_uid=os.geteuid(), open_reviewer_connection=connect,
            observe_reviewer_receipt=observe,
        )
        reserve(self.req)
        self.assertIsNone(publish(self.req))
        connect.assert_not_called()
        self.exit_read.return_value = self.exit
        self.decision_read.return_value = self.decision
        expected = ReviewEvaluationReceipt(self.req, self.launch.run_id, True)
        with patch.object(finalizer, 'publish_guarded_evaluator_terminal',
                          side_effect=OSError('reply lost')) as send:
            with self.assertRaises(OSError):
                publish(self.req)
            self.assertIsNone(publish(self.req))
            observe.return_value = replace(expected, evaluator_run_id='foreign-run')
            with self.assertRaisesRegex(Hold, 'publication_readback'):
                publish(self.req)
            observe.return_value = expected
            self.assertEqual(publish(self.req), expected)
            send.assert_called_once_with(connect.return_value, binding_sha256='8' * 64,
                                         reviewer_uid=os.geteuid(), receipt=expected)
            connect.assert_called_once_with()
        self.assertEqual(resolve(self.req.original_id).evaluator_run_id, self.launch.run_id)
