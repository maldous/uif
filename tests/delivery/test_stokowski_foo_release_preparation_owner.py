"""Offline protected preparation checks with synthetic process and review evidence."""
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
import os

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_release_preparation_owner import prepare_foo_install_original, _mapping
import test_stokowski_foo_install_preparation as preparation_fixture

MODULE = 'uif.stokowski_foo_release_preparation_owner.'


class PreparationOwnerTests(TestCase):
    def setUp(self):
        f = self.fixture = preparation_fixture.PreparationTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.root.chmod(0o700)
        self.path = Path('/synthetic/owner-profile')
        self.witness = {'merge_commit': f.prepared.source_commit}
        f.locator = replace(f.locator, canonical_sha256=digest(self.witness))
        f.reseal()
        self.canonical = {'synthetic': 'independently retained merged review'}
        self.row = dict(schema='uif.foo-release-preparation-owner/1',
            owner_unit='release.service', installer_unit='installer.service', native_unit='native.service',
            preparation_root=str(self.root), install_root='/synthetic/install',
            input_root='/synthetic/input', publisher_enrollment_sha256='f'*64,
            locator=asdict(f.locator), canonical_path='/synthetic/canonical',
            canonical_sha256=digest(self.canonical), inputs=_mapping(f.inputs), pins=_mapping(f.pins),
            destination=_mapping(f.destination))
        self.records = {self.path: self.row, Path('/synthetic/canonical'): self.canonical,
                        f.pins.successor_source_path: f.successor_row}
        self.processes = dict(zip(('release.service', 'installer.service', 'native.service'),
            (ControlProcessIdentity(os.getpid(), 'a'*32), f.owner.return_value.process, f.prior.process)))
        self.read = Mock(return_value='synthetic protected continuation')
        for stub in (patch(MODULE+'protected_record', side_effect=lambda path: self.records[path]),
            patch(MODULE+'bind_control_systemd_identity',
                  side_effect=lambda unit: lambda: self.processes[unit]),
            patch(MODULE+'os.getresuid', return_value=(0, 0, 0)),
            patch(MODULE+'bind_protected_probe_original_reader', return_value=self.read),
            patch(MODULE+'_canonical', return_value=self.witness)):
            stub.start()
            self.addCleanup(stub.stop)
        self.target = self.root / ('prepared-' + f.locator.operation + '.json')

    def run_owner(self, check=False):
        return prepare_foo_install_original(profile_path=self.path,
            profile_sha256=digest(self.row), check_only=check)

    def test_exact_consumer_record_create_only_and_reconcile_without_rewriting(self):
        row = self.run_owner()
        self.assertEqual(self.target.read_bytes(), wire(row))
        self.assertEqual(set(row), {'schema', 'operation', 'continuation_sha256', 'inputs', 'pins'})
        before = self.target.stat()
        self.assertEqual(self.run_owner(), row)
        after = self.target.stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
        self.assertEqual(after.st_mode & 0o777, 0o600)
        self.fixture.helper.process.assert_not_called()
        self.fixture.helper.live.assert_not_called()

    def test_check_creates_nothing(self):
        with patch(MODULE+'_publish_private_original') as publish:
            self.run_owner(check=True)
        publish.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_conflict_and_symlink_never_overwrite(self):
        self.target.write_bytes(b'uncertain original')
        self.target.chmod(0o600)
        with self.assertRaises(Hold):
            self.run_owner()
        self.assertEqual(self.target.read_bytes(), b'uncertain original')
        self.target.unlink()
        self.target.symlink_to(self.path)
        with self.assertRaises(OSError):
            self.run_owner()

    def test_review_checkpoint_and_baseline_changes_produce_no_original(self):
        f = self.fixture
        for path in (f.pins.review_path, f.pins.checkpoint_path, f.inputs.baseline):
            old = f.files[path]
            f.files[path] = old + b'changed'
            with self.subTest(path=path), self.assertRaises(Hold):
                self.run_owner()
            self.assertFalse(self.target.exists())
            f.files[path] = old

    def test_canonical_substitution_or_wrong_reviewed_merge_fails(self):
        self.records[Path('/synthetic/canonical')] = {'foreign': True}
        with self.assertRaises(Hold):
            self.run_owner()
        self.records[Path('/synthetic/canonical')] = self.canonical
        self.witness['merge_commit'] = 'f'*40
        self.row['locator']['canonical_sha256'] = digest(self.witness)
        with self.assertRaises(Hold):
            self.run_owner()
        self.assertFalse(self.target.exists())

    def test_independent_process_and_successor_overlay_required(self):
        self.processes['release.service'] = self.processes['installer.service']
        with self.assertRaises(Hold):
            self.run_owner()
        self.processes['release.service'] = ControlProcessIdentity(os.getpid(), 'a'*32)
        self.records[self.fixture.pins.successor_source_path] = {'foreign': True}
        with self.assertRaises(Hold):
            self.run_owner()
        self.assertFalse(self.target.exists())

    def test_path_overlap_and_profile_self_certification_fail(self):
        self.row['preparation_root'] = '/synthetic'
        with self.assertRaises(Hold):
            self.run_owner()
        with self.assertRaises(Hold):
            prepare_foo_install_original(profile_path=self.path, profile_sha256='0'*64)

    def test_changed_continuation_refuses_before_write(self):
        self.read.side_effect = ['original', 'changed']
        with self.assertRaises(Hold):
            self.run_owner()
        self.assertFalse(self.target.exists())

    def test_exact_readback_is_required_after_publication(self):
        with patch(MODULE+'_publish_private_original', side_effect=lambda fd, name, raw, **kw:
                   self.target.write_bytes(b'partial uncertain write')):
            with self.assertRaises(Hold):
                self.run_owner()
        self.assertTrue(self.target.exists())
