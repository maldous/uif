import os
from pathlib import Path
import socket
import struct
import subprocess
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_source_transport import bind_foo_native_source_release_ingress
from uif import stokowski_foo_retirement_readback as rb


class RetirementReadback(TestCase):
    def setUp(self):
        self.identity = ControlProcessIdentity(321, 'a' * 32)
        self.selected = Mock(return_value=self.identity)
        self.prior, self.release = Mock(), Mock()
        self.ingress = bind_foo_native_source_release_ingress(installation_sha256='a'*64,
            release_sha256='b'*64, observe_source_owner=self.selected, observe_release=self.release)
        self.issue = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        self.raw = rb._request(os.getpid(), 'a'*64, 'b'*64, 'c'*64, self.issue, 'UIF-1', 'd'*64)
        self.peer = Mock()
        self.peer.getsockopt.return_value = struct.pack('iII', 321, 0, 0)
        self.state = dict(projects=[dict(name='UIF', paused=True,
            counts=dict(tracked_tasks=0, queued=0, gates=0))], counts=dict(gates=0), gates=[],
            pool=dict(global_running=0, projects=[dict(name='UIF', running=0, paused=True)]),
            running=[], retrying=[], queued=[])
        self.observe = self.enterContext(patch.object(rb, '_native_state', return_value=self.state))
        self.uid = self.enterContext(patch.object(os, 'geteuid', return_value=1000))
        self.enterContext(patch.dict(os.environ, {rb.FILE_ENV: '/test/fence', rb.PIN_ENV: 'c'*64}))

    def receive(self, raw):
        return self.ingress(self.peer, raw, decode(raw), self.prior)

    def test_parked_gate_inventory_is_order_independent_and_drift_sensitive(self):
        first = dict(project_name='UIF', issue_id='11111111-1111-1111-1111-111111111111',
                     issue_identifier='UIF-2', gate_state='deferred', run=2)
        second = dict(first, issue_id='22222222-2222-2222-2222-222222222222',
                      issue_identifier='UIF-3', gate_state='delivery-exception')
        self.state['counts']['gates'] = self.state['projects'][0]['counts']['gates'] = 2
        def snapshot(*rows):
            self.state['gates'] = list(rows)
            return digest(rb._paused_holds(self.state, self.issue, 'UIF-1'))
        expected = snapshot(first, second)
        self.assertEqual(expected, snapshot(second, first))
        self.assertNotEqual(expected, snapshot(dict(first, run=3), second))
        self.assertNotEqual(expected, snapshot(dict(first, gate_state='delivery-exception'), second))
        self.assertTrue(self.receive(self.raw))
        self.peer.sendall.assert_called_once_with(rb._reply(self.raw, snapshot(*self.state['gates'])))
        for field, value in [('issue_id', self.issue), ('issue_identifier', 'UIF-1'),
                             ('issue_id', second['issue_id']), ('issue_identifier', 'UIF-3'),
                             ('gate_state', 'unknown'), ('project_name', 'absent'),
                             ('issue_id', ''), ('run', True), ('run', 0), ('extra', 1)]:
            with self.subTest(field=field, value=value), self.assertRaises(Hold):
                snapshot(dict(first, **{field: value}), second)
        with self.assertRaises(Hold):
            snapshot(first)
        self.state['projects'][0]['counts']['gates'] = 1
        with self.assertRaises(Hold):
            snapshot(first, second)

    def test_native_observes_self_and_returns_only_digest(self):
        self.assertIs(self.receive(self.raw), True)
        self.observe.assert_called_once_with(os.getpid())
        holds = digest(dict(projects=['UIF'], settling=[], retries=[]))
        self.peer.sendall.assert_called_once_with(rb._reply(self.raw, holds))
        self.assertEqual(self.selected.call_count, 2)
        self.release.assert_not_called()
        self.prior.assert_not_called()

    def test_scope_or_peer_drift_never_calls_dashboard_or_fallback(self):
        for k, v in dict(native_pid=os.getpid()+1, installation_sha256='1'*64,
                         release_sha256='1'*64, fence_sha256='1'*64, issue_identifier='bad',
                         issue_id='bad', nonce='bad', url='other').items():
            with self.subTest(k=k), self.assertRaises(Hold):
                self.receive(wire(decode(self.raw) | {k: v}))
        with self.assertRaises(Hold):
            self.receive(self.raw + b' ')
        for pid, uid in ((322, 0), (321, 1000)):
            self.peer.getsockopt.return_value = struct.pack('iII', pid, uid, 0)
            with self.assertRaisesRegex(Hold, 'transport_peer'):
                self.receive(self.raw)
        self.observe.assert_not_called()
        self.peer.sendall.assert_not_called()
        self.prior.assert_not_called()

    def test_source_restarted_or_busy_no_receipt(self):
        self.state['pool']['global_running'] = 1
        with self.assertRaisesRegex(Hold, 'reservations'):
            self.receive(self.raw)
        self.state['pool']['global_running'] = 0
        self.state['retrying'] = [dict(issue_id=self.issue)]
        with self.assertRaisesRegex(Hold, 'pending'):
            self.receive(self.raw)
        self.state['retrying'] = []
        self.selected.side_effect = [self.identity, ControlProcessIdentity(321, 'b'*32)]
        with self.assertRaisesRegex(Hold, 'owner_changed'):
            self.receive(self.raw)
        self.peer.sendall.assert_not_called()

    def test_systemd_timeout_holds_without_tearing_down_the_role(self):
        for before in ([], [self.identity]):
            self.selected.side_effect = before + [subprocess.TimeoutExpired('systemctl', 5)]
            with self.assertRaisesRegex(Hold, 'identity_unavailable'):
                self.receive(self.raw)
        self.peer.sendall.assert_not_called()

    def test_unix_client_checks_native_pid_and_request_digest(self):
        self.uid.return_value = 0
        endpoint = rb.OwnerEndpoint(Path('/test/native.sock'), 1000)
        def exchange():
            return rb.read_idle(endpoint=endpoint, native_pid=os.getpid(), installation='a'*64,
                release_sha256='b'*64, fence_sha256='c'*64, issue=self.issue, identifier='UIF-1')

        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.getsockopt.return_value = struct.pack('iII', os.getpid(), 1000, 0)
        with patch.object(socket, 'socket', return_value=sock) as create, patch.object(
                os, 'urandom', return_value=bytes.fromhex('d'*64)):
            sock.recv.side_effect = [rb._reply(self.raw, 'e'*64), b'']
            self.assertEqual(exchange(), 'e'*64)
            create.assert_called_once_with(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.sendall.assert_called_once_with(self.raw)
            sock.recv.side_effect = [rb._reply(b'old', 'e'*64), b'']
            with self.assertRaisesRegex(Hold, 'reply'):
                exchange()
            sock.getsockopt.return_value = struct.pack('iII', os.getpid()+1, 1000, 0)
            with self.assertRaisesRegex(Hold, 'transport_peer'):
                exchange()
            self.assertEqual(sock.sendall.call_count, 2)
