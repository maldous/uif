from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_held_journal_owners import (
    HeldJournalOwnerObservation, HeldJournalOwnerRow, bind_foo_held_journal_owners,
)


class HeldJournalOwnersTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'custody.json'
        self.fences = ('a' * 64, 'b' * 64)
        self.custody = {
            'schema': 'uif.foo-held-journal-owners/1', 'installation_sha256': '1' * 64,
            'owners': [
                {'role': 'authority', 'owner_sha256': 'a' * 64, 'enrollment_sha256': 'b' * 64},
                {'role': 'native', 'owner_sha256': 'c' * 64, 'enrollment_sha256': 'd' * 64},
                {'role': 'control', 'owner_sha256': 'e' * 64, 'enrollment_sha256': 'f' * 64},
                {'role': 'reviewer', 'owner_sha256': '0' * 64, 'enrollment_sha256': '1' * 64},
            ],
            'fences': [
                {'fence_sha256': self.fences[0], 'roles': ['authority', 'native', 'control']},
                {'fence_sha256': self.fences[1], 'roles': ['authority', 'native', 'reviewer']},
            ],
        }
        self.locked = True
        self.rows = {
            'authority': tuple(HeldJournalOwnerRow(fence, '2' * 64, '3' * 64) for fence in self.fences),
            'native': tuple(HeldJournalOwnerRow(fence, '4' * 64, '5' * 64) for fence in self.fences),
            'control': (HeldJournalOwnerRow(self.fences[0], '6' * 64, '7' * 64),),
            'reviewer': (HeldJournalOwnerRow(self.fences[1], '8' * 64, '9' * 64),),
        }
        self.identities = {item['role']: (item['owner_sha256'], item['enrollment_sha256'])
                           for item in self.custody['owners']}
        self.readers = tuple(
            lambda role=role: HeldJournalOwnerObservation(
                role, *self.identities[role], self.rows[role]) for role in self.rows)
        self.mock = patch('uif.stokowski_foo_held_journal_owners.protected_record',
                          side_effect=lambda _: self.custody)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def bind(self):
        return bind_foo_held_journal_owners(
            custody_path=self.path, custody_sha256=digest(self.custody),
            installation_sha256='1' * 64,
            read_authority=lambda: tuple((fence, 'a' * 64) for fence in self.fences),
            owner_readers=self.readers, verify_installer_exclusion=lambda: self.locked)

    def test_combines_exact_role_rows_without_a_shared_layout(self):
        result = self.bind()()
        self.assertEqual(tuple(row[0] for row in result), self.fences)
        self.assertNotEqual(result[0][1], result[1][1])
        self.assertNotEqual(result[0][2], result[1][2])

    def test_missing_role_or_cross_fence_row_refuses(self):
        self.rows['control'] = ()
        with self.assertRaisesRegex(Hold, 'journal_owners_incomplete'):
            self.bind()()
        self.rows['control'] = (HeldJournalOwnerRow(self.fences[1], '6' * 64, '7' * 64),)
        with self.assertRaisesRegex(Hold, 'journal_owners_row'):
            self.bind()()

    def test_authority_drift_and_custody_change_refuse(self):
        reads = iter([
            tuple((fence, 'a' * 64) for fence in self.fences),
            ((self.fences[0], 'a' * 64),),
        ])
        with self.assertRaisesRegex(Hold, 'journal_owners_changed'):
            bind_foo_held_journal_owners(
                custody_path=self.path, custody_sha256=digest(self.custody),
                installation_sha256='1' * 64, read_authority=lambda: next(reads),
                owner_readers=self.readers, verify_installer_exclusion=lambda: True)()
        self.custody = self.custody | {'fences': self.custody['fences'][:-1]}
        with self.assertRaisesRegex(Hold, 'journal_owners_(custody|roles)'):
            self.bind()()

    def test_reused_port_or_unenrolled_identity_refuses(self):
        with self.assertRaisesRegex(Hold, 'journal_owners_binding'):
            bind_foo_held_journal_owners(
                custody_path=self.path, custody_sha256=digest(self.custody),
                installation_sha256='1' * 64,
                read_authority=lambda: tuple((fence, 'a' * 64) for fence in self.fences),
                owner_readers=(self.readers[0], self.readers[0]),
                verify_installer_exclusion=lambda: True)
        self.identities['native'] = ('0' * 64, '1' * 64)
        with self.assertRaisesRegex(Hold, 'journal_owners_identity'):
            self.bind()()

    def test_shared_protected_owner_identity_across_roles_refuses(self):
        native = next(item for item in self.custody['owners'] if item['role'] == 'native')
        control = next(item for item in self.custody['owners'] if item['role'] == 'control')
        self.custody = self.custody | {'owners': [
            item if item is not control else control | {
                'owner_sha256': native['owner_sha256'],
                'enrollment_sha256': native['enrollment_sha256']}
            for item in self.custody['owners']]}
        with self.assertRaisesRegex(Hold, 'journal_owners_custody'):
            self.bind()()
