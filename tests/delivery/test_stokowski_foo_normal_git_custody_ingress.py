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
        self.native_pid = lambda: os.getpid()
        self.receiver = bind_normal_git_custody_ingress(native_uid=self.actual_uid, native_pid=lambda: self.native_pid(),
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
        foreign_peer = bind_normal_git_custody_ingress(native_uid=self.actual_uid + 1, native_pid=os.getpid,
            release_sha256=self.pin, read_request=self.read, transfer=self.transfer)
        with self.assertRaises(Hold):
            await foreign_peer(self.connection, self.raw)
        spoofed = wire({**decode(self.raw, limit=4096), 'workspace': '/foreign'})
        with self.assertRaises(Hold):
            await self.receiver(self.connection, spoofed)
        self.read.assert_not_called()

    async def test_same_uid_other_process_or_service_replacement_is_refused(self):
        self.native_pid = lambda: os.getpid() + 1
        with self.assertRaisesRegex(Hold, 'foo_git_custody_native_peer'):
            await self.receiver(self.connection, self.raw)
        self.read.assert_not_called()

        async def changed(*args):
            self.native_pid = lambda: os.getpid() + 1
            return self.request

        self.native_pid = os.getpid
        self.read.side_effect = changed
        with self.assertRaisesRegex(Hold, 'foo_git_custody_native_peer'):
            await self.receiver(self.connection, self.raw)
        self.transfer.assert_not_called()

    async def test_reader_cannot_substitute_different_operation(self):
        self.read.return_value = replace(self.request, operation='d' * 32)
        with self.assertRaises(Hold):
            await self.receiver(self.connection, self.raw)
        self.transfer.assert_not_called()


class CustodyClient(unittest.IsolatedAsyncioTestCase):
    async def run_exchange(self, *, substitute):
        import asyncio
        from tempfile import TemporaryDirectory
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _read_deadline
        from uif.stokowski_foo_normal_git_custody_ingress import bind_normal_git_custody_client

        uid = os.geteuid()
        if uid == 0:
            self.skipTest('client fixture requires non-root Native role')
        actual = self.enterContext(TemporaryDirectory())
        endpoint = OwnerEndpoint(Path(actual) / 'custody.sock', 0)
        listener = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        listener.bind(str(endpoint.path))
        listener.listen(1)
        listener.settimeout(5)
        binding = GitPublicationBinding('UIF-1', str(UUID(int=1)), 'independent-review', 1,
            '1' * 64, '2' * 40, 'topic', 'maldous/uif', 'develop', 'git', '3' * 32, '4' * 40, '5' * 64)
        request = ProtectedGitPublicationRequest(Path('/workspace/UIF-1'),
            binding, '2' * 32, '6' * 64, 'observation', AsyncMock())
        expected = RepositoryMetadataReceipt(request.workspace, uid, '1' * 64, 1, 2, 3, 4,
            '2' * 64, True, True, True)
        receipt = {**vars(expected), 'workspace': str(request.workspace)}

        def serve():
            connection, _ = listener.accept()
            with connection:
                raw = _read_deadline(connection, 5)
                read = decode(raw, limit=4096)
                self.assertEqual(read['issue_id'], binding.issue_id)
                self.assertEqual(read['operation'], request.operation)
                connection.sendall(wire({'schema': read['schema'],
                    'request_sha256': 'f' * 64 if substitute else sha256(raw).hexdigest(),
                    'receipt': receipt}))

        loop = asyncio.get_running_loop()
        ready = loop.run_in_executor(None, serve)
        target = 'uif.stokowski_foo_normal_git_custody_ingress'
        self.enterContext(patch(target + '._socket_custody', return_value=(1, 2)))
        self.enterContext(patch(target + '._active_receiver'))
        transfer = bind_normal_git_custody_client(endpoint=endpoint, native_uid=uid, native_gid=uid,
            socket_unit='custody.socket', service_unit='custody.service', release_sha256='3' * 64)
        with patch(target + '._manager_socket') as peer:
            if substitute:
                with self.assertRaisesRegex(Hold, 'foo_git_custody_client_original'):
                    await transfer(request)
            else:
                self.assertEqual(await transfer(request), expected)
                self.assertEqual(request.assert_current.await_count, 2)
            self.assertEqual(peer.call_args.args[1], 'custody.socket')
        await ready

    async def test_client_round_trip_over_real_socket(self):
        await self.run_exchange(substitute=False)

    async def test_wrong_original_reply_is_rejected(self):
        await self.run_exchange(substitute=True)


class SocketActivation(unittest.IsolatedAsyncioTestCase):
    async def test_absent_systemd_activation_is_refused_before_socket_access(self):
        from unittest.mock import patch
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
        from uif.stokowski_foo_normal_git_custody_ingress import run_normal_git_custody

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(Hold, 'foo_git_custody_service_activation'):
                await run_normal_git_custody(endpoint=OwnerEndpoint(Path('/unused'), 0),
                    native_gid=1000, receive=AsyncMock())

    async def test_serial_listener_checks_path_and_finishes_existing_exchange(self):
        import asyncio
        from tempfile import TemporaryDirectory
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
        from uif.stokowski_foo_normal_git_custody_ingress import serve_normal_git_custody

        directory = Path(self.enterContext(TemporaryDirectory()))
        endpoint = OwnerEndpoint(directory / 'custody.sock', 0)
        listener = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        listener.bind(str(endpoint.path))
        listener.listen(2)
        stop = asyncio.Event()

        async def receive(connection, raw):
            self.assertEqual(raw, b'exact-original')
            stop.set()
            return b'original-receipt'

        def client():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                peer.settimeout(3)
                peer.connect(str(endpoint.path))
                peer.sendall(b'exact-original')
                peer.shutdown(socket.SHUT_WR)
                return peer.recv(4096)

        with patch('uif.stokowski_foo_normal_git_custody_ingress.os.getresuid', return_value=(0, 0, 0)):
            with self.assertRaisesRegex(Hold, 'foo_git_custody_service_listener'):
                await serve_normal_git_custody(listener=listener,
                    endpoint=OwnerEndpoint(directory / 'other.sock', 0), stop=stop, receive=receive)
            serve = asyncio.create_task(serve_normal_git_custody(listener=listener, endpoint=endpoint,
                stop=stop, receive=receive))
            self.assertEqual(await asyncio.to_thread(client), b'original-receipt')
            await asyncio.wait_for(serve, timeout=3)
        self.assertTrue(endpoint.path.exists())


class ManagerCustody(unittest.TestCase):
    def test_root_process_other_than_systemd_cannot_substitute_listener(self):
        from struct import pack
        from unittest.mock import Mock
        from uif.stokowski_foo_normal_git_custody_ingress import _manager_socket

        connection = Mock()
        connection.getsockopt.return_value = pack('iII', 42, 0, 0)
        with self.assertRaisesRegex(Hold, 'manager_peer'):
            _manager_socket(connection, 'custody.socket')
