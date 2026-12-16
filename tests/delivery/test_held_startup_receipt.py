"""Event-driven held-startup ACK regression coverage.

These tests use an in-memory AF_UNIX-shaped peer.  They assert the client
reconciles the one protected request on the same connection; they never open
an endpoint or call an installer.
"""
import os
from pathlib import Path
import socket
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_held_startup as startup
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


class _Peer:
    family = socket.AF_UNIX
    type = socket.SOCK_STREAM
    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []
        self.connects = []
        self.timeouts = []
        self.closed = False
    def __enter__(self): return self
    def __exit__(self, *_): self.closed = True
    def settimeout(self, value): self.timeouts.append(value)
    def connect(self, path): self.connects.append(path)
    def sendall(self, raw):
        self.sent.append(raw)
        packet = startup.decode(raw, limit=4096)
        self.responses = [wire(dict(schema="uif.foo-held-startup-read/1",
            request_sha256=digest(packet),failed_sha256="f"*64,retrying_sha256="r"*64))
            if item == "ACK" else item for item in self.responses]
    def shutdown(self, how): self.shutdown_how = how
    def recv(self, _size):
        item = self.responses.pop(0)
        if isinstance(item, BaseException): raise item
        return item


class HeldStartupReceiptTests(TestCase):
    def setUp(self):
        self.installer = ControlProcessIdentity(os.getpid() + 1, "a" * 32)
        self.native = ControlProcessIdentity(os.getpid(), "b" * 32)
        self.changed = ControlProcessIdentity(os.getpid() + 2, "c" * 32)
        self.record = dict(socket="/offline/held.sock",native_uid=1000,operation_sha256="o"*64,
            failed_sha256="f"*64,retrying_sha256="r"*64)
        self.profile = {"profile":"unchanged"}
        self.path = Path("/offline/profile.json")

    def _call(self, peer, identities):
        with patch.object(startup.socket, "socket", return_value=peer), \
             patch.object(startup, "_peer_equals", return_value=None), \
             patch.object(startup, "protected_record", return_value=self.profile), \
             patch.object(startup.os, "getuid", return_value=1000), \
             patch.object(startup.os, "geteuid", return_value=1000):
            return startup._confirm_startup(self.record, identities, "c"*64, self.path, self.profile)

    def test_late_ack_refreshes_same_authenticated_connection_without_resend(self):
        # The protected stream framing includes EOF after the exact ACK; EOF
        # before all expected bytes is covered by the separate refusal test.
        peer = _Peer([socket.timeout(), socket.timeout(), "ACK", b""])
        calls = []
        def identities():
            calls.append(True)
            return self.installer, self.native
        self.assertIsNone(self._call(peer, identities))
        self.assertEqual(len(peer.sent), 1)
        self.assertEqual(peer.connects, [self.record["socket"]])
        self.assertGreaterEqual(len(calls), 3)  # initial + each timeout refresh
        self.assertTrue(peer.closed)

    def test_eof_refuses_the_original_without_reconnect_or_resend(self):
        peer = _Peer([b""])
        with self.assertRaisesRegex(Hold, "eof"):
            self._call(peer, lambda: (self.installer, self.native))
        self.assertEqual(len(peer.sent), 1)
        self.assertEqual(len(peer.connects), 1)

    def test_refresh_identity_change_refuses_without_reconnect_or_resend(self):
        peer = _Peer([socket.timeout(), "ACK"])
        calls = [(self.installer, self.native), (self.changed, self.native)]
        def identities(): return calls.pop(0)
        with self.assertRaises(Hold):
            self._call(peer, identities)
        self.assertEqual(len(peer.sent), 1)
        self.assertEqual(len(peer.connects), 1)

    def test_trailing_ack_bytes_refuse_without_another_request(self):
        peer = _Peer(["ACK", b"extra", b""])
        with self.assertRaisesRegex(Hold, "unverified"):
            self._call(peer, lambda: (self.installer, self.native))
        self.assertEqual(len(peer.sent), 1)
        self.assertEqual(len(peer.connects), 1)
