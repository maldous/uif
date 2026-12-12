from contextlib import contextmanager
from dataclasses import asdict, replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import test_stokowski_foo_publication_completion as fixtures
from uif.handoff_store import Hold, decode, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_deployment_evidence_writer import (
    FooVerifiedInstall, bind_foo_deployment_evidence_writer,
)
from uif.stokowski_foo_production_readbacks import FooDeploymentReadback, FooSelectedDestination


class DeploymentEvidenceWriter(TestCase):
    def setUp(self):
        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        self.proof, self.operation = fixture.proof, fixture.operation
        self.canonical = Mock(return_value=fixture.canonical)
        b = self.proof.candidate.binding
        self.scope = dict(issue_id=b.issue_id, scope_sha256=b.scope_sha256, repository=b.repo,
                          run=b.run, candidate=b.candidate)
        self.formation = dict(self.scope, installation_sha256=self.proof.installation_sha256,
                              source_commit='a'*40, release_sha256='4'*64)
        prior, chosen = ControlProcessIdentity(10, '1'*32), ControlProcessIdentity(12, '2'*32)
        self.installed = FooVerifiedInstall(self.formation, prior, chosen, None, '3'*64, '4'*64)
        self.install = Mock(return_value=self.installed)
        self.live = Mock(return_value=(chosen, '3'*64, '4'*64))
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.paths = (base/'selected', base/'receipts', base/'evidence')
        for path in self.paths:
            path.mkdir()
        self.dest = FooSelectedDestination(b.repo, 'native.service', self.paths[0]/'selection.json',
                                           self.paths[1], base/'native.py')
        self.written = []
        self.open_dirs = {}
        @contextmanager
        def protected(path, uid):
            root = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            self.open_dirs[root] = path
            try:
                yield root
            finally:
                del self.open_dirs[root]
                os.close(root)
        def read(fd, name, uid):
            p = self.open_dirs[fd]/name
            return p.read_bytes() if p.exists() else None
        def retained(fd, name, raw, uid):
            p = self.open_dirs[fd]/name
            if p.exists():
                self.assertEqual(p.read_bytes(), raw)
                return False
            p.write_bytes(raw)
            self.written.append(p)
            return True
        def verify(formation):
            self.assertEqual(formation, self.formation)
            record = decode((self.paths[1]/('install-'+digest(formation)+'.json')).read_bytes())
            selected = decode(self.dest.selection_path.read_bytes())
            self.assertEqual(selected['invocation_id'], record['invocation_id'])
            self.assertEqual(selected['argv_sha256'], record['argv_sha256'])
            return FooDeploymentReadback(self.proof.installation_sha256,
                self.formation['release_sha256'], self.formation['source_commit'], digest(record))
        self.verify = Mock(side_effect=verify)
        self.probe = Mock(side_effect=lambda _, deployed:
                          dict(fixture.probe, deployment_sha256=digest(asdict(deployed))))
        module = 'uif.stokowski_foo_deployment_evidence_writer.'
        for name, value in (('_protected_directory',protected),('_read_record_at',read),('_publish_at',retained)):
            patcher = patch(module+name, side_effect=value); patcher.start(); self.addCleanup(patcher.stop)
        patcher = patch(module+'os.getresuid', return_value=(0,0,0)); patcher.start(); self.addCleanup(patcher.stop)
        self.publish = bind_foo_deployment_evidence_writer(destination=self.dest, evidence_root=self.paths[2],
            observe_install=self.install, observe_live=self.live, observe_canonical=self.canonical,
            observe_probe=self.probe, verify_selected=self.verify)

    def test_publishes_probe_before_terminal_evidence_and_reuses_the_same_original(self):
        first = self.publish(self.proof, self.operation)
        self.assertEqual(self.publish(self.proof, self.operation), first)
        self.assertEqual([p.name.split('-',1)[0] for p in self.written],
                         ['install','probe','deployment'])
        self.assertEqual(self.verify.call_count, 2)
        self.assertEqual(decode(self.written[-1].read_bytes())['deployment'], asdict(first))

    def test_refuses_old_process_or_wrong_source_before_writing(self):
        self.install.return_value = replace(self.installed, selected=self.installed.previous)
        with self.assertRaisesRegex(Hold, 'install'):
            self.publish(self.proof, self.operation)
        self.install.return_value = replace(self.installed, formation=dict(self.formation, source_commit='b'*40))
        with self.assertRaisesRegex(Hold, 'completion_deployment'):
            self.publish(self.proof, self.operation)
        self.assertFalse(self.written)
        self.assertFalse(self.dest.selection_path.exists())

    def test_no_terminal_evidence_without_positive_readback(self):
        self.verify.side_effect = None
        self.verify.return_value = None
        with self.assertRaisesRegex(Hold, 'writer_readback'):
            self.publish(self.proof, self.operation)
        self.assertEqual([p.name.split('-',1)[0] for p in self.written], ['install'])
        self.assertEqual(list(self.paths[2].iterdir()), [])


class DeploymentOwnerOriginals(TestCase):
    def test_reads_only_independent_exact_originals(self):
        from uif.stokowski_foo_deployment_owner_originals import bind_foo_deployment_owner_originals
        from uif.stokowski_normal_terminal_completion import continuation_fingerprint

        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        proof, operation = fixture.proof, fixture.operation
        b = proof.candidate.binding
        deploy = FooDeploymentReadback(**fixture.deployment)
        formation = dict(issue_id=b.issue_id, scope_sha256=b.scope_sha256,
                         candidate=b.candidate, repository=b.repo, run=b.run,
                         installation_sha256=deploy.installation_sha256,
                         source_commit=deploy.source_commit, release_sha256=deploy.release_sha256)
        install_root, probe_root = Path('/originals/install'), Path('/originals/probe')
        exact = dict(schema='uif.foo-enrolled-install-original/1', enrollment_sha256='8'*64,
            operation=operation, continuation_sha256=continuation_fingerprint(proof),
            formation=formation, previous={'pid':31,'invocation':'1'*32},
            selected={'pid':32,'invocation':'2'*32}, previous_selection_sha256=None,
            argv_sha256='3'*64, entry_sha256='4'*64)
        probe = dict(schema='uif.foo-enrolled-probe-original/1', enrollment_sha256='9'*64,
            continuation_sha256=continuation_fingerprint(proof),
            deployment_sha256=digest(fixture.deployment), probe=fixture.probe)
        records = {install_root/f'install-{operation}.json':exact,
            probe_root/f'probe-{digest(fixture.deployment)}.json':probe}
        def read(path):
            if path in records:
                return records[path]
            raise FileNotFoundError(path)
        with patch('uif.stokowski_foo_deployment_owner_originals.protected_record', side_effect=read):
            install, observe_probe = bind_foo_deployment_owner_originals(install_root=install_root,
                probe_root=probe_root, install_enrollment_sha256='8'*64,
                probe_enrollment_sha256='9'*64)
            self.assertEqual(install(proof, operation).formation, formation)
            self.assertEqual(observe_probe(proof, deploy), fixture.probe)
            with self.assertRaises(FileNotFoundError):
                install(proof, '0'*32)
            probe['enrollment_sha256'] = '8'*64
            with self.assertRaisesRegex(Hold, 'original_probe'):
                observe_probe(proof, deploy)
            exact['formation'] = dict(formation, candidate='0'*40)
            with self.assertRaisesRegex(Hold, 'original_formation'):
                install(proof, operation)
