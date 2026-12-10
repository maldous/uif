from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
import socket
import threading
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import ClaimFence, Lease, Scope, SourcePin
from uif.handoff_store import Hold, decode, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare import author_terminal_transport as transport
from uif.stokowski_cloudflare.author_only_completion import ObservedAuthorTerminal
from uif.stokowski_cloudflare.shared_admission import NativeClaim


class AuthorTerminalTransportTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.endpoint = Path(tmp.name) / "author.sock"
        key = LinearKey("670a0a00-5534-469a-86d8-ed1077cd0000",
                        "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0",
                        "00000000-0000-4000-8000-000000000042")
        fence = ClaimFence(Scope("1447590493", key),
                           SourcePin("maldous/uif", "develop", "a" * 40, "b" * 40, "c" * 40),
                           "native", 4, 1, "lease", "authority", "a" * 64, "b" * 64)
        self.claim = NativeClaim("UIF", "opaque-attempt", Lease(fence, int(time()) + 120))
        self.release = "a" * 64
        self.original = "b" * 64
        self.proof = ObservedAuthorTerminal(self.claim, "c" * 64, "d" * 64, self.original, "e" * 64)

    def run_socket(self, handler):
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(self.endpoint))
        listener.listen(1)
        listener.settimeout(3)
        self.errors = []

        def server():
            try:
                with listener:
                    connection, _ = listener.accept()
                    handler(connection)
            except Exception as exc:
                self.errors.append(exc)

        thread = threading.Thread(target=server, name="author-test-socket")
        thread.start()
        self.addCleanup(thread.join, 4)

    def test_canonical_control_observation_round_trip(self):
        observe = Mock(return_value=self.proof)
        # Run a real socket; mock only test host account identities/pid probes.
        def uid():
            return 1000 if threading.current_thread().name == "author-test-socket" else 983
        ingress = transport.bind_native_author_observation_ingress(
            endpoint=self.endpoint, caller_uid=983, caller_pid=lambda: 17,
            release_sha256=self.release, observe=observe)
        read = transport.bind_native_author_observation_client(
            endpoint=self.endpoint, caller_uid=983, native_pid=lambda: 17, release_sha256=self.release)
        with patch.object(transport.os, "getuid", side_effect=uid), patch.object(
                transport.os, "geteuid", side_effect=uid), patch.object(transport, "_peer", return_value=17):
            self.run_socket(ingress)
            self.assertEqual(read(self.claim.attempt_id, self.original), self.proof)
        observe.assert_called_once_with(self.claim.attempt_id, self.original)
        self.assertFalse(self.errors)

    async def test_native_waits_for_control_then_checks_exact_fence(self):
        expected = {"completion": {"fence": asdict(self.claim.lease.fence), "accepted": True,
                                   "receipt_sha256": "f" * 64}}
        def control(connection):
            with connection:
                raw = transport._read_deadline(connection, 3)
                request = decode(raw)
                self.assertEqual(request["attempt_id"], self.claim.attempt_id)
                self.assertEqual(request["original_sha256"], self.original)
                connection.sendall(wire({"schema": request["schema"], "request_sha256": sha256(raw).hexdigest(),
                                         "result": expected}))
        read = transport.bind_native_author_completion_reader(
            endpoint=self.endpoint, control_pid=lambda: 17, release_sha256=self.release)
        with patch.object(transport.os, "getuid", return_value=1000), patch.object(
                transport.os, "geteuid", return_value=1000), patch.object(transport, "_peer", return_value=17):
            self.run_socket(control)
            observed = await read(self.claim, self.original)
        self.assertEqual(observed.completion.fence, self.claim.lease.fence)
        self.assertEqual(observed.retained_original_sha256, self.original)
        self.assertFalse(self.errors)

    async def test_completion_for_another_fence_is_not_accepted(self):
        response = {"completion": {"fence": {"generation": 2}, "accepted": True, "receipt_sha256": "f" * 64}}
        with patch.object(transport, "_client", return_value=lambda *_: response):
            read = transport.bind_native_author_completion_reader(
                endpoint=self.endpoint, control_pid=lambda: 17, release_sha256=self.release)
            with self.assertRaisesRegex(Hold, "completion_reply"):
                await read(self.claim, self.original)

    def test_wrong_pid_or_wrong_role_fails_socket_peer(self):
        fake = Mock()
        fake.getsockopt.return_value = transport.struct.pack("iII", 17, 983, 983)
        with self.assertRaisesRegex(Hold, "socket_peer"):
            transport._peer(fake, 983, lambda: 18)
        with self.assertRaisesRegex(Hold, "socket_peer"):
            transport._peer(fake, 1000, lambda: 17)
