"""Real temporary file staging with simulated root custody; no privileged work."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest, wire

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('prepare_coupled', ROOT / 'tools/delivery/prepare_foo_coupled_stage.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class PrepareCoupledStageTests(TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.chowns, self.acls = {}, {}
        self.enrollment = dict(schema='uif.foo-coupled-stage-enrollment/1',
            stage_parent='/protected/stages', installation_sha256='1'*64,
            operation_sha256='2'*64, held_intent_sha256='3'*64, manifest_sha256='')
        self.stage = Path('/protected/stages') / ('2'*64)
        self.actual = self.temp / ('2'*64)
        self.payloads = {}
        self.manifest = dict(schema='uif.foo-isolation-coupled-artifacts/1',
            installation_sha256='1'*64, operation_sha256='2'*64, held_intent_sha256='3'*64,
            custody_sha256='4'*64, directions={}, members={})
        custody = dict(uid=0, gid=777, mode=0o640, acl='02000000')
        target = '/live/native/launch.py'
        row = dict(role='native', kind='code')
        for direction in ('predecessor', 'forward', 'inverse'):
            raw = b'# actual supplied image ' + direction.encode()
            pin = sha256(raw).hexdigest()
            name = 'payloads/' + direction + '/' + sha256(target.encode()).hexdigest() + '-' + pin
            self.payloads[name] = dict(raw=raw, custody=deepcopy(custody))
            row[direction] = dict(artifact=dict(path=str(self.stage / name), sha256=pin), custody=deepcopy(custody))
        self.manifest['members'][target] = row
        self.enterContext(patch.object(M.os, 'getresuid', return_value=(0,0,0)))
        self.enterContext(patch.object(M, '_read', side_effect=lambda path,pin: wire(self.enrollment)))
        self.enterContext(patch.object(M, '_open_parent', side_effect=lambda path: os.open(self.temp, os.O_RDONLY | os.O_DIRECTORY)))
        def directory(fd):
            if not stat.S_ISDIR(os.fstat(fd).st_mode) or os.fstat(fd).st_mode & 0o022:
                raise Hold('foo_coupled_stage_directory')
        self.enterContext(patch.object(M, '_directory', side_effect=directory))
        def chown(fd, uid, gid):
            self.chowns[os.fstat(fd).st_ino] = (uid,gid)
        self.enterContext(patch.object(M.os, 'fchown', side_effect=chown))
        self.enterContext(patch.object(M, '_set_acl', side_effect=lambda fd,value: self.acls.__setitem__(os.fstat(fd).st_ino, value)))
        def custody_fd(fd):
            info = os.fstat(fd)
            uid,gid = self.chowns.get(info.st_ino, (1000,1000))
            return dict(uid=uid,gid=gid,mode=stat.S_IMODE(info.st_mode),acl=self.acls.get(info.st_ino))
        self.enterContext(patch.object(M, '_custody', side_effect=custody_fd))

    def prepare(self, **overrides):
        pin = digest(self.manifest)
        self.enrollment['manifest_sha256'] = pin
        args = dict(enrollment_path=Path('/protected/enrollment.json'), enrollment_sha256=digest(self.enrollment),
                    payloads=self.payloads, manifest=self.manifest, manifest_sha256=pin)
        args.update(overrides)
        return M.prepare(**args)

    def test_create_and_verify_existing_preserve_all_images_and_exact_custody(self):
        result = self.prepare()
        self.assertEqual(result['status'], 'prepared')
        self.assertEqual(result['payload_count'], 3)
        for name, image in self.payloads.items():
            path = self.actual / name
            self.assertEqual(path.read_bytes(), image['raw'])
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), image['custody']['mode'])
            self.assertEqual(self.chowns[path.stat().st_ino], (0,777))
            self.assertEqual(self.acls[path.stat().st_ino], image['custody']['acl'])
        snapshot = {str(path): (path.stat().st_ino, path.stat().st_mtime_ns)
                    for path in self.actual.rglob('*')}
        with patch.object(M, '_put', side_effect=AssertionError('Existing stage is verify-only')):
            self.assertEqual(self.prepare()['status'], 'verified-existing')
            self.assertEqual(self.prepare(check=True)['status'], 'verified-existing')
        self.assertEqual(snapshot, {str(path):(path.stat().st_ino,path.stat().st_mtime_ns)
                                    for path in self.actual.rglob('*')})
        self.assertEqual((self.actual/'manifest.json').read_bytes(), wire(self.manifest))

    def test_actual_assembler_output_stages_all_eleven_role_images(self):
        from tests.delivery import test_assemble_foo_coupled_images as fixtures
        fixture = fixtures.CoupledImagesTests()
        fixture.setUp()
        self.stage = Path('/protected/stages') / fixture.intent.operation_sha256
        self.actual = self.temp / fixture.intent.operation_sha256
        self.payloads, self.manifest = fixture.assemble(artifact_root=self.stage)
        for key in ('installation_sha256', 'operation_sha256', 'held_intent_sha256'):
            self.enrollment[key] = self.manifest[key]
        result = self.prepare()
        self.assertEqual(result['payload_count'], len(self.payloads))
        self.assertGreater(result['payload_count'], 100)
        self.assertEqual(self.prepare(check=True)['status'], 'verified-existing')

    def test_check_mode_missing_stage_has_no_writes(self):
        with patch.object(M.os, 'mkdir', side_effect=AssertionError('Check mode cannot mkdir')), \
             patch.object(M, '_put', side_effect=AssertionError('Check mode cannot write')):
            self.assertEqual(self.prepare(check=True)['status'], 'not-prepared')
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_interrupted_original_is_never_completed_on_reconciliation(self):
        real_put = M._put
        count = 0
        def interrupted(*args):
            nonlocal count
            count += 1
            if count == 2:
                raise TimeoutError('simulated interruption after original')
            return real_put(*args)
        with patch.object(M, '_put', side_effect=interrupted):
            with self.assertRaises(TimeoutError):
                self.prepare()
        self.assertTrue((self.actual/'original.json').exists())
        with patch.object(M, '_put', side_effect=AssertionError('Never resume partial writes')):
            with self.assertRaises((Hold, FileNotFoundError)):
                self.prepare()
        self.assertFalse((self.actual/'manifest.json').exists())

    def test_changed_bytes_custody_unknown_file_and_original_refused(self):
        self.prepare()
        name = next(iter(self.payloads))
        path = self.actual / name
        original = path.read_bytes()
        path.write_bytes(b'changed')
        with self.assertRaisesRegex(Hold, 'custody|changed'):
            self.prepare()
        path.write_bytes(original)
        path.chmod(0o600)
        with self.assertRaisesRegex(Hold, 'custody'):
            self.prepare()
        path.chmod(0o640)
        self.acls[path.stat().st_ino] = None
        with self.assertRaisesRegex(Hold, 'custody'):
            self.prepare()
        self.acls[path.stat().st_ino] = '02000000'
        extra = self.actual/'unexpected'
        extra.write_bytes(b'unknown')
        with self.assertRaisesRegex(Hold, 'inventory'):
            self.prepare()
        extra.unlink()
        (self.actual/'original.json').chmod(0o600)
        (self.actual/'original.json').write_bytes(b'wrong original')
        with self.assertRaisesRegex(Hold, 'custody|changed'):
            self.prepare()

    def test_scope_payload_hash_path_escape_and_unreferenced_payload_rejected_before_writes(self):
        original_manifest = deepcopy(self.manifest)
        row = next(iter(self.manifest['members'].values()))
        row['forward']['artifact']['path'] = '/live/native/launch.py'
        with self.assertRaisesRegex(Hold, 'artifact_path'):
            self.prepare()
        self.manifest = original_manifest
        name = next(iter(self.payloads))
        self.payloads[name]['raw'] += b'changed'
        with self.assertRaisesRegex(Hold, 'payload'):
            self.prepare()
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_receiver_reference_remains_in_place_unread_and_uncopied(self):
        target = '/etc/authority/receiver.json'
        image = dict(artifact=dict(path=target, sha256='8'*64),
                     custody=dict(uid=0,gid=0,mode=0o600,acl=None))
        self.manifest['members'][target] = dict(role='authority',kind='configuration',
            predecessor=deepcopy(image),forward=deepcopy(image),inverse=deepcopy(image))
        self.assertEqual(self.prepare()['payload_count'], 3)
        self.assertFalse((self.actual/'receiver.json').exists())

    def test_symlink_and_hardlink_reconciliation_do_not_follow_or_mutate(self):
        self.prepare()
        name = next(iter(self.payloads))
        path = self.actual/name
        sibling = path.with_name('retained')
        path.rename(sibling)
        path.symlink_to(sibling.name)
        with self.assertRaises((Hold, OSError)):
            self.prepare()
        path.unlink()
        sibling.rename(path)
        alias = self.temp/'outside-hardlink'
        os.link(path,alias)
        with self.assertRaisesRegex(Hold,'custody'):
            self.prepare()
        self.assertTrue(alias.exists())

    def test_root_required_even_for_check_mode(self):
        with patch.object(M.os,'getresuid',return_value=(1000,1000,1000)):
            with self.assertRaisesRegex(Hold,'root'):
                self.prepare(check=True)
