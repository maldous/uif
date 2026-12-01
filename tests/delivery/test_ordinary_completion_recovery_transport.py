from pathlib import Path
import socket
import unittest
from unittest.mock import MagicMock, Mock, patch

from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare import ordinary_completion_recovery_transport as transport
from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_completion_recovery import CompletionRecoveryPage
from uif.stokowski_cloudflare.ordinary_review_evidence import ProtectedOrdinaryResult
import test_ordinary_completion_caller as fixture


class RecoveryTransportTest(unittest.TestCase):
    def setUp(self):
        case = fixture.FixedOrdinaryCompletionTest()
        case.setUp()
        self.addCleanup(case.doCleanups)
        orig = case.original
        self.signal = OrdinaryCompletionSignal('UIF', orig.fence, orig.attempt_id, 'a'*64,
            orig.grant_sha256, 'c'*64, orig.run, orig.request()[1])
        self.release = 'e'*64
        self.page = CompletionRecoveryPage((self.signal,), 'next', 1)
        self.read = Mock(return_value=self.page)
        self.server = transport.bind_native_completion_page_ingress(native_uid=1000, owner_uid=883,
            release_sha256=self.release, read_native=self.read)
        self.client = transport.bind_native_completion_page_client(endpoint=OwnerEndpoint(
            Path('/fixture/recovery.sock'),1000), owner_uid=883, release_sha256=self.release)

    def response(self, request, *, wrong_peer=False):
        conn = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with patch.object(transport.os,'geteuid',return_value=1000), \
             patch.object(transport,'_read_deadline',return_value=request), \
             patch.object(transport,'_peer_equals',side_effect=Hold('peer') if wrong_peer else None) as peer:
            self.server(conn)
        peer.assert_called_once_with(conn, 883)
        return conn.sendall.call_args.args[0]

    def read_response(self, response):
        with patch.object(transport.os,'geteuid',return_value=883), \
             patch.object(transport,'_read_deadline',return_value=response), \
             patch.object(transport.socket,'socket') as connect, patch.object(transport,'_peer_equals') as peer:
            result = self.client(4, 'cursor')
        peer.assert_called_once_with(connect.return_value.__enter__.return_value,1000)
        return result

    def test_exact_page_keeps_held_rows_and_cursor(self):
        request = transport._request(self.release, 4, 'cursor')
        self.assertEqual(self.read_response(self.response(request)), self.page)
        self.read.assert_called_once_with(4, 'cursor')

    def test_foreign_release_or_peer_does_not_read_native_store(self):
        request = transport._request(self.release, 4, 'cursor')
        with self.assertRaisesRegex(Hold,'peer'):
            self.response(request, wrong_peer=True)
        with self.assertRaisesRegex(Hold,'request'):
            self.response(transport._request('0'*64, 4, 'cursor'))
        self.read.assert_not_called()

    def test_altered_response_or_returned_cursor_are_not_accepted(self):
        request = transport._request(self.release, 4, 'cursor')
        reply = decode(self.response(request))
        with self.assertRaisesRegex(Hold, 'reply'):
            self.read_response(wire({**reply,'request_sha256':'0'*64}))
        with self.assertRaisesRegex(Hold, 'cursor'):
            self.read_response(wire({**reply,'next_cursor':'cursor'}))

    def test_exact_result_read_uses_the_same_enrolled_native_inlet(self):
        result = ProtectedOrdinaryResult(self.signal, 'f'*64, b'retained intent', b'retained result',
                                         'Independent review input', None, 'suppressed')
        read_result = Mock(return_value=result)
        self.server = transport.bind_native_completion_page_ingress(native_uid=1000, owner_uid=883,
            release_sha256=self.release, read_native=self.read, read_result=read_result)
        request = transport._result_request(self.release, self.signal)
        response = self.response(request)
        client = transport.bind_native_completion_result_client(
            endpoint=OwnerEndpoint(Path('/fixture/recovery.sock'), 1000),
            owner_uid=883, release_sha256=self.release)
        with (patch.object(transport.os, 'geteuid', return_value=883),
              patch.object(transport, '_read_deadline', return_value=response),
              patch.object(transport.socket, 'socket'), patch.object(transport, '_peer_equals')):
            self.assertEqual(client(self.signal), result)
        read_result.assert_called_once_with(self.signal)
        self.read.assert_not_called()
        with self.assertRaisesRegex(Hold, 'ordinary_owner_transport_request'):
            self.response(transport._result_request('0'*64, self.signal))
        read_result.assert_called_once_with(self.signal)

    def test_guard_result_inlet_has_no_completion_page_protocol(self):
        result = ProtectedOrdinaryResult(self.signal, 'f'*64, b'retained intent', b'retained result',
                                         'Independent review input', None, 'suppressed')
        read_result = Mock(return_value=result)
        server = transport.bind_native_completion_result_ingress(
            native_uid=1000, owner_uid=879, release_sha256=self.release, read_result=read_result)
        request = transport._result_request(self.release, self.signal)
        conn = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with (patch.object(transport.os, 'geteuid', return_value=1000),
              patch.object(transport, '_read_deadline', return_value=request),
              patch.object(transport, '_peer_equals') as peer):
            server(conn)
        peer.assert_called_once_with(conn, 879)
        response = conn.sendall.call_args.args[0]
        client = transport.bind_native_completion_result_client(
            endpoint=OwnerEndpoint(Path('/fixture/guard-source.sock'), 1000),
            owner_uid=879, release_sha256=self.release)
        with (patch.object(transport.os, 'geteuid', return_value=879),
              patch.object(transport, '_read_deadline', return_value=response),
              patch.object(transport.socket, 'socket'), patch.object(transport, '_peer_equals')):
            self.assertEqual(client(self.signal), result)
        read_result.assert_called_once_with(self.signal)

        page_conn = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with (patch.object(transport.os, 'geteuid', return_value=1000),
              patch.object(transport, '_read_deadline', return_value=transport._request(self.release, 1, None)),
              patch.object(transport, '_peer_equals')):
            with self.assertRaisesRegex(Hold, 'ordinary_completion_result_request'):
                server(page_conn)
        read_result.assert_called_once_with(self.signal)
