"""Focused listener survival coverage; no real installer or Foo effects."""
from contextlib import contextmanager
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_isolation_site as site
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint


class InstallerObservationListenerTests(TestCase):
    def test_unknown_refusal_is_redacted(self):
        from uif import stokowski_foo_isolation_site as site
        with self.assertLogs(site._LOG, level='WARNING') as logs:
            site._listener_refusal('native', 'read', site.Hold('secret value'), 0)
        self.assertNotIn('secret', str(logs.output))
        self.assertIn('"code":"held"', str(logs.output))

    def test_assertion_closes_one_request_and_listener_serves_the_next(self):
        root = Path(self.enterContext(TemporaryDirectory()))

        @contextmanager
        def listener(endpoint, _peer_gid):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(str(endpoint.path))
                server.listen(2)
                yield server

        endpoints = {role: OwnerEndpoint(root / (role + '.sock'), 0) for role in site.ROLES}
        calls = []

        def control(_connection, raw):
            calls.append(raw)
            if len(calls) == 1:
                raise AssertionError('verify_permit')
            return b'accepted:' + raw

        handlers = {role: (endpoint, control if role == 'control'
                           else lambda _connection, raw: b'other:' + raw)
                    for role, endpoint in endpoints.items()}

        with patch('uif.stokowski_foo_process_listener.owner_listener', listener), \
             patch.object(site, 'record_diagnostic') as diagnostic, \
             patch.object(site._LOG, 'warning') as warning:
            with site.serve_installer_observations(handlers=handlers, peer_gid=1000) as alive:
                self.assertTrue(alive())
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(2)
                    client.connect(str(endpoints['control'].path))
                    client.sendall(b'bad')
                    client.shutdown(socket.SHUT_WR)
                    self.assertEqual(client.recv(32), b'')
                self.assertTrue(alive())
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(2)
                    client.connect(str(endpoints['control'].path))
                    client.sendall(b'valid')
                    client.shutdown(socket.SHUT_WR)
                    self.assertEqual(client.recv(32), b'accepted:valid')
            diagnostic.assert_called_once()
            self.assertEqual(diagnostic.call_args.args[:4],
                             ('installer', 'held_read', 'hold', 'installer_unresolved'))
            logged = warning.call_args.args[1]
            self.assertIn('"role":"control"', logged)
            self.assertIn('"stage":"read"', logged)
            self.assertIn('"code":"AssertionError"', logged)
