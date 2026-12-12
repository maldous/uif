from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif.effect_authority import Scope, SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_assignment_writer import _grant_key
from uif.stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_standing_intake import _record_path
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif import stokowski_foo_retirement_custody as custody


class RetirementCustody(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = FooNormalOwnerConfiguration('a'*64, 'b'*64, self.root / 'workspace',
            self.root / 'heads', self.root / 'plans', self.root / 'stages', self.root / 'admissions',
            self.root / 'publisher', OwnerEndpoint(self.root / 'publisher.sock', 0),
            OwnerEndpoint(self.root / 'control.sock', 987), OwnerEndpoint(self.root / 'native.sock', 988),
            'control.service')
        self.control = dict(installation_sha256=self.config.installation_sha256,
            release_binding_sha256=self.config.release_sha256, coordinator_epoch=4, control_uid=987,
            workspace_roots={'UIF': str(self.config.workspace_root)}, decision_root=self.root / 'decisions',
            writer_journal_root=self.root / 'writer', completion_root=self.root / 'completion')
        self.native = dict(journal_root=self.root / 'native', source_records=self.root / 'source-records')
        self.assignments = self.root / 'legacy-assignments'
        self.enterContext(patch.object(custody, 'PROVISIONING_ROOT', self.assignments))
        for directory in (self.config.workspace_root, self.config.admission_leaves,
                          self.config.publisher_journal, self.control['decision_root'],
                          self.control['writer_journal_root'], self.control['completion_root'],
                          *self.native.values()):
            directory.mkdir(mode=0o700)
        key = LinearKey('670a0a00-5534-469a-86d8-ed1077cd0000', 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0',
                        '00000000-0000-4000-8000-000000000042')
        self.hint = OrdinaryAdmissionCandidate('UIF', key.issue_id, 'e'*64)
        self.grant = FirstOrdinaryGrant('prior-request', Scope('1447590493', key),
            SourcePin('maldous/uif', 'develop', 'a'*40, 'a'*40, 'b'*40), 'native-session',
            'prior-attempt', 'c'*64, 2000, 'd'*64, 4096)
        successor = replace(self.grant, request_id='next-request', attempt_id='next-attempt', valid_until=3000)
        self.inputs = dict(config=self.config, hint=self.hint, control=self.control, native=self.native,
                           issue_identifier='UIF-42', grants=(self.grant, successor))

        real_directory, uid = custody._directory, os.geteuid()
        self.enterContext(patch.object(custody, '_directory',
            side_effect=lambda path, _, **opts: real_directory(path, (uid,), **opts)))

    def pin(self):
        return digest(custody._retirement_custody_inventory(**self.inputs))

    def verify(self, pin):
        return custody.verify_retirement_custody(**self.inputs, inventory_sha256=pin)

    def test_reviewed_unrelated_inventory_is_preserved_and_supersession_holds(self):
        directory = self.control['completion_root'] / ('a'*64)
        directory.mkdir(mode=0o700)
        record = directory / 'historical.original'
        raw = wire({'identifier': 'UIF-420', 'outcome': 'committed'})
        record.write_bytes(raw)
        record.chmod(0o600)
        pin = self.pin()
        self.assertTrue(self.verify(pin))
        self.assertEqual(record.read_bytes(), raw)
        record.write_bytes(raw + b'\n')
        with self.assertRaisesRegex(Hold, 'foo_retirement_custody_inventory_pin'):
            self.verify(pin)

    def test_known_reservations_hold_even_if_empty(self):
        pin = self.pin()
        roots = self.control
        grant = self.inputs['grants'][1]
        self.assignments.mkdir(mode=0o700)
        targets = (roots['decision_root'] / ('normal-delivery-' + self.hint.issue_id),
            roots['decision_root'] / ('author-grant-' + digest({'installation': self.config.installation_sha256,
                                                                  'body': grant.body()})),
            roots['writer_journal_root'] / _grant_key(self.grant),
            _record_path(roots['writer_journal_root'], self.hint, self.config.installation_sha256),
            self.config.workspace_root / 'UIF-42', self.config.admission_leaves / (self.hint.issue_id + '.json'),
            self.assignments / (self.hint.issue_id + '.json'),
            *(self.native['journal_root'] / digest({'stage': 'workspace', 'scope': asdict(item.scope),
                                                  'attempt': item.attempt_id}) for item in self.inputs['grants']))
        for path in targets:
            with self.subTest(path=path.name):
                path.touch()
                with self.assertRaisesRegex(Hold, 'foo_retirement_custody_subject_present'):
                    self.verify(pin)
                path.unlink()

    def test_hashed_publisher_and_native_records_cannot_be_reviewed_as_unrelated(self):
        for root in (self.config.publisher_journal, self.native['journal_root']):
            with self.subTest(root=root.name):
                record = root / ('a'*64 + '.request')
                record.write_bytes(br'{"identifier":"\u0055IF-42"}')
                record.chmod(0o600)
                with self.assertRaisesRegex(Hold, 'foo_retirement_custody_subject_present'):
                    self.pin()
                record.unlink()

    def test_opaque_native_reservation_requires_independent_inventory_pin(self):
        prior = self.pin()
        directory = self.native['journal_root'] / ('f'*64)
        directory.mkdir(mode=0o700)
        with self.assertRaisesRegex(Hold, 'foo_retirement_custody_inventory_pin'):
            self.verify(prior)
        reviewed = custody._retirement_custody_inventory(**self.inputs)
        self.assertEqual(reviewed['opaque_native_directories'], [directory.name])
        self.assertTrue(self.verify(digest(reviewed)))

    def test_protected_source_bundle_is_streamed_and_independently_reviewed(self):
        bundle = self.native['source_records'] / ('a'*64 + '.bundle')
        expected = sha256()
        chunk = b'opaque git bytes with a misleading UIF-42 token\x00' * 5000
        with bundle.open('wb') as stream:
            for _ in range(20):
                stream.write(chunk)
                expected.update(chunk)
        self.assertGreater(bundle.stat().st_size, custody._MAX_RECORD)
        bundle.chmod(0o444)
        reviewed = custody._retirement_custody_inventory(**self.inputs)
        self.assertEqual(reviewed['opaque_source_bundles'], [bundle.name])
        self.assertIn(('native-source', bundle.name, expected.hexdigest()), reviewed['members'])
        self.assertTrue(self.verify(digest(reviewed)))
        bundle.chmod(0o644)
        with self.assertRaisesRegex(Hold, 'foo_retirement_custody_source_bundle'):
            self.pin()
        bundle.chmod(0o444)
        bundle.rename(bundle.with_name('unknown.bundle'))
        with self.assertRaisesRegex(Hold, 'foo_retirement_custody_source_bundle'):
            self.pin()

    def test_native_group_modes_need_the_private_ancestor_and_exact_envelope(self):
        native = self.native['journal_root']
        linear = native / 'old-linear-originals'
        linear.mkdir(mode=0o700)
        lock = linear / 'cafebabe-0000-4000-8000-000000000001.lock'
        lock.touch(mode=0o600)
        sandbox = native / 'historical.git'
        sandbox.mkdir(mode=0o700)
        contents = sandbox / 'hooks'
        contents.mkdir()
        contents.chmod(0o775)
        member = sandbox / 'HEAD'
        member.write_bytes(b'historical bytes')
        member.chmod(0o664)
        executable = contents / 'example-hook.sample'
        executable.write_bytes(b'historical hook')
        executable.chmod(0o775)
        pin = self.pin()
        self.assertTrue(self.verify(pin))
        self.assertEqual(member.stat().st_mode & 0o777, 0o664)
        self.assertEqual(lock.stat().st_size, 0)
        sandbox.chmod(0o755)
        with self.assertRaisesRegex(Hold, 'foo_retirement_custody_member'):
            self.verify(pin)
        sandbox.chmod(0o700)
        deeper = contents / 'unexpected-depth'
        deeper.mkdir(mode=0o700)
        too_deep = deeper / 'member'
        too_deep.write_bytes(b'nested bytes')
        too_deep.chmod(0o664)
        with self.assertRaisesRegex(Hold, 'foo_retirement_custody_member'):
            self.verify(pin)
        too_deep.unlink()
        deeper.rmdir()
        lock.rename(linear / 'unknown.lock')
        with self.assertRaisesRegex(Hold, 'foo_retirement_custody_record'):
            self.verify(pin)

    def test_streamed_bundle_budget_is_aggregate_and_separate(self):
        for name in ('a', 'b'):
            bundle = self.native['source_records'] / (name*64 + '.bundle')
            bundle.write_bytes(b'12345')
            bundle.chmod(0o444)
        record = self.native['source_records'] / 'history.json'
        record.write_bytes(b'{}')
        record.chmod(0o444)
        with patch.object(custody, '_MAX_STREAMED_BUNDLE_BYTES', 10), \
                patch.object(custody, '_MAX_INVENTORY_BYTES', 2):
            self.assertTrue(self.verify(self.pin()))
            with patch.object(custody, '_MAX_STREAMED_BUNDLE_BYTES', 9), \
                    self.assertRaisesRegex(Hold, 'inventory_bound'):
                self.pin()
            with patch.object(custody, '_MAX_INVENTORY_BYTES', 1), \
                    self.assertRaisesRegex(Hold, 'inventory_bound'):
                self.pin()

    def test_confined_empty_bare_git_config_keeps_its_inventory_pin(self):
        repo = self.native['journal_root'] / 'historical.git'
        repo.mkdir(mode=0o700)
        config = repo / 'config'
        raw = b'[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = true\n'
        before = self.pin()
        config.write_bytes(raw)
        config.chmod(0o664)
        current = self.pin()
        self.assertNotEqual(before, current)
        self.assertTrue(self.verify(current))
        with self.assertRaises(Hold):
            self.verify(before)
        for malformed in (raw + b'[extra]\n', b'[broken', b'["UIF-\\u0034\\u0032"]'):
            config.write_bytes(malformed)
            with self.assertRaises(Hold):
                self.pin()
        config.write_bytes(raw)
        config.rename(repo / 'HEAD')
        with self.assertRaises(Hold):
            self.pin()

    def test_symlink_or_missing_journal_is_not_absence(self):
        pin = self.pin()
        leaf = self.native['journal_root'] / 'unrelated.original'
        leaf.symlink_to(self.root / 'missing')
        with self.assertRaises(Hold):
            self.verify(pin)
        leaf.unlink()
        self.native['journal_root'].rmdir()
        self.native['journal_root'].symlink_to(self.native['source_records'], target_is_directory=True)
        with self.assertRaisesRegex(Hold, 'foo_retirement_custody_unavailable'):
            self.verify(pin)
