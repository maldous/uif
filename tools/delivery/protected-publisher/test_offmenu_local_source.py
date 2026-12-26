import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from offmenu_local_source import export_source, policy_objects

class LocalSourceExport(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = self.tmp / 'candidate'
        self.dest = self.tmp / 'export'
        self.repo.mkdir()
        self.git('init', '-qb', 'develop')
        (self.repo / 'package.json').write_text('{"scripts":{"test":"node --test tests/web/*.test.mjs"}}\n')
        (self.repo / 'package-lock.json').write_text('{"lockfileVersion":3}\n')
        p = self.repo / 'tests/web/guest.test.mjs'
        p.parent.mkdir(parents=True)
        p.write_text('export default 1;\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        base = self.rev('HEAD')
        p.write_text('export default 2;\n')
        self.git('commit', '-am', 'candidate')
        self.stage = {'base': base, 'head': self.rev('HEAD'), 'tree': self.rev('HEAD^{tree}'), 'paths': ['tests/web/guest.test.mjs']}

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], env={'PATH': '/usr/bin:/bin', 'HOME': str(self.tmp), 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_AUTHOR_NAME': 'fixture', 'GIT_AUTHOR_EMAIL': 'fixture@example.invalid', 'GIT_COMMITTER_NAME': 'fixture', 'GIT_COMMITTER_EMAIL': 'fixture@example.invalid'})

    def rev(self, x):
        return self.git('rev-parse', x).decode().strip()

    def test_exports_exact_clean_checkout(self):
        result = export_source(self.repo, self.dest, self.stage)
        raw = (self.repo / self.stage['paths'][0]).read_bytes()
        self.assertEqual(result, {self.stage['paths'][0]: hashlib.sha256(raw).hexdigest()})
        self.assertEqual((self.dest / self.stage['paths'][0]).read_bytes(), raw)
        self.assertFalse((self.dest / '.git').exists())

    def test_refuses_dirty_destination_and_bad_stage(self):
        (self.repo / 'untracked').write_text('x')
        with self.assertRaisesRegex(ValueError, 'not clean'):
            export_source(self.repo, self.dest, self.stage)
        (self.repo / 'untracked').unlink()
        self.dest.mkdir()
        with self.assertRaisesRegex(ValueError, 'destination already exists'):
            export_source(self.repo, self.dest, self.stage)
        for change in ({'paths': ['../x']}, {'extra': True}):
            stage = dict(self.stage)
            stage.update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                export_source(self.repo, self.tmp / 'other', stage)

    def test_refuses_package_drift_and_symlink(self):
        (self.repo / 'package.json').write_text('{}\n')
        with self.assertRaisesRegex(ValueError, 'not clean'):
            export_source(self.repo, self.dest, self.stage)
        self.git('checkout', '--', 'package.json')
        p = self.repo / 'tests/web/guest.test.mjs'
        p.unlink()
        p.symlink_to('../../package.json')
        self.git('add', '-A')
        self.git('commit', '-qm', 'symlink')
        stage = dict(self.stage, base=self.stage['head'], head=self.rev('HEAD'), tree=self.rev('HEAD^{tree}'))
        with self.assertRaisesRegex(ValueError, 'non-regular'):
            export_source(self.repo, self.dest, stage)

    def test_changed_lock_is_not_an_approved_source_test(self):
        (self.repo / "package-lock.json").write_text("{}")
        self.git("commit", "-am", "changed lock")
        stage = dict(self.stage, base=self.stage["head"], head=self.rev("HEAD"),
                     tree=self.rev("HEAD^{tree}"), paths=["package-lock.json"])
        with self.assertRaisesRegex(ValueError, "package metadata"):
            export_source(self.repo, self.dest, stage)

    def test_unlisted_change_is_not_exported(self):
        stage = dict(self.stage, paths=["tests/web/not-changed.test.mjs"])
        with self.assertRaisesRegex(ValueError, "declared paths"):
            export_source(self.repo, self.dest, stage)
        self.assertFalse(self.dest.exists())


    def test_base_policy_requires_unchanged_regular_json_without_duplicate_keys(self):
        directory = self.repo / 'tools/delivery'
        directory.mkdir(parents=True)
        integration = directory / 'integration-policy.json'
        integration.write_text('{"active":false}')
        (directory / 'capacity-policy.json').write_text('{"capacity": 2}')
        self.git('add', '.')
        self.git('commit', '-qm', 'policy')
        def next_stage():
            return dict(self.stage, base=self.rev('HEAD^'), head=self.rev('HEAD'),
                        tree=self.rev('HEAD^{tree}'))
        with self.assertRaisesRegex(ValueError, 'policy file changed'):
            policy_objects(self.repo, next_stage())
        self.git('commit', '--allow-empty', '-qm', 'unchanged')
        self.assertEqual(policy_objects(self.repo, next_stage()), ({"active": False}, {"capacity": 2}))
        integration.write_text('{"active":true,"active":false}')
        self.git('commit', '-am', 'duplicate')
        self.git('commit', '--allow-empty', '-qm', 'unchanged duplicate')
        with self.assertRaisesRegex(ValueError, 'duplicate policy field'):
            policy_objects(self.repo, next_stage())


if __name__ == '__main__':
    unittest.main()
