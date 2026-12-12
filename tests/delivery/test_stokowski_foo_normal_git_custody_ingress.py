from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import socket
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID

from uif.handoff_store import Hold, decode, wire
from uif.stokowski_foo_normal_git_custody_ingress import bind_normal_git_custody_ingress, custody_locator
from uif.stokowski_github_publisher_runtime import RepositoryMetadataReceipt
from uif.stokowski_native_git_publisher import GitPublicationBinding, ProtectedGitPublicationRequest


class CustodyReceiver(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.issue, self.operation, self.pin = str(UUID(int=1)), '2' * 32, '3' * 64
        binding = GitPublicationBinding('UIF-1', self.issue, 'independent-review', 1,
            '1' * 64, '2' * 40, 'topic', 'maldous/uif', 'develop', 'git', '3' * 32, '4' * 40, '5' * 64)
        self.request = ProtectedGitPublicationRequest(Path('/workspace/UIF-1'),
            binding, self.operation, '6' * 64, 'observation', None)
        self.read = AsyncMock(return_value=self.request)
        self.transfer = AsyncMock(return_value=RepositoryMetadataReceipt(self.request.workspace,
            1000, '1' * 64, 1, 2, 3, 4, '2' * 64, True, True, True))
        self.actual_uid = os.getuid()
        if self.actual_uid == 0:
            self.skipTest('Unix peer fixture requires a non-root test process')
        self.receiver = bind_normal_git_custody_ingress(native_uid=self.actual_uid,
            release_sha256=self.pin, read_request=self.read, transfer=self.transfer)
        self.peer, self.connection = socket.socketpair()
        self.addCleanup(self.peer.close)
        self.addCleanup(self.connection.close)
        self.enterContext(patch('uif.stokowski_foo_normal_git_custody_ingress.os.geteuid', return_value=0))
        self.raw = custody_locator(release_sha256=self.pin, issue_id=self.issue, operation=self.operation)

    async def test_exact_locator_and_peer_get_correlated_original(self):
        result = decode(await self.receiver(self.connection, self.raw), limit=4096)
        self.assertEqual(result['request_sha256'], sha256(self.raw).hexdigest())
        self.read.assert_awaited_once_with(self.issue, self.operation)
        self.transfer.assert_awaited_once_with(self.request)

    async def test_wrong_peer_and_request_supplied_workspace_are_rejected(self):
        foreign_peer = bind_normal_git_custody_ingress(native_uid=self.actual_uid + 1,
            release_sha256=self.pin, read_request=self.read, transfer=self.transfer)
        with self.assertRaises(Hold):
            await foreign_peer(self.connection, self.raw)
        spoofed = wire({**decode(self.raw, limit=4096), 'workspace': '/foreign'})
        with self.assertRaises(Hold):
            await self.receiver(self.connection, spoofed)
        self.read.assert_not_called()

    async def test_reader_cannot_substitute_different_operation(self):
        self.read.return_value = replace(self.request, operation='d' * 32)
        with self.assertRaises(Hold):
            await self.receiver(self.connection, self.raw)
        self.transfer.assert_not_called()
