from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_held_journal_readback import bind_foo_held_journal_readback


@skipIf(os.geteuid() == 0, 'journal observer runs under the enrolled non-root owner')
class HeldJournalReadbackTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.bindings = {}
        for name in ('journal', 'replay'):
            sub = self.root / name
            sub.mkdir(mode=0o700)
            member = sub / 'original'
            member.write_bytes(name.encode())
            member.chmod(0o600)
            self.bindings[name] = dict(path=str(sub),
                members={'original': sha256(name.encode()).hexdigest()})
        self.enrollment = dict(schema='uif.foo-held-journal-enrollment/1',
            installation_sha256='1'*64, owner_uid=os.geteuid(),
            rows=[dict(fence_sha256='2'*64, **self.bindings)])
        self.owner, self.locked = True, True
        mock = patch('uif.stokowski_foo_held_journal_readback.protected_record',
                     side_effect=lambda _: self.enrollment)
        mock.start()
        self.addCleanup(mock.stop)
        self.observe = self.bind()

    def bind(self):
        return bind_foo_held_journal_readback(enrollment_path=self.root/'enrollment.json',
            enrollment_sha256=digest(self.enrollment), installation_sha256='1'*64,
            verify_owner=lambda: self.owner, verify_installer_exclusion=lambda: self.locked)

    def test_real_files_read_through_fixed_private_directories(self):
        self.assertEqual(self.observe(), (('2'*64, digest(self.bindings['journal']),
                                          digest(self.bindings['replay'])),))
        self.assertEqual((self.root/'journal'/'original').read_bytes(), b'journal')

    def test_addition_removal_change_and_alias_refused(self):
        root = self.root/'journal'
        extra = root/'additional'
        extra.write_bytes(b'x')
        with self.assertRaisesRegex(Hold, 'journal_inventory'):
            self.observe()
        extra.unlink()
        member = root/'original'
        member.write_bytes(b'changed')
        with self.assertRaisesRegex(Hold, 'journal_changed'):
            self.observe()
        member.unlink()
        with self.assertRaisesRegex(Hold, 'journal_inventory'):
            self.observe()
        member.symlink_to(self.root/'replay'/'original')
        with self.assertRaises((Hold, OSError)):
            self.observe()

    def test_scope_or_owner_change_refused(self):
        self.owner = False
        with self.assertRaisesRegex(Hold, 'journal_exclusion'):
            self.observe()
        self.owner = True
        self.enrollment = self.enrollment | {'rows': [
            dict(self.enrollment['rows'][0]) | {'replay': self.bindings['journal']}]}
        with self.assertRaisesRegex(Hold, 'journal_enrollment'):
            self.observe()
        with self.assertRaisesRegex(Hold, 'journal_custody'):
            self.bind()
