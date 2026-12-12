import os
import socket
import unittest
from unittest.mock import Mock, patch

from test_stokowski_normal_terminal_completion import Fixture
from uif.handoff_store import Hold, decode
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_git_custody_evidence import _request, bind_native_custody_evidence


class CustodyEvidence(unittest.TestCase):
    def setUp(self):
        fixture = Fixture()
        fixture.setup(self)
        self.proof = fixture.proof
        self.uid = os.geteuid() or 1000
        self.process = ControlProcessIdentity(42, 'a' * 32)
        self.operation = 'b' * 32
        self.release = 'c' * 64
        self.selected = Mock(return_value=self.process)
        self.observe = Mock(return_value=(self.proof, self.operation, 'd' * 64, 'e' * 64))
        self.receive = bind_native_custody_evidence(native_uid=self.uid, release_sha256=self.release,
            observe_root_process=self.selected, observe=self.observe, prior=Mock(return_value=False))
        self.raw = _request(self.release, self.proof.candidate.binding.issue_id, self.operation)
        self.packet = decode(self.raw, limit=65536)
        self.client, self.server = socket.socketpair()
        self.addCleanup(self.client.close)
        self.addCleanup(self.server.close)
        self.enterContext(patch('uif.stokowski_foo_normal_git_custody_evidence.os.geteuid',
                                return_value=self.uid))

    def test_read_exact_current_original(self):
        with patch('uif.stokowski_foo_normal_git_custody_evidence._credentials', return_value=(42, 0)):
            self.assertTrue(self.receive(self.server, self.raw, self.packet))
        result = decode(self.client.recv(65536), limit=65536)
        self.assertEqual(result['operation'], self.operation)
        self.assertEqual(result['record_sha256'], 'd' * 64)
        self.observe.assert_called_once_with(self.proof.candidate.binding.issue_id, self.operation)

    def test_writer_incarnation_is_carried_only_by_the_authenticated_original(self):
        writer = {"service":"enrolled.service", "uid":1000, "pid":42, "invocation":"a"*32,
                  "account_sha256":"b"*64, "credential_epoch_sha256":"c"*64, "client_build_sha256":"d"*64}
        self.observe.return_value = (*self.observe.return_value, writer)
        with patch('uif.stokowski_foo_normal_git_custody_evidence._credentials', return_value=(42, 0)):
            self.assertTrue(self.receive(self.server, self.raw, self.packet))
        self.assertEqual(decode(self.client.recv(65536), limit=65536)['writer_proof'],writer)
        self.observe.return_value = (*self.observe.return_value[:4], writer|{"uid":0})
        with patch('uif.stokowski_foo_normal_git_custody_evidence._credentials', return_value=(42, 0)):
            with self.assertRaisesRegex(Hold,"writer_proof"):
                self.receive(self.server, self.raw, self.packet)

    def test_different_root_process_and_changed_service_are_refused(self):
        with patch('uif.stokowski_foo_normal_git_custody_evidence._credentials', return_value=(43, 0)):
            with self.assertRaisesRegex(Hold, 'peer'):
                self.receive(self.server, self.raw, self.packet)
        self.observe.assert_not_called()
        self.selected.side_effect = [self.process, ControlProcessIdentity(43, 'b' * 32)]
        with patch('uif.stokowski_foo_normal_git_custody_evidence._credentials', return_value=(42, 0)):
            with self.assertRaisesRegex(Hold, 'original'):
                self.receive(self.server, self.raw, self.packet)


