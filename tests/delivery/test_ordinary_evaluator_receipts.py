from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
import errno
import os
import socket
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare import ordinary_evaluator_receipts as receipts
from uif.stokowski_cloudflare import ordinary_review_journal as journal
from uif.stokowski_cloudflare import ordinary_review_worker as worker
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import register_guarded_profile
from uif.stokowski_cloudflare.ordinary_review_worker import (
    ReviewEvaluationReceipt, bind_ordinary_review_worker,
)
import test_ordinary_guarded_evaluator as guard_fixture


class GuardedEvaluatorReceiptsTest(unittest.TestCase):
    def setUp(self):
        self.f = guard_fixture.GuardedEvaluatorTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        # Like the existing review-journal fixture, bypass only ancestor
        # validation of the test's temp root, never UID or file custody checks.
        for module in (receipts, journal, worker):
            fixture_directory = patch.object(
                module, '_directory',
                lambda custody: os.open(custody.directory, os.O_RDONLY | os.O_DIRECTORY),
            )
            fixture_directory.start()
            self.addCleanup(fixture_directory.stop)
        self.pin = self.f.profile.fingerprint()
        register_guarded_profile(self.f.custody, wire({
            'schema': 'uif.ordinary-guarded-evaluator/1', **asdict(self.f.profile),
        }), expected_sha256=self.pin)
        request = self.f.req
        self.req = replace(request, original_id=digest({
            'schema': 'uif.ordinary-review-run/1', 'signal': asdict(request.signal),
        }))
        self.original = self.f.root / (self.req.original_id + '.evaluation-intent')
        self.raw_intent = wire({'schema': 'uif.ordinary-review-evaluation/1',
                                'request': asdict(self.req)})
        self.original.write_bytes(self.raw_intent)
        self.original.chmod(0o600)
        self.binding = '9' * 64
        self.resolve = Mock(return_value=receipts.GuardedEvaluatorReservation(self.req, 'run-1'))
        self.serve, self.observe = self.ports(os.geteuid())
        self.terminal = self.f.root / (self.req.original_id + '.evaluator-terminal')

    def ports(self, uid):
        return receipts.bind_guarded_evaluator_receipts(
            custody=self.f.custody, profile_sha256=self.pin, binding_sha256=self.binding,
            evaluator_uid=uid, resolve_reserved=self.resolve)

    def sockets(self):
        try:
            return socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EPERM, errno.EAFNOSUPPORT}:
                self.skipTest('sandbox denies Unix socketpair')
            raise

    def send_raw(self, value, server=None):
        producer, receiver = self.sockets()
        with producer, ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(server or self.serve, receiver)
            producer.settimeout(1)
            try:
                producer.sendall(value)
                producer.shutdown(socket.SHUT_WR)
            except BrokenPipeError:
                # Credential rejection may close before the first byte.
                result.result(timeout=2)
                raise
            result.result(timeout=2)
            return producer.recv(30)

    def test_exact_authenticated_affirmative_is_retained_and_recovered_once(self):
        self.assertIsNone(self.observe(self.req))
        self.resolve.assert_not_called()
        receipt = ReviewEvaluationReceipt(self.req, 'run-1', True)
        producer, receiver = self.sockets()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.serve, receiver)
            receipts.publish_guarded_evaluator_terminal(
                producer, binding_sha256=self.binding, reviewer_uid=os.geteuid(), receipt=receipt)
            future.result(timeout=2)
        initial = self.terminal.stat()
        self.assertEqual(self.observe(self.req), receipt)
        self.assertEqual(initial.st_mode & 0o777, 0o600)
        self.assertEqual(self.send_raw(receipts._packet(self.binding, self.req, 'run-1', True)),
                         b'{"retained":true}')
        self.assertEqual(self.terminal.stat().st_ino, initial.st_ino)
        with self.assertRaisesRegex(Hold, 'authority_original_handoff_bytes_changed'):
            self.send_raw(receipts._packet(self.binding, self.req, 'run-1', False))
        self.assertEqual(self.observe(self.req), receipt)

    def test_hold_on_mismatches_or_missing_reservation_keeps_original(self):
        for binding, req, run_id in [
            ('8' * 64, self.req, 'run-1'),
            (self.binding, replace(self.req, evidence_sha256='0' * 64), 'run-1'),
            (self.binding, self.req, 'different-run'),
        ]:
            with self.subTest(binding=binding, original=req.original_id, run=run_id):
                with self.assertRaisesRegex(Hold, 'ordinary_evaluator_receipt_mismatch'):
                    self.send_raw(receipts._packet(binding, req, run_id, True))
                self.assertFalse(self.terminal.exists())
        self.original.unlink()
        self.assertIsNone(self.observe(self.req))
        with self.assertRaisesRegex(Hold, 'ordinary_evaluator_receipt_unreserved'):
            self.send_raw(receipts._packet(self.binding, self.req, 'run-1', True))
        self.assertFalse(self.terminal.exists())

    def test_wrong_kernel_peer_does_not_resolve_or_persist(self):
        if os.geteuid() + 2 >= 2**32 - 1:
            self.skipTest('cannot represent a distinct test UID')
        server, _ = self.ports(os.geteuid() + 2)
        with self.assertRaisesRegex(Hold, 'ordinary_owner_transport_peer'):
            self.send_raw(receipts._packet(self.binding, self.req, 'run-1', True), server)
        self.resolve.assert_not_called()
        self.assertFalse(self.terminal.exists())

    def test_explicit_negative_remains_negative_and_unverified_route_holds(self):
        self.send_raw(receipts._packet(self.binding, self.req, 'run-1', False))
        self.assertEqual(self.observe(self.req), ReviewEvaluationReceipt(self.req, 'run-1', False))
        self.resolve.return_value = None
        with self.assertRaisesRegex(Hold, 'ordinary_evaluator_receipt_request'):
            self.observe(self.req)

    def test_native_peer_cannot_be_configured_as_evaluator(self):
        with self.assertRaisesRegex(Hold, 'ordinary_evaluator_receipt_binding'):
            self.ports(self.f.custody.native_uid)

    def test_existing_worker_recovers_delayed_terminal_without_relaunch(self):
        self.original.unlink()
        submit = Mock(side_effect=OSError('lost evaluator reply'))
        review = bind_ordinary_review_worker(
            custody=self.f.custody, evaluator_profile_sha256=self.pin,
            resolve_current=Mock(return_value=self.f.case.current),
            submit_evaluation=submit, observe_evaluation=self.observe)
        self.assertIsNone(review(self.f.case.signal))
        self.assertEqual(submit.call_args.args[0], self.req)
        self.send_raw(receipts._packet(self.binding, self.req, 'run-1', True))
        self.assertEqual(review(self.f.case.signal), self.f.case.approval)
        self.assertEqual(review(self.f.case.signal), self.f.case.approval)
        submit.assert_called_once()
