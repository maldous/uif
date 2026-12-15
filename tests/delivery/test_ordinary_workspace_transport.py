import errno
import json
from pathlib import Path
from hashlib import sha256
import socket
import unittest
from unittest.mock import MagicMock, Mock, call, patch

import test_ordinary_admission_evidence as fixture
from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare import ordinary_workspace_transport as read
from uif.stokowski_cloudflare.ordinary_admission_evidence import OrdinaryAdmissionEvidence
from uif.stokowski_cloudflare.ordinary_admission_reconcile import WorkspaceAbsent


class WorkspaceTransportTest(unittest.TestCase):
    def setUp(self):
        fx = fixture.OrdinaryAdmissionEvidenceTest()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        self.hint = fx.hint
        self.reviewed = OrdinaryAdmissionEvidence(**fx.ports).workspace(fx.hint)
        self.pin = self.reviewed.approved_workspace_sha256
        self.raw = {'workspace': decode(fx.receipt.workspace),
                    'workspace_receipt_sha256': fx.receipt.workspace_receipt_sha256}
        self.release = 'f' * 64
        self.request = read._request(self.release, self.hint, self.pin)
        self.resolve = Mock(return_value=self.reviewed)
        self.observe = Mock(return_value=self.raw)
        self.server = read.bind_native_workspace_read_ingress(native_uid=1000, control_uid=0,
            release_sha256=self.release, resolve_reviewed=self.resolve, observe_native=self.observe)
        self.client = read.bind_native_workspace_read_client(endpoint=read.OwnerEndpoint(
            Path('/fixture/native-observe.sock'), 1000), control_uid=0, release_sha256=self.release)

    def ingress(self, packet, *, uid=1000, peer_ok=True):
        conn = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with patch.object(read.os, 'geteuid', return_value=uid), \
             patch.object(read, '_peer_equals', side_effect=None if peer_ok else Hold('peer')) as peer, \
             patch.object(read, '_read_server_request', return_value=packet):
            self.server(conn)
        peer.assert_called_once_with(conn, 0)
        self.assertEqual(conn.sendall.call_count, 1)
        return conn.sendall.call_args.args[0]

    def egress(self, raw):
        with patch.object(read.os, 'geteuid', return_value=0), \
             patch.object(read.socket, 'socket') as sock, \
             patch.object(read, '_connect_enrolled'), \
             patch.object(read, '_read_client_reply', return_value=raw):
            result = self.client(self.hint, self.reviewed)
        return result

    def test_retained_native_receipt_returns_under_exact_request(self):
        self.assertEqual(self.egress(self.ingress(self.request)), self.raw)
        self.observe.assert_called_once_with(self.hint, expected_workspace_sha256=self.pin)

    def test_missing_reply_is_not_typed_absence(self):
        self.observe.return_value = None
        self.assertIsNone(self.egress(self.ingress(self.request)))
        self.observe.return_value = WorkspaceAbsent(self.hint, self.pin)
        self.assertEqual(self.egress(self.ingress(self.request)), self.observe.return_value)
        with self.assertRaises(Hold):
            self.egress(b'')

    def test_wrong_pin_or_peer_refused_before_native_observation(self):
        with self.assertRaisesRegex(Hold, 'scope'):
            self.ingress(read._request(self.release, self.hint, '9'*64))
        with self.assertRaisesRegex(Hold, 'peer'):
            self.ingress(self.request, peer_ok=False)
        self.observe.assert_not_called()

    def test_reply_for_other_request_or_tampered_receipt_refused(self):
        valid = self.ingress(self.request)
        body = decode(valid)
        with self.assertRaisesRegex(Hold, 'scope'):
            self.egress(wire({**body, 'request_sha256': 'a'*64}))
        body['receipt']['workspace']['inode'] += 1
        with self.assertRaisesRegex(Hold, 'receipt'):
            self.egress(wire(body))

    def test_client_records_request_digest_and_distinguishes_eof_from_invalid_json(self):
        with patch.object(read, 'record_diagnostic') as diagnostic:
            with self.assertRaisesRegex(Hold, 'ordinary_workspace_transport_eof'):
                self.egress(b'')
            args, kwargs = diagnostic.call_args
            self.assertEqual(args[:4], ('ordinary', 'handoff', 'eof', 'workspace_eof'))
            self.assertEqual(kwargs['operation'], sha256(self.request).hexdigest())
        with patch.object(read, 'record_diagnostic') as diagnostic:
            with self.assertRaisesRegex(Hold, 'invalid_json'):
                self.egress(b'{')
            self.assertIn(call('ordinary', 'handoff', 'invalid_response', 'workspace_invalid_json',
                               unittest.mock.ANY, operation=sha256(self.request).hexdigest()), diagnostic.call_args_list)

    def test_server_records_exact_request_and_resolve_read_refusals(self):
        self.resolve.side_effect = Hold('resolve')
        with patch.object(read, 'record_diagnostic') as diagnostic:
            with self.assertRaisesRegex(Hold, 'resolve'):
                self.ingress(self.request)
            self.assertIn(call('ordinary', 'handoff', 'hold', 'workspace_resolve_refused',
                               unittest.mock.ANY, operation=sha256(self.request).hexdigest()), diagnostic.call_args_list)
        self.resolve.side_effect = None
        self.observe.side_effect = Hold('read')
        with patch.object(read, 'record_diagnostic') as diagnostic:
            with self.assertRaisesRegex(Hold, 'read'):
                self.ingress(self.request)
            self.assertIn(call('ordinary', 'handoff', 'hold', 'workspace_read_refused',
                               unittest.mock.ANY, operation=sha256(self.request).hexdigest()), diagnostic.call_args_list)

    def test_client_idle_timeout_reauthenticates_one_inflight_request(self):
        class DelayedSocket:
            def __init__(self):
                self.responses = iter((socket.timeout, socket.timeout, b'{"kind"', b':"absent"}', b''))
                self.timeouts = []
            def settimeout(self, value):
                self.timeouts.append(value)
            def recv(self, _):
                response = next(self.responses)
                if response is socket.timeout:
                    raise socket.timeout()
                return response

        sock = DelayedSocket()
        with patch.object(read, '_peer_equals') as peer:
            self.assertEqual(read._read_client_reply(sock, timeout=5, peer_uid=1000), b'{"kind":"absent"}')
        self.assertEqual(peer.call_count, 2)
        self.assertEqual(sock.timeouts, [5, 5, 5, 5, 5])
        server_sock = DelayedSocket()
        with patch.object(read, '_peer_equals') as peer:
            self.assertEqual(read._read_server_request(server_sock, timeout=5, peer_uid=0),
                             b'{"kind":"absent"}')
        self.assertEqual(peer.call_count, 2)
        with patch.object(read, '_peer_equals', side_effect=Hold('ordinary_owner_transport_peer')):
            with self.assertRaisesRegex(Hold, 'peer'):
                read._read_client_reply(DelayedSocket(), timeout=5, peer_uid=1000)

    def test_client_connect_is_blocking_and_liveness_starts_after_one_send(self):
        connection = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        connection.__enter__.return_value = connection
        connection.connect_ex.return_value = 0
        with patch.object(read.os, 'geteuid', return_value=0), \
             patch.object(read.socket, 'socket', return_value=connection), \
             patch.object(read, '_peer_equals'), \
             patch.object(read, '_read_client_reply', return_value=read._response(
                 self.request, self.hint, self.pin, self.raw)) as reply:
            self.assertEqual(self.client(self.hint, self.reviewed), self.raw)
        self.assertEqual(connection.method_calls[:2], [call.setblocking(False), call.connect_ex('/fixture/native-observe.sock')])
        self.assertEqual(connection.settimeout.call_args_list, [call(None)])
        connection.sendall.assert_called_once_with(self.request)
        reply.assert_called_once_with(connection, timeout=5, peer_uid=1000)

    def test_backlogged_connect_is_typed_unavailable_before_any_send(self):
        connection = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        connection.__enter__.return_value = connection
        connection.connect_ex.return_value = errno.EAGAIN
        with patch.object(read.os, 'geteuid', return_value=0), \
             patch.object(read.socket, 'socket', return_value=connection), \
             patch.object(read, '_peer_equals'):
            with self.assertLogs('uif.native.observation', level='INFO') as logs:
                with self.assertRaisesRegex(Hold, 'connect_pending'):
                    self.client(self.hint, self.reviewed)
        event, = [json.loads(item.getMessage()) for item in logs.records]
        self.assertEqual((event['outcome'], event['reason'], event['operation']),
                         ('unavailable', 'workspace_connect_pending', sha256(self.request).hexdigest()))
        self.assertEqual(connection.setblocking.call_args_list, [call(False), call(True)])
        connection.sendall.assert_not_called()

    def test_routed_failure_is_left_to_the_concrete_route_without_duplicate(self):
        route = Mock(side_effect=Hold('routed_refusal'))
        server = read.bind_native_workspace_read_ingress(
            native_uid=1000, control_uid=0, release_sha256=self.release,
            resolve_reviewed=self.resolve, observe_native=self.observe, evidence_ingress=route)
        conn = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with patch.object(read.os, 'geteuid', return_value=1000), \
             patch.object(read, '_peer_equals'), \
             patch.object(read, '_read_server_request', return_value=self.request), \
             patch.object(read, 'record_diagnostic') as diagnostic:
            with self.assertRaisesRegex(Hold, 'routed_refusal'):
                server(conn)
        route.assert_called_once_with(conn, self.request, decode(self.request))
        diagnostic.assert_not_called()
