import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from uif.stokowski_cloudflare.assess_observer_lifecycle import _serve


class AssessObserverLifecycleTests(TestCase):
    def test_binds_serves_and_unlinks_exact_runtime_socket(self):
        with TemporaryDirectory() as tmp:
            endpoint = Path(tmp) / 'reader.sock'

            def handle(conn):
                self.assertEqual(conn.recv(1), b'a')
                conn.sendall(b'b')

            with _serve(endpoint, handle, 0o600):
                self.assertEqual(endpoint.stat().st_mode & 0o777, 0o600)
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                    peer.settimeout(2)
                    peer.connect(str(endpoint))
                    peer.sendall(b'a')
                    self.assertEqual(peer.recv(1), b'b')
                with self.assertRaises(OSError):
                    with _serve(endpoint, handle, 0o600):
                        self.fail('occupied socket was replaced')
                self.assertTrue(endpoint.exists())
            self.assertFalse(endpoint.exists())
