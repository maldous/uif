import json
import os
import socket
import unittest
from unittest.mock import AsyncMock

from uif.handoff_store import Hold
from uif.stokowski_trial_recovery_ingress import bind_trial_recovery_ingress
from uif.stokowski_trial_unknown_recovery import OPERATION


class TrialRecoveryIngressTests(unittest.IsolatedAsyncioTestCase):
    async def test_startup_readback_cannot_release_the_original(self):
        read = AsyncMock(return_value=True)
        binding = bind_trial_recovery_ingress(owner_uid=os.getuid(),
                                              release_sha256="a" * 64, read_identity=read)

        async def request(handler, action, operation=OPERATION):
            client, server = socket.socketpair()
            with client, server:
                client.sendall(json.dumps({"operation": operation, "release_sha256": "a" * 64,
                                           "action": action}).encode())
                client.shutdown(socket.SHUT_WR)
                await handler(server)
                return json.loads(client.recv(4096))

        status = await request(binding, "status")
        self.assertTrue(status["identity_matches"])
        self.assertFalse(status["recovery_mounted"])
        self.assertFalse((await request(binding, "recover"))["accepted"])
        read.assert_awaited_once()
        with self.assertRaises(ValueError):
            await request(binding, "status", "wrong-operation")
        denied = bind_trial_recovery_ingress(owner_uid=os.getuid() + 1,
                                             release_sha256="a" * 64, read_identity=read)
        with self.assertRaisesRegex(Hold, "ordinary_owner_transport_peer"):
            await request(denied, "status")

    async def test_unmatched_status_returns_fixed_diagnostic_without_recovery(self):
        recovery = AsyncMock()
        for diagnose, expected in (
            (AsyncMock(return_value="original-owner-missing"), "original-owner-missing"),
            (AsyncMock(return_value="pre-fence-checks-match"), "retained-identity-mismatch"),
            (AsyncMock(side_effect=RuntimeError("private provider payload")), "diagnostic-unavailable"),
        ):
            handler = bind_trial_recovery_ingress(
                owner_uid=os.getuid(), release_sha256="a" * 64,
                read_identity=AsyncMock(return_value=False), recover=recovery, diagnose=diagnose,
            )
            client, server = socket.socketpair()
            with client, server:
                client.sendall(json.dumps({"operation": OPERATION, "release_sha256": "a" * 64,
                                           "action": "status"}).encode())
                client.shutdown(socket.SHUT_WR)
                await handler(server)
                result = json.loads(client.recv(4096))
                self.assertFalse(result["identity_matches"])
                self.assertEqual(result["diagnostic"], expected)
            diagnose.assert_awaited_once()
        recovery.assert_not_awaited()
