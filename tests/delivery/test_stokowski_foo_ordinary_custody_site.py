import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as N
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_git_custody import NormalGitCustodyOriginal
from uif.stokowski_foo_ordinary_custody_site import EnrolledStockWriter, bind_ordinary_custody_site
from uif.stokowski_foo_publication_owner_site import bind_foo_publication_deployment_readers
from uif.stokowski_github_publisher_runtime import RepositoryMetadataReceipt


class OrdinaryCustodySite(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = root / 'work'
        self.original = NormalGitCustodyOriginal(self.workspace, (1, 2), 'issue', 'a'*64,
                                                  'publish', 'b'*32, 'c'*64, 'd'*64)
        self.enrollment = EnrolledStockWriter('d'*64, 'enrolled.service', 1000, 'e'*64, root)
        self.writer = ControlProcessIdentity(10, '1'*32)
        self.native = ControlProcessIdentity(20, '2'*32)
        self.receipt = AsyncMock(return_value=RepositoryMetadataReceipt(
            self.workspace, 1000, 'f'*64, 1, 2, 3, 4, 'a'*64, True, True, True))
        self.mounted = False
        self.effects = 0
        self.fds = []
        self.options = {'ro'}
        from uif.stokowski_foo_publisher_isolation import PublisherIsolationReadback
        self.isolation = Mock(return_value=PublisherIsolationReadback(42, 43, (1, 3), (1, 4), "a"*64))
        def retain(original, native, *, writer, isolation, assert_current):
            self.assertEqual((original, native, writer), (self.original, self.native, self.writer))
            self.assertEqual(isolation, self.isolation.return_value)
            self.assertTrue(self.mounted)
            assert_current()
            return self.receipt.return_value
        self.retain = Mock(side_effect=retain)
        self.ports = {}
        with patch('uif.stokowski_foo_ordinary_custody_site.build_ordinary_git_custody_receiver',
                   side_effect=self.capture):
            bind_ordinary_custody_site(native_endpoint=N(uid=1000), native_uid=1000, native_gid=1000,
                release_sha256='3'*64, observe_native_process=lambda: self.native,
                read_enrolled_writer=lambda _: self.enrollment,
                namespace_site=N(Refused=ValueError, observe_enrolled_writer=self.view, mounts=lambda p: p,
                                 nearest=self.mount, freeze_handles=self.effect),
                journal_root=root / 'journal', read_repository_receipt=self.receipt, clock=lambda: 1,
                observe_mount_namespace=lambda _: 43, writer_identity_for=lambda _: lambda: self.writer,
                read_publisher_isolation=self.isolation, retain_repository_receipt=self.retain)

    def capture(self, **ports):
        self.ports.update(ports)

    def view(self, workspace, **kwargs):
        self.assertEqual(workspace, self.workspace)
        self.assertEqual(kwargs['writer_build'], 'e'*64)
        self.assertEqual(kwargs['native_pid'], getattr(self, 'expected_native_pid', 20))
        ns, target = os.open('/dev/null', os.O_RDONLY), os.open('/dev/null', os.O_RDONLY)
        self.fds.extend((ns, target))
        return N(pid=10, namespace=42, workspace_device=1, workspace_inode=2,
                 ancestor_mount=11 if self.mounted else 10, target_fd=target, namespace_fd=ns)

    def mount(self, pid, path):
        if pid == 10 and self.mounted:
            return {'id': 11, 'target': path, 'options': self.options}
        return {'id': 10, 'target': '/', 'options': {'rw'}}

    def effect(self, ns, target, directory):
        self.effects += 1
        self.assertEqual(directory, (1, 2))
        os.fstat(ns)
        os.fstat(target)
        self.mounted = True
        return {'readonly': True, 'mount_id': 11, 'device': 1, 'inode': 2}

    async def test_exact_mount_receipt_and_deployment_verifier_are_independent(self):
        self.assertIsNone(await self.ports['observe_transfer'](self.original))
        self.assertEqual(await self.ports['freeze_original'](self.original), self.receipt.return_value)
        self.assertEqual(await self.ports['observe_transfer'](self.original), self.receipt.return_value)
        self.assertEqual(self.effects, 1)
        for fd in set(self.fds):
            with self.assertRaises(OSError):
                os.fstat(fd)

        binding = N(issue_id='issue', scope_sha256='a'*64, repo='owner/repo', run=3, candidate='c'*40)
        proof = N(candidate=N(binding=binding), installation_sha256='3'*64,
                  assignment=N(scope=N(key=N(issue_id='issue')), scope_sha256='a'*64,
                               source=N(repository='owner/repo')))
        formation = dict(issue_id='issue', scope_sha256='a'*64, repository='owner/repo',
                         run=3, candidate='c'*40)
        deployment = dict(installation_sha256='3'*64, source_commit='a'*40)
        probe = dict(source_commit='a'*40, model_calls=0)
        records = {
            'deployment-'+digest(formation)+'.json': dict(schema='uif.foo-publication-deployment-record/1',
                formation=formation, deployment=deployment, probe_sha256=digest(probe)),
            'probe-'+digest(probe)+'.json': probe,
        }
        verifier = AsyncMock(return_value=False)
        with patch('uif.stokowski_cloudflare.remote_authority.protected_record',
                   side_effect=lambda path: records[path.name]):
            read_deployment, read_probe = bind_foo_publication_deployment_readers(
                evidence_root=Path('/enrolled'), verify_live_deployment=verifier)
            with self.assertRaisesRegex(Hold, 'live_deployment'):
                await read_deployment(proof)
            verifier.return_value = True
            self.assertEqual(await read_deployment(proof), deployment)
            self.assertEqual(await read_probe(proof, deployment), probe)
            records['probe-'+digest(probe)+'.json'] = dict(source_commit='b'*40)
            with self.assertRaisesRegex(Hold, 'probe_record_changed'):
                await read_probe(proof, deployment)

    async def test_namespace_mismatch_does_not_adopt_a_repository_receipt(self):
        from dataclasses import replace
        self.isolation.return_value = replace(self.isolation.return_value, publisher_namespace=44)
        with self.assertRaisesRegex(Hold, "publisher_isolation"):
            await self.ports["freeze_original"](self.original)
        self.receipt.assert_not_awaited()
        self.retain.assert_not_called()
        self.assertEqual(self.effects, 1)
        with self.assertRaisesRegex(Hold, "publisher_isolation"):
            await self.ports["freeze_original"](self.original)
        self.assertEqual(self.effects, 1)

    async def test_preexisting_foreign_mount_is_never_adopted_as_fresh(self):
        self.mounted = True
        with self.assertRaises(Hold):
            await self.ports['freeze_original'](self.original)
        self.assertEqual(self.effects, 0)

    async def test_wrong_enrollment_cannot_observe_or_freeze(self):
        self.enrollment = EnrolledStockWriter('7'*64, 'enrolled.service', 1000,
                                              'e'*64, self.workspace.parent)
        with self.assertRaisesRegex(Hold, 'writer_binding'):
            await self.ports['freeze_original'](self.original)
        self.assertEqual(self.effects, 0)

    async def test_unix_peer_runs_custody_then_exact_deployment_readback(self):
        import socket
        from dataclasses import replace
        from test_stokowski_foo_publication_completion import PublicationCompletion
        from uif.handoff_store import decode
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
        from uif.stokowski_foo_normal_git_custody_ingress import custody_locator
        from uif.stokowski_foo_publication_completion import observe_publication_completion

        case = PublicationCompletion()
        case.addCleanup = self.addCleanup
        case.setUp()
        proof = replace(case.proof, workspace=self.workspace, workspace_directory=(1, 2))
        original = proof.candidate.binding
        self.native = ControlProcessIdentity(os.getpid(), '2'*32)
        uid = os.getuid()
        if not uid:
            self.skipTest("fixture requires an unprivileged Unix peer")
        self.receipt.return_value = replace(self.receipt.return_value, publisher_uid=uid)
        broker = AsyncMock(return_value=(proof, case.operation, 'c'*64, 'd'*64))
        with patch('uif.stokowski_foo_normal_git_custody_evidence.bind_root_custody_evidence_reader',
                   return_value=broker):
            receive = bind_ordinary_custody_site(native_endpoint=OwnerEndpoint(Path('/staged/native.sock'), uid),
                native_uid=uid, native_gid=os.getgid() or uid, release_sha256=proof.installation_sha256,
                observe_native_process=lambda: self.native, read_enrolled_writer=lambda _: self.enrollment,
                namespace_site=N(Refused=ValueError, observe_enrolled_writer=self.view,
                    mounts=lambda p: p, nearest=self.mount, freeze_handles=self.effect),
                journal_root=self.workspace.parent/'journal', read_repository_receipt=self.receipt,
                clock=lambda: proof.claim.lease.expires_at - 1, observe_mount_namespace=lambda _: 43,
                writer_identity_for=lambda _: lambda: self.writer)
        packet = custody_locator(release_sha256=proof.installation_sha256, issue_id=original.issue_id,
                                 operation=case.operation)
        self.expected_native_pid = os.getpid()
        server, client = socket.socketpair()
        with server, client, patch('uif.stokowski_foo_normal_git_custody_ingress.os', N(geteuid=lambda: 0)):
            reply = decode(await receive(server, packet), limit=4096)
            self.assertEqual(reply['receipt']['workspace'], str(self.workspace))
            self.assertEqual(decode(await receive(server, packet), limit=4096), reply)
        self.assertEqual(self.effects, 1)

        formation = dict(issue_id=original.issue_id, scope_sha256=original.scope_sha256,
                         repository=original.repo, run=original.run, candidate=original.candidate)
        probe_pin = digest(case.probe)
        records = {
            'deployment-'+digest(formation)+'.json': dict(schema='uif.foo-publication-deployment-record/1',
                formation=formation, deployment=case.deployment, probe_sha256=probe_pin),
            'probe-'+probe_pin+'.json': case.probe,
        }
        live = AsyncMock(side_effect=[True, False])
        with patch('uif.stokowski_cloudflare.remote_authority.protected_record',
                   side_effect=lambda path: records[path.name]):
            read, probe = bind_foo_publication_deployment_readers(
                evidence_root=Path('/enrolled'), verify_live_deployment=live)
            with self.assertRaisesRegex(Hold, 'live_deployment'):
                await observe_publication_completion(proof, read_publication=case.read,
                                                     read_deployment=read, read_probe=probe)
            live.side_effect = None
            live.return_value = True
            completed = await observe_publication_completion(proof, read_publication=case.read,
                                                             read_deployment=read, read_probe=probe)
        self.assertEqual(completed['publication_operation'], case.operation)
        self.assertNotIn('terminal_receipt', completed)
