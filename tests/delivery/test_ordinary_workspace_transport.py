from pathlib import Path
import socket
import unittest
from unittest.mock import MagicMock, Mock, patch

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
             patch.object(read, '_read_deadline', return_value=packet):
            self.server(conn)
        peer.assert_called_once_with(conn, 0)
        self.assertEqual(conn.sendall.call_count, 1)
        return conn.sendall.call_args.args[0]

    def egress(self, raw):
        with patch.object(read.os, 'geteuid', return_value=0), \
             patch.object(read.socket, 'socket') as sock, \
             patch.object(read, '_peer_equals') as peer, \
             patch.object(read, '_read_deadline', return_value=raw):
            result = self.client(self.hint, self.reviewed)
        peer.assert_called_once_with(sock.return_value.__enter__.return_value, 1000)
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
