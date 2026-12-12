"""Synthetic owner evidence and peer credentials; no host effects."""
import asyncio
from dataclasses import asdict
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_publication_completion as fixtures
from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_independent_probe_owner import ProbeOriginalLocator, bind_protected_probe_original_reader
from uif.stokowski_normal_terminal_completion import continuation_fingerprint
from uif import stokowski_foo_install_notice as m


class InstallNotice(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        async def inline(fn, *args, **kwargs):
            return fn(*args, **kwargs)
        self.enterContext(patch.object(m.asyncio, "to_thread", inline))
        self.proof = fixture.proof
        self.original = (fixture.proof, fixture.operation, fixture.canonical)
        b = self.proof.candidate.binding
        self.hint = OrdinaryAdmissionCandidate('UIF', b.issue_id, b.scope_sha256)
        self.notice = m.FooInstallNotice(ProbeOriginalLocator(fixture.operation,
            continuation_fingerprint(self.proof)), self.hint)
        self.read = AsyncMock(return_value=self.original)
        self.temp = self.enterContext(TemporaryDirectory())
        self.root = Path(self.temp)
        self.identity = ControlProcessIdentity(os.getpid(), 'a'*32)
        self.enterContext(patch.object(m, 'bind_control_systemd_identity', return_value=lambda: self.identity))
        self.enterContext(patch.object(m.os, 'getresuid', return_value=(0,0,0)))
        import struct
        self.credentials = struct.pack('iII', os.getpid(), 1234, 1234)
        self.server = Mock()
        self.server.getsockopt.return_value = self.credentials
        self.receive = m.bind_install_notice_receiver(input_root=self.root,
            publisher_enrollment_sha256='7'*64, native_uid=1234, native_unit='native.service',
            installer_unit='installer.service', read_owner_original=self.read)

    async def send(self, notice=None):
        return await self.receive(self.server, m._request(notice or self.notice))

    async def test_durable_original_lost_reply_reconciles_and_consumer_reads(self):
        await self.send()  # First response deliberately discarded.
        path = self.root / ('publish-' + self.notice.locator.operation + '.json')
        inode = path.stat().st_ino
        reply = await self.send()
        self.assertEqual(path.stat().st_ino, inode)
        self.assertEqual(decode(reply)['schema'], m.SCHEMA)
        with patch('uif.stokowski_foo_independent_probe_owner.protected_record',
                   side_effect=lambda p: decode(p.read_bytes())):
            reader = bind_protected_probe_original_reader(input_root=self.root,
                publisher_enrollment_sha256='7'*64)
            self.assertEqual(reader(self.notice.locator), self.proof)
        canonical = self.root / ('canonical-' + self.notice.locator.operation + '.json')
        self.assertEqual(set(self.root.iterdir()), {path, canonical})
        self.assertEqual(canonical.read_bytes(), wire(self.original[2]))

    async def test_request_proof_injection_refused_before_owner_read(self):
        row = decode(m._request(self.notice))
        row['proof'] = {'approved': True}
        with self.assertRaisesRegex(Hold, 'shape'):
            await self.receive(self.server, wire(row))
        self.read.assert_not_awaited()

    async def test_wrong_operation_stale_pin_and_unmerged_refused(self):
        for locator in (ProbeOriginalLocator('f'*32, self.notice.locator.continuation_sha256),
                        ProbeOriginalLocator(self.notice.locator.operation, 'f'*64)):
            with self.assertRaises(Hold):
                await self.send(m.FooInstallNotice(locator, self.hint))
        proof, operation, canonical = self.original
        self.read.return_value = proof, operation, {**canonical, 'pr': {**canonical['pr'], 'state': 'OPEN'}}
        with self.assertRaisesRegex(Hold, 'canonical'):
            await self.send()
        self.assertEqual(list(self.root.iterdir()), [])

    async def test_changed_owner_refuses_before_commit(self):
        self.read.side_effect = [self.original, None]
        with self.assertRaisesRegex(Hold, 'changed'):
            await self.send()
        self.assertEqual(list(self.root.iterdir()), [])

    async def test_conflicting_create_only_input_preserved(self):
        await self.send()
        path = self.root / ('publish-' + self.notice.locator.operation + '.json')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.write_bytes(b'original-conflict')

        with self.assertRaisesRegex(Hold, 'original_changed'):
            await self.send()
        self.assertEqual(path.read_bytes(), b'original-conflict')

    async def test_nonroot_installer_refused(self):
        with patch.object(m.os, 'getresuid', return_value=(1234,1234,1234)):
            with self.assertRaisesRegex(Hold, 'installer'):
                await self.send()
        self.read.assert_not_awaited()

    def test_peer_uid_and_pid_enforcement(self):
        import struct
        pid, uid, _ = struct.unpack('iII', self.credentials)
        peer_impl = self._peer_impl
        self.assertEqual(peer_impl(self.server, uid, lambda: self.identity), self.identity)
        with self.assertRaisesRegex(Hold, 'peer'):
            peer_impl(self.server, uid+1, lambda: self.identity)
        with self.assertRaisesRegex(Hold, 'peer'):
            peer_impl(self.server, uid, lambda: ControlProcessIdentity(pid+1, 'b'*32))

    _peer_impl = staticmethod(m._peer)

    async def test_owner_reader_requires_independent_review_and_tracked_intent(self):
        proof, operation, canonical = self.original
        b = proof.candidate.binding
        issue = SimpleNamespace(id=b.issue_id, identifier=b.issue)
        owner = SimpleNamespace(project_name='UIF', cfg=SimpleNamespace(tracker=SimpleNamespace(project_slug='fixture')),
            _ensure_linear_client=lambda: SimpleNamespace(fetch_issue=AsyncMock(return_value=issue)),
            _states_for=lambda _: {'publish': SimpleNamespace(publication={'role':'publish'})},
            _delivery_authority=lambda _: 'fixture', _publication_comments=AsyncMock(return_value=[]))
        accepted = {'binding':asdict(b), 'publication_intent':{'operation':operation}}
        publication = SimpleNamespace(scope=lambda _:b.scope_sha256, accepted=Mock(return_value=accepted),
            tracked_acceptance=Mock(return_value=False), tracked_intent=Mock(return_value=accepted['publication_intent']),
            canonical=Mock(return_value=canonical))
        reader = m.bind_install_notice_owner_reader(composition=object(), publication=publication,
            owner_for=lambda _: (owner, asyncio.get_running_loop()))
        with patch.object(m, 'current_verified_delivery', return_value=(proof, proof.claim)):
            with self.assertRaisesRegex(Hold, 'review_intent'):
                await reader(self.hint)
            publication.canonical.assert_not_called()
            publication.tracked_acceptance.return_value = True
            self.assertEqual(await reader(self.hint), self.original)
            publication.tracked_intent.return_value = {'operation':'f'*32}
            with self.assertRaisesRegex(Hold, 'review_intent'):
                await reader(self.hint)

    async def test_settlement_submits_before_completion_and_keeps_original_on_retry(self):
        from uif import stokowski_foo_publication_settlement as settlement
        real_install = settlement.install_foo_publication_settlement
        events = []
        async def submit(hint, proof):
            self.assertEqual(proof, self.proof)
            events.append('notice')
        def install(*args, **kwargs):
            original = kwargs['observe_completion']
            async def observe(*args):
                self.assertEqual(events, ['notice'])
                events.append('deployment')
                return await original(*args)
            return real_install(*args, **{**kwargs, 'observe_completion':observe,
                                         'submit_install_notice':submit})
        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        with patch.object(settlement, 'install_foo_publication_settlement', install):
            await fixture.test_native_retirement_recovers_exact_release_and_never_uses_linear()
        self.assertEqual(events, ['notice', 'deployment'])

    async def test_native_client_authenticates_installer_and_exact_durable_reply(self):
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
        reply = await self.send()
        peer = Mock()
        peer.__enter__ = Mock(return_value=peer)
        peer.__exit__ = Mock(return_value=False)
        # The Native client's view of the root installer's kernel credentials.
        import struct
        peer.getsockopt.return_value = struct.pack('iII', os.getpid(), 0, 0)
        with patch.object(m.os, 'getresuid', return_value=(1234,1234,1234)), \
             patch.object(m.socket, 'socket', return_value=peer), \
             patch.object(m, '_read_deadline', return_value=reply):
            submit = m.bind_install_notice_client(endpoint=OwnerEndpoint(Path('/fixture/install.sock'), 0),
                native_uid=1234, native_unit='native.service', installer_unit='installer.service',
                read_owner_original=self.read, publisher_enrollment_sha256='7'*64)
            await submit(self.hint, self.proof)
            self.assertEqual(peer.sendall.call_args.args, (m._request(self.notice),))
            peer.getsockopt.return_value = struct.pack('iII', os.getpid(), 1234, 0)
            with self.assertRaisesRegex(Hold, 'peer'):
                await submit(self.hint, self.proof)

    async def test_installer_reads_only_matching_native_original(self):
        config = SimpleNamespace(installation_sha256=self.proof.installation_sha256,
            native_workspace_endpoint=m.OwnerEndpoint(self.root/'workspace.sock', 1234))
        peer = Mock()
        peer.__enter__ = Mock(return_value=peer)
        peer.__exit__ = Mock(return_value=False)
        peer.getsockopt.return_value = self.credentials
        query = m._query(config.installation_sha256, self.hint)
        reader = m.bind_install_original_reader(config=config, native_unit='native.service',
                                               installer_unit='installer.service')
        with patch.object(m.socket, 'socket', return_value=peer), patch.object(
                m, '_read_deadline', return_value=m._reply(query, self.original)) as reply:
            self.assertEqual(await reader(self.hint), self.original)
            peer.sendall.assert_called_once_with(wire(query))
            reply.return_value = wire({**decode(reply.return_value), "request_sha256": "a"*64})
            with self.assertRaisesRegex(Hold, "notice_reply"):
                await reader(self.hint)

    async def test_listener_reads_on_owner_loop_and_rejects_foreign_installation(self):
        loop = asyncio.get_running_loop()
        owner = object()
        config = SimpleNamespace(installation_sha256=self.proof.installation_sha256,
            native_workspace_endpoint=m.OwnerEndpoint(self.root/'workspace.sock', 1234))
        receive = m.bind_install_original_ingress(config=config, native_unit='native.service',
            installer_unit='installer.service', owner_for=lambda _: (owner,loop),
            read_owner_original=self.read)
        query = m._query(config.installation_sha256, self.hint)
        conn = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        conn.__enter__ = Mock(return_value=conn)
        conn.__exit__ = Mock(return_value=False)
        conn.getsockopt.return_value = m.struct.pack('iII', os.getpid(), 0, 0)
        with patch.object(m.os, 'getresuid', return_value=(1234,)*3):
            self.assertFalse(receive(conn, b'{}', {}))
            self.assertTrue(await loop.run_in_executor(None, receive, conn, wire(query), query))
            conn.sendall.assert_called_once_with(m._reply(query, self.original))
            other = dict(query, installation_sha256='f'*64)
            with self.assertRaisesRegex(Hold, "encoding"):
                receive(conn, wire(other), other)
            self.read.assert_awaited_once_with(self.hint)


class KernelPeer(unittest.TestCase):
    def test_real_unix_listener_and_client_pid(self):
        import subprocess
        import sys
        with TemporaryDirectory() as temp, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            path = str(Path(temp)/'notice.sock')
            server.settimeout(5)
            server.bind(path)
            server.listen(1)
            script = ("import socket, sys; s = socket.socket(socket.AF_UNIX); "
                      "s.connect(sys.argv[1]); s.settimeout(5); s.recv(1)")
            with subprocess.Popen([sys.executable, '-I', '-c', script, path]) as client:
                with server.accept()[0] as peer:
                    identity = ControlProcessIdentity(client.pid, 'c'*32)
                    self.assertEqual(m._peer(peer, os.getuid(), lambda: identity), identity)
                    with self.assertRaisesRegex(Hold, 'notice_peer'):
                        m._peer(peer, os.getuid(), lambda: ControlProcessIdentity(os.getpid(), 'd'*32))
                    peer.sendall(b'x')
                self.assertEqual(client.wait(timeout=5), 0)


class NoticeConsumer(unittest.IsolatedAsyncioTestCase):
    async def test_reopen_same_pending_original_without_dispatch_authority(self):
        from contextlib import nullcontext
        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        proof = fixture.proof
        with TemporaryDirectory() as temp:
            root = Path(temp)
            locator = ProbeOriginalLocator(fixture.operation, continuation_fingerprint(proof))
            record = {'schema':'uif.foo-protected-publish-probe-input/1',
                'publisher_enrollment_sha256':'7'*64, **asdict(locator),
                'continuation':m.continuation_document(proof)}
            leaf = root/('publish-'+fixture.operation+'.json')
            leaf.write_bytes(wire(record))
            leaf.chmod(0o600)
            config = SimpleNamespace(native_workspace_endpoint=m.OwnerEndpoint(root/'native', 1234))
            principal = ControlProcessIdentity(os.getpid(), 'b'*32)
            with patch.object(m, 'bind_control_systemd_identity', return_value=lambda:principal), \
                    patch.object(m.os, 'getresuid', return_value=(0,0,0)), \
                    patch('uif.stokowski_foo_process_listener.owner_listener', return_value=nullcontext(None)), \
                    patch('uif.stokowski_foo_independent_probe_owner.protected_record',
                          side_effect=lambda p: decode(p.read_bytes())):
                self.enterContext(patch.object(m.time, 'time', return_value=proof.claim.lease.expires_at - 20))
                for enabled in (False, True):
                    stop = asyncio.Event()
                    called = asyncio.Event()
                    ready = AsyncMock(side_effect=[False, True] if enabled else [False])
                    async def serve(**kwargs):
                        while not ready.await_count:
                            await asyncio.sleep(0)
                        if enabled:
                            await called.wait()
                        stop.set()
                    loop = asyncio.get_running_loop()
                    execute = Mock(side_effect=lambda _: loop.call_soon_threadsafe(called.set))
                    with patch.object(m, 'serve_install_notices', serve):
                        await asyncio.wait_for(m.run_install_notice_owner(config=config,
                            native_unit='native.service', installer_unit='installer.service',
                            endpoint=m.OwnerEndpoint(root/'installer', 0), native_gid=1234,
                            input_root=root, publisher_enrollment_sha256='7'*64,
                            stop=stop, execute=execute, ready=ready), timeout=3)
                    self.assertEqual(ready.await_count, 2 if enabled else 1)
                    ready.assert_awaited_with(locator, proof)
                    if enabled:
                        execute.assert_called_once_with(locator)
                    else:
                        execute.assert_not_called()
                    self.assertEqual(leaf.read_bytes(), wire(record))

    async def test_expired_or_changed_readiness_never_reaches_execution(self):
        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        proof = fixture.proof
        locator = ProbeOriginalLocator(fixture.operation, continuation_fingerprint(proof))
        ready = AsyncMock(return_value=True)
        with patch.object(m.time, 'time', return_value=proof.claim.lease.expires_at):
            self.assertFalse(await m.wait_for_install_readiness(locator, proof, ready=ready,
                source=lambda _: proof, stop=asyncio.Event()))
        with self.assertRaisesRegex(Hold, 'changed'):
            await m.wait_for_install_readiness(locator, proof, ready=ready,
                source=lambda _: None, stop=asyncio.Event())
        ready.assert_not_awaited()
