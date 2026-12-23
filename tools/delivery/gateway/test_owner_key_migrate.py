import os
from pathlib import Path
import shlex
import stat
import tempfile
import unittest

import owner_key_migrate as migration


class MigrationFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='uif-migration-sterile-')
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / 'custody'
        self.root.mkdir(mode=0o700)
        self.source = self.home / '.bashrc'

    def write_source(self, text):
        self.source.write_text(text)
        self.source.chmod(0o600)

    def test_exact_literal_and_original_preserved(self):
        sentinel = self.home / 'never-executed'
        for provider, var in migration.EXPORTS.items():
            key = f"synthetic-{provider}-test'only$literal!"
            original = f'touch {sentinel}\nexport {var}={shlex.quote(key)}\n'
            self.write_source(original)
            result = migration.copy_literal(self.source, self.root, provider)
            self.assertEqual(result.read_text(), key + '\n')
            self.assertEqual(stat.S_IMODE(result.stat().st_mode), 0o400)
            self.assertEqual(self.source.read_text(), original)
            self.assertFalse(sentinel.exists())
            with self.assertRaises(FileExistsError):
                migration.copy_literal(self.source, self.root, provider)
            self.assertEqual(result.read_text(), key + '\n')

    def test_exact_collected_bazaar_name_not_legacy_alias(self):
        self.write_source('export BAZAARLINK_KEY=synthetic-fixture-no-real-key\n')
        with self.assertRaises(ValueError):
            migration.copy_literal(self.source, self.root, 'bazaarlink')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_refuse_duplicate_expression_missing_or_unreviewed(self):
        value = 'synthetic-fixture-no-real-key'
        for bad in (f'export XKIRO_KEY={value}\nXKIRO_KEY={value}\n',
                    'export XKIRO_KEY="$(touch should-not-execute)"\n',
                    'export XKIRO_KEY=$SOME_SECRET\n',
                    f'XKIRO_KEY={value}\n', f'export XKIRO_KEY={value}',
                    'export OTHER_KEY=not-for-this-provider\n'):
            self.write_source(bad)
            with self.assertRaises(ValueError):
                migration.copy_literal(self.source, self.root, 'xkiro')
        with self.assertRaises(ValueError):
            migration.copy_literal(self.source, self.root, 'other')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_refuse_nonprivate_linked_source(self):
        self.write_source('export REQUESTY_KEY=synthetic-fixture-no-real-key\n')
        self.source.chmod(0o644)
        with self.assertRaises(ValueError):
            migration.copy_literal(self.source, self.root, 'requesty')
        self.source.chmod(0o600)
        other = self.home / 'link'
        os.link(self.source, other)
        with self.assertRaises(ValueError):
            migration.copy_literal(self.source, self.root, 'requesty')
        other.unlink()
        other.symlink_to(self.source)
        with self.assertRaises(OSError):
            migration.copy_literal(other, self.root, 'requesty')
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
