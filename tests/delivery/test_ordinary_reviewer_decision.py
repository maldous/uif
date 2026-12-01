from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
import errno
import os
import socket
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare import ordinary_reviewer_decision as module
from uif.stokowski_cloudflare.ordinary_evaluator_finalizer import bind_guarded_no_write_finalizer
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import register_guarded_profile
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationReceipt
import test_ordinary_evaluator_finalizer as fixture


class ReviewerAuthorshipTest(unittest.TestCase):
    def setUp(self):
        self.f = fixture.GuardedFinalizerTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.uid = os.geteuid()
        self.profile = self.f.f.profile
        self.custody = self.f.f.custody
        self.request = self.f.req
        self.launch_record = {
            'key': {'role': 'review', 'issue_id': self.request.signal.fence.scope.key.issue_id,
                    'lease_id': self.f.launch.lease_id},
            'slot': 'd' * 64, 'admission_sha256': 'e' * 64, 'request_sha256': 'f' * 64,
            'projection_sha256': '7' * 64, 'policy_sha256': self.profile.role_policy_sha256,
        }
        self.launch = replace(self.f.launch, role_policy_sha256=self.profile.role_policy_sha256,
                              launch_sha256=digest(self.launch_record))
        self.event = {'schema':'uif.ordinary-guarded-stock-decision/1',
                      'request_sha256':self.launch.launch_sha256,
                      'thread_id':self.f.exit.evaluator_session, 'turn_id':'turn-1', 'accepted':True}
        self.manifest = {'workspace_sha256': '7' * 64, 'artifacts': {
            'stdout.jsonl': 'a' * 64, 'stderr.log': 'b' * 64, 'final-message.txt': 'c' * 64,
            'decision-event.json': digest(self.event),
        }}
        self.terminal_record = {'state': 'exited-clean', 'request': self.launch.launch_sha256,
                                'output_sha256': digest(self.manifest), 'exit_code': 0}
        self.stopped = replace(self.f.exit, role_policy_sha256=self.profile.role_policy_sha256,
                               launch_sha256=self.launch.launch_sha256, outputs_sha256=digest(self.manifest),
                               terminal_sha256=digest(self.terminal_record))
        self.proof = module.GuardedProjectionObservation(self.launch, self.stopped, '7' * 64, '7' * 64,
            wire(self.manifest), wire(self.launch_record), wire(self.terminal_record), wire(self.event))
        self.projection = Mock(return_value=self.proof)
        self.binding = '8' * 64
        self.author = module.ReviewerAuthoredDecision(
            self.request.original_id, self.launch.run_id, self.request.evidence_sha256,
            self.stopped.terminal_sha256, self.stopped.outputs_sha256, '7' * 64,
            self.stopped.evaluator_session, True,
        )
        register_guarded_profile(self.custody, wire({
            'schema': 'uif.ordinary-guarded-evaluator/1', **asdict(self.profile),
        }), expected_sha256=self.profile.fingerprint())
        self.reserve, self.lookup, self.finalize = bind_guarded_no_write_finalizer(
            directory=self.custody.directory, evaluator_uid=self.uid, native_uid=self.custody.native_uid,
            reviewer=self.custody.reviewer, profile_sha256=self.profile.fingerprint(),
            resolve_launch=Mock(return_value=self.launch), observe_exit=Mock(return_value=self.stopped),
            observe_decision=lambda launch, stopped: self.observe(launch, stopped))
        self.reserve(self.request)
        self.serve, self.observe = module.bind_enrolled_reviewer_decisions(
            custody=self.custody, profile_sha256=self.profile.fingerprint(),
            binding_sha256=self.binding, control_uid=self.uid+2, resolve_reserved=self.lookup,
            read_projection=self.projection)
        self.leaf = self.custody.directory / (self.request.original_id + '.reviewer-authored-decision')

    def sockets(self):
        try:
            return socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EPERM, errno.EAFNOSUPPORT}:
                self.skipTest('sandbox denies Unix socketpair')
            raise

    def publish(self, decision=None):
        client, server = self.sockets()
        with client, ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(self.serve, server)
            client.settimeout(1)
            client.sendall(module._wire_decision(self.binding, decision or self.author))
            client.shutdown(socket.SHUT_WR)
            task.result(timeout=2)
            return client.recv(50)

    def test_exact_guarded_run_without_independent_author_cannot_accept_then_can(self):
        self.assertIsNone(self.finalize(self.request))
        self.projection.assert_not_called()
        client, server = self.sockets()
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(self.serve, server)
            module.publish_enrolled_reviewer_decision(client, binding_sha256=self.binding,
                reviewer_uid=self.uid, decision=self.author)
            task.result(timeout=2)
        self.assertEqual(self.leaf.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.finalize(self.request),
                         ReviewEvaluationReceipt(self.request, self.launch.run_id, True))

    def test_ledger_launch_requires_decision_bound_to_exact_native_evaluation(self):
        task = {'schema': 'uif-ledger-task/1', 'store_id': 'store', 'row_id': 'one',
                'snapshot_sha256': '1' * 64, 'source_sha256': '2' * 64, 'owner': 'native',
                'epoch': 'epoch', 'original_operation_id': 'operation'}
        workspace_key = 'ledger-' + digest({n: task[n] for n in ('store_id', 'row_id')})
        key = {'task': task, 'workspace_key': workspace_key, 'invocation_id': 'invocation',
               'intent_sha256': '3' * 64, 'lease_id': self.launch.lease_id}
        registered = {**self.launch_record, 'schema': 'uif-role-launch/2', 'role': 'review',
                      'key': key, 'slot': digest({'schema': 'uif-role-slot/2', 'lease_id': self.launch.lease_id})}
        launch = replace(self.launch, launch_sha256=digest(registered))
        event = {**self.event, 'request_sha256': launch.launch_sha256}
        proof = replace(self.proof, launch=launch, launch_record=wire(registered))
        with self.assertRaisesRegex(Hold, 'decision_event'):
            module.read_guarded_review_decision(replace(proof, decision_event=wire(event)))
        event.update(schema='uif.ordinary-guarded-stock-decision/2', evaluation_sha256='0' * 64)
        with self.assertRaisesRegex(Hold, 'decision_event'):
            module.read_guarded_review_decision(replace(proof, decision_event=wire(event)))
        event['evaluation_sha256'] = digest(asdict(self.request))
        self.assertTrue(module.read_guarded_review_decision(replace(proof, decision_event=wire(event)))['accepted'])

    def test_composed_enrolled_role_retains_author_and_publishes_exact_once(self):
        transport = Mock()
        destination = Mock(return_value=None)
        reserve, resolve, author, publish = module.bind_same_role_no_write_evaluator(
            custody=self.custody, profile_sha256=self.profile.fingerprint(),
            binding_sha256=self.binding, control_uid=self.uid+2,
            resolve_launch=Mock(return_value=self.launch), read_projection=self.projection,
            open_reviewer_connection=transport, observe_reviewer_receipt=destination)
        reservation, _ = reserve(self.request)
        self.assertEqual(resolve(self.request.original_id), reservation)
        self.assertIsNone(publish(self.request))
        transport.assert_not_called()
        with self.assertRaises(Hold):
            author(replace(self.author, evaluator_session='wrong-session'))
        author(self.author)
        accepted = ReviewEvaluationReceipt(self.request, self.launch.run_id, True)
        pub = 'uif.stokowski_cloudflare.ordinary_evaluator_finalizer.publish_guarded_evaluator_terminal'
        with patch(pub) as send:
            self.assertIsNone(publish(self.request))
            destination.return_value = accepted
            self.assertEqual(publish(self.request), accepted)
            send.assert_called_once_with(transport.return_value, binding_sha256=self.binding,
                                        reviewer_uid=self.uid, receipt=accepted)

    def test_composed_role_does_not_publish_before_guard_terminal(self):
        self.projection.return_value = None
        transport = Mock()
        _, _, author, publish = module.bind_same_role_no_write_evaluator(
            custody=self.custody, profile_sha256=self.profile.fingerprint(),
            binding_sha256=self.binding, control_uid=self.uid+2,
            resolve_launch=Mock(return_value=self.launch), read_projection=self.projection,
            open_reviewer_connection=transport, observe_reviewer_receipt=Mock())
        self.assertIsNone(publish(self.request))
        with self.assertRaisesRegex(Hold, 'decision_guard'):
            author(self.author)
        transport.assert_not_called()

    def test_alternate_run_manifest_projection_and_evidence_hold(self):
        for name, value in [('run_id', '0' * 64), ('terminal_sha256', '0' * 64),
                            ('output_manifest_sha256', '0' * 64), ('projection_sha256', '0' * 64),
                            ('evaluator_session', 'foreign-session'), ('evidence_sha256', '0' * 64)]:
            with self.subTest(field=name, value=value), self.assertRaises(Hold):
                self.publish(replace(self.author, **{name: value}))
        self.assertFalse(self.leaf.exists())

    def test_independently_observed_projection_must_remain_read_only_and_unchanged(self):
        for proof in (
            replace(self.proof, returned_projection_sha256='0' * 64),
            replace(self.proof, stopped=replace(self.stopped, child_tree_gone=False)),
            replace(self.proof, stopped=replace(self.stopped, no_write_scope_verified=False)),
        ):
            self.projection.return_value = proof
            with self.assertRaisesRegex(Hold, 'decision_guard'):
                self.publish()
        self.assertFalse(self.leaf.exists())

    def test_wrong_manifest_bytes_never_count_as_authoritative(self):
        self.projection.return_value = replace(self.proof, output_manifest=wire({
            **self.manifest, 'artifacts': {**self.manifest['artifacts'], 'final-message.txt': 'f' * 64},
        }))
        with self.assertRaisesRegex(Hold, 'decision_manifest'):
            self.publish()
        self.assertFalse(self.leaf.exists())

    def test_guard_records_are_exact_and_not_chosen_by_the_author(self):
        self.projection.return_value = replace(self.proof, launch_record=wire({
            **self.launch_record, 'projection_sha256': 'f' * 64,
        }))
        with self.assertRaisesRegex(Hold, 'decision_launch_record'):
            self.publish()
        self.projection.return_value = replace(self.proof, terminal_record=wire({
            **self.terminal_record, 'output_sha256': 'f' * 64,
        }))
        with self.assertRaisesRegex(Hold, 'decision_terminal_record'):
            self.publish()
        self.assertFalse(self.leaf.exists())

    def test_event_bound_acceptance_cannot_be_replayed_as_rejection(self):
        negative = replace(self.author, accepted=False)
        with self.assertRaisesRegex(Hold, 'decision_event'):
            self.publish(negative)
        self.assertFalse(self.leaf.exists())

    def test_kernel_peer_failure_precedes_parsing_or_reads(self):
        with patch.object(module, '_connected', side_effect=Hold('peer denied')):
            # Hold the client until the peer check has run.
            pre, endpoint = self.sockets()
            with pre, endpoint, self.assertRaisesRegex(Hold, 'peer denied'):
                self.serve(endpoint)
        self.projection.assert_not_called()
        self.assertFalse(self.leaf.exists())

    def test_local_enrolled_author_does_not_require_another_endpoint(self):
        record, observe = module.bind_enrolled_reviewer_decisions(
            custody=self.custody, profile_sha256=self.profile.fingerprint(),
            binding_sha256=self.binding, control_uid=self.uid+2, resolve_reserved=self.lookup,
            read_projection=self.projection, local_author=True)
        self.assertIsNone(observe(self.launch, self.stopped))
        with patch.object(module.os, 'getuid', return_value=self.custody.native_uid):
            with self.assertRaisesRegex(Hold, 'decision_role'):
                record(self.author)
        self.assertFalse(self.leaf.exists())
        record(self.author)
        self.assertTrue(observe(self.launch, self.stopped).accepted)
