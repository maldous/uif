import asyncio
from dataclasses import replace
import errno
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare import ordinary_owner_transport as ports
from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
import test_ordinary_completion_caller as completion_fixture


class OwnerTransportTest(unittest.TestCase):
    release = 'e'*64
    candidate = ports.OrdinaryAdmissionCandidate('UIF', '00000000-0000-4000-8000-000000000078', 'f'*64)

    def test_only_exact_canonical_notification_enters_the_owner_handler(self):
        body = ports._packet(ports._ADMISSION, self.release, self.candidate)
        self.assertEqual(ports._hint(body, ports._ADMISSION, self.release), self.candidate)
        invalid = [body + b' ', body.replace(b'"hint"', b'"operator"'),
                   wire({**decode(body), 'owner_uid': 0}), body.replace(b'"UIF"', b'"/some/path"')]
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(Hold):
                ports._hint(raw, ports._ADMISSION, self.release)
        with self.assertRaises(Hold):
            ports._hint(body, ports._ADMISSION, 'c'*64)
        with self.assertRaises(Hold):
            ports._hint(body, ports._COMPLETION, self.release)

    def test_completion_reassembles_existing_fence_without_accepting_more_inputs(self):
        case = completion_fixture.FixedOrdinaryCompletionTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        current = case.original
        result = OrdinaryCompletionSignal('UIF', current.fence, current.attempt_id, 'a'*64,
            current.grant_sha256, 'c'*64, current.run, current.request()[1])
        body = ports._packet(ports._COMPLETION, self.release, result)
        self.assertEqual(ports._hint(body, ports._COMPLETION, self.release), result)
        for invalid in [replace(result, run=True), replace(result, claim_request_id='../bad')]:
            with self.assertRaises(Hold):
                ports._hint(ports._packet(ports._COMPLETION, self.release, invalid),
                            ports._COMPLETION, self.release)

    def test_batch_envelope_is_ordered_release_bound_and_rejects_duplicate_issues(self):
        another = replace(self.candidate, issue_id='00000000-0000-4000-8000-000000000079')
        hints = (self.candidate, another)
        body = ports._admission_batch(self.release, hints)
        self.assertEqual(ports._batch_hints(body, decode(body), self.release), hints)
        for invalid in ((), (self.candidate, replace(self.candidate, scope_sha256='a' * 64)),
                        (self.candidate,) * (ports.ADMISSION_BATCH_LIMIT + 1)):
            with self.assertRaises(Hold):
                ports._admission_batch(self.release, invalid)
        with self.assertRaises(Hold):
            ports._batch_hints(body, decode(body), 'c' * 64)
        with self.assertRaises(Hold):
            ports._batch_hints(body + b' ', decode(body), self.release)

    def test_batch_port_is_opt_in_and_shares_exact_owner_endpoint(self):
        admission = ports.OwnerEndpoint(Path('/fixture/admit.sock'), 900)
        completion = ports.OwnerEndpoint(Path('/fixture/control.sock'), 900)
        options = dict(admission=admission, completion=completion, release_sha256=self.release)
        single, _ = ports.native_owner_ports(**options)
        self.assertFalse(hasattr(single, 'batch'))
        batch, _ = ports.native_owner_ports(**options, candidate_batch=True)
        with patch.object(ports, '_notify_body') as notify:
            asyncio.run(batch.batch((self.candidate,)))
        notify.assert_called_once_with(admission, ports._admission_batch(self.release, (self.candidate,)), 5)

    def test_independent_review_notice_has_distinct_peer_and_never_replaces_control(self):
        admission = ports.OwnerEndpoint(Path('/fixture/admit.sock'), 900)
        completion = ports.OwnerEndpoint(Path('/fixture/control.sock'), 900)
        reviewer = ports.OwnerEndpoint(Path('/fixture/review.sock'), 901)
        options = dict(admission=admission, completion=completion, release_sha256=self.release)
        with self.assertRaisesRegex(Hold, 'review_independence'):
            ports.native_owner_ports(**options, reviewer=replace(reviewer, uid=900))
        _, send = ports.native_owner_ports(**options, reviewer=reviewer)
        with patch.object(ports, '_notify', side_effect=[OSError('no reply'), None]) as notify:
            with self.assertRaises(OSError):
                send('retained-signal')
        self.assertEqual([c.args for c in notify.call_args_list], [
            (reviewer, self.release, ports._REVIEW, 'retained-signal', 5),
            (completion, self.release, ports._COMPLETION, 'retained-signal', 5),
        ])

    def test_linux_peer_identity_and_release_bound_delivery(self):
        try:
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EPERM):
                self.skipTest('environment disallows AF_UNIX sockets; qualify on the native host')
            raise
        with listener, TemporaryDirectory(dir='/tmp') as tmp:
            path = Path(tmp) / 'a.sock'
            listener.bind(str(path))
            listener.listen(4)
            listener.settimeout(2)
            receipts, errors = [], []

            def run_native(native_uid, target_uid):
                def run_owner():
                    try:
                        conn, _ = listener.accept()
                        ports.owner_ingress(kind=ports._ADMISSION, native_uid=native_uid,
                                            release_sha256=self.release, receive=receipts.append,
                                            timeout=1)(conn)
                    except (OSError, Hold) as exc:
                        errors.append(exc)
                thread = Thread(target=run_owner)
                thread.start()
                try:
                    admit, _ = ports.native_owner_ports(admission=ports.OwnerEndpoint(path, target_uid),
                        completion=ports.OwnerEndpoint(Path(tmp)/'c.sock', target_uid),
                        release_sha256=self.release, timeout=1)
                    return asyncio.run(admit(self.candidate))
                finally:
                    thread.join(3)
                    self.assertFalse(thread.is_alive())

            uid = os.getuid()
            self.assertIsNone(run_native(uid, uid))
            self.assertEqual(receipts, [self.candidate])
            self.assertEqual(errors, [])
            with self.assertRaises((OSError, Hold)):
                run_native(uid + 1, uid)
            self.assertEqual(receipts, [self.candidate])
            self.assertIsInstance(errors[-1], Hold)
            with self.assertRaisesRegex(Hold, 'transport_peer'):
                run_native(uid, uid + 1)
            self.assertEqual(receipts, [self.candidate])

    def test_settlement_wakes_are_release_bound_directional_and_advisory(self):
        try:
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EPERM):
                self.skipTest('environment disallows AF_UNIX sockets; qualify on the native host')
            raise
        case = completion_fixture.FixedOrdinaryCompletionTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        original = case.original
        signal = OrdinaryCompletionSignal('UIF', original.fence, original.attempt_id, 'a' * 64,
            original.grant_sha256, 'c' * 64, original.run, original.request()[1])
        uid = os.getuid()

        with listener, TemporaryDirectory(dir='/tmp') as tmp:
            path = Path(tmp) / 'settlement.sock'
            listener.bind(str(path))
            listener.listen(4)
            listener.settimeout(2)
            received, errors = [], []

            def deliver(*, ingress_kind, ingress_release, sender_kind, sender_release,
                        body=None, endpoint_uid=uid):
                def serve():
                    try:
                        connection, _ = listener.accept()
                        ports.settlement_wake_ingress(kind=ingress_kind, sender_uid=uid,
                            release_sha256=ingress_release, receive=received.append,
                            timeout=1)(connection)
                    except (OSError, Hold) as exc:
                        errors.append(exc)
                thread = Thread(target=serve)
                thread.start()
                try:
                    if body is None:
                        ports.settlement_wake_port(endpoint=ports.OwnerEndpoint(path, endpoint_uid),
                            release_sha256=sender_release, kind=sender_kind, timeout=1)(signal)
                    else:
                        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                            peer.connect(str(path))
                            peer.sendall(body)
                            peer.shutdown(socket.SHUT_WR)
                finally:
                    thread.join(3)
                    self.assertFalse(thread.is_alive())

            # An enrolled reviewer can wake Control; the signal itself is only
            # an advisory locator and invokes no acceptance path.
            deliver(ingress_kind=ports.REVIEWER_DECISION_WAKE, ingress_release=self.release,
                    sender_kind=ports.REVIEWER_DECISION_WAKE, sender_release=self.release)
            self.assertEqual(received, [signal])
            self.assertEqual(errors, [])

            # The listener accepts only its paired sender UID.
            with self.assertRaisesRegex(Hold, 'transport_peer'):
                deliver(ingress_kind=ports.REVIEWER_DECISION_WAKE, ingress_release=self.release,
                        sender_kind=ports.REVIEWER_DECISION_WAKE, sender_release=self.release,
                        endpoint_uid=uid + 1)
            self.assertEqual(received, [signal])
            self.assertIsInstance(errors[-1], Hold)

            # Control's opposite advisory direction is a different exact kind.
            deliver(ingress_kind=ports.CONTROL_OUTCOME_WAKE, ingress_release=self.release,
                    sender_kind=ports.CONTROL_OUTCOME_WAKE, sender_release=self.release)
            self.assertEqual(received, [signal, signal])
            self.assertEqual(len(errors), 1)

            # A reviewer packet is not accepted by the Control-to-Native inlet.
            with self.assertRaises((OSError, Hold)):
                deliver(ingress_kind=ports.CONTROL_OUTCOME_WAKE, ingress_release=self.release,
                        sender_kind=ports.REVIEWER_DECISION_WAKE, sender_release=self.release)
            self.assertEqual(received, [signal, signal])
            self.assertIsInstance(errors[-1], Hold)

            # A sender pinned to another release cannot wake this inlet.
            with self.assertRaises((OSError, Hold)):
                deliver(ingress_kind=ports.REVIEWER_DECISION_WAKE, ingress_release=self.release,
                        sender_kind=ports.REVIEWER_DECISION_WAKE, sender_release='d' * 64)
            self.assertEqual(received, [signal, signal])
            self.assertIsInstance(errors[-1], Hold)

            # Noncanonical data has no effect and no transport acceptance.
            deliver(ingress_kind=ports.REVIEWER_DECISION_WAKE, ingress_release=self.release,
                    sender_kind=ports.REVIEWER_DECISION_WAKE, sender_release=self.release,
                    body=b'{"kind":"ordinary-reviewer-decision-wake"}')
            self.assertEqual(received, [signal, signal])
            self.assertIsInstance(errors[-1], Hold)