class CustodyNativeObserver(unittest.IsolatedAsyncioTestCase):
    async def test_owner_reads_current_publish_and_authenticates_retained_author(self):
        import asyncio
        from dataclasses import asdict
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from uif.stokowski_foo_normal_git_custody_evidence import bind_native_publication_custody_observer

        f = Fixture()
        f.setup(self)
        proof = f.proof
        b = proof.candidate.binding
        op = 'a' * 32
        issue = SimpleNamespace(id=b.issue_id, identifier=b.issue)
        client = SimpleNamespace(fetch_issue=AsyncMock(return_value=issue))
        owner = SimpleNamespace(project_name='UIF', cfg=SimpleNamespace(tracker=SimpleNamespace(project_slug='uif')),
            _ensure_linear_client=lambda: client, _states_for=lambda _: {
                'publish': SimpleNamespace(publication={'role':'publish'})},
            _delivery_authority=lambda data: data, _publication_comments=AsyncMock())
        record = {'binding':asdict(b),'accepted_review': {'verified':True},
                  'publication_intent': {'binding':asdict(b),'operation':op}}
        pub = SimpleNamespace(scope=lambda _: b.scope_sha256, accepted=Mock(return_value=record),
            tracked_acceptance=Mock(return_value=True), tracked_intent=Mock(return_value=record['publication_intent']))
        from uif.stokowski_native_git_publisher import ProtectedGitPublicationRequest

        async def stock_reader(request):
            self.assertIs(type(request), ProtectedGitPublicationRequest)
            self.assertEqual((request.workspace, request.binding, request.operation), (proof.workspace, b, op))
            await request.assert_current()
            return 'b' * 64

        reader = AsyncMock(side_effect=stock_reader)
        loop = asyncio.get_running_loop()
        with patch('uif.stokowski_normal_delivery_native.current_verified_delivery', return_value=(proof, proof.claim)):
            observe = bind_native_publication_custody_observer(composition=object(), publication=pub,
                owner_for=lambda issue_id: (owner, loop), read_author_original=reader)
            selected = await asyncio.to_thread(observe, issue.id, op)
            self.assertEqual(selected[0], proof)
            self.assertEqual(selected[1], op)
            reader.assert_awaited_once()
            request = reader.await_args.args[0]
            self.assertEqual(request.record_sha256, selected[2])
            with self.assertRaisesRegex(Hold, 'intent'):
                await asyncio.to_thread(observe, issue.id, 'c' * 32)
            async def changed(request):
                await stock_reader(request)
                pub.accepted.return_value = dict(record, accepted_review={"verified": False})
                await request.assert_current()

            reader.side_effect = changed
            with self.assertRaisesRegex(Hold, 'observer_changed'):
                await asyncio.to_thread(observe, issue.id, op)


    async def test_root_composition_reconciles_enrolled_receipt_without_freezing_again(self):
        from pathlib import Path
        from unittest.mock import AsyncMock
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
        from uif.stokowski_github_publisher_runtime import RepositoryMetadataReceipt
        from uif.stokowski_foo_normal_git_custody import build_ordinary_git_custody_receiver

        f = Fixture()
        f.setup(self)
        proof = f.proof
        read = AsyncMock(return_value=(proof, 'a' * 32, 'b' * 64, 'c' * 64))
        receipt = RepositoryMetadataReceipt(proof.workspace, 1000, 'd' * 64, 1, 2, 3, 4, 'e' * 64,
                                            True, True, True)
        observe = AsyncMock(return_value=receipt)
        freeze = AsyncMock()
        endpoint = OwnerEndpoint(Path('/run/native/workspace-read.sock'), 1000)
        with patch('uif.stokowski_foo_normal_git_custody_evidence.bind_root_custody_evidence_reader',
                   return_value=read), patch('uif.stokowski_foo_normal_git_custody_ingress.bind_normal_git_custody_ingress') as ingress:
            build_ordinary_git_custody_receiver(native_uid=1000, native_endpoint=endpoint, release_sha256='f' * 64,
                native_pid=lambda: 42, observe_native_process=lambda: ControlProcessIdentity(42, 'a' * 32),
                observe_transfer=observe, freeze_original=freeze, clock=lambda: proof.claim.lease.expires_at - 1)
        ports = ingress.call_args.kwargs
        request = await ports['read_request'](proof.candidate.binding.issue_id, 'a' * 32)
        self.assertEqual(await ports['transfer'](request), receipt)
        freeze.assert_not_called()
        self.assertEqual(ports['native_pid'](), 42)
