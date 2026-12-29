"""Exercise the launcher through a symlink with Foo-style Git environments."""
import json
import os
from pathlib import Path
import subprocess
import unittest

import catalog
from test_catalog import CatalogTest as _Fixture


def config_name(field, index):
    return f'GIT_CONFIG_{field}_{index}'


class LauncherTest(unittest.TestCase):
    put = _Fixture.put
    setup_repo = _Fixture.setUp

    def setUp(self):
        self.setup_repo()
        self.put('README.md', '# Overview\nLauncher search example\n')
        self.put(catalog.MAP, catalog.render(*catalog.collect(self.root)))
        catalog.git(
            self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
            'commit', '-qm', 'fixture')
        self.revision = catalog.git(self.root, 'rev-parse', 'HEAD')
        self.launcher = self.root / '.git/uif-docs'
        self.launcher.symlink_to(Path(catalog.__file__).with_name('uif-docs'))
        self.env = {key: value for key, value in os.environ.items()
                    if key != 'GIT_CONFIG_COUNT'
                    and not key.startswith(('GIT_CONFIG_KEY_', 'GIT_CONFIG_VALUE_'))}

    def invoke(self, environment, *args):
        return subprocess.run([self.launcher, self.root, *args], env=self.env | environment,
                              capture_output=True, text=True)

    def assert_modes(self, environment):
        for args in [('check',), ('export',), ('brief',), ('search', 'launcher search')]:
            with self.subTest(args=args):
                result = self.invoke(environment, *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                if args[0] == 'export':
                    self.assertEqual(json.loads(result.stdout)['revision'], self.revision)
                elif args[0] == 'brief':
                    self.assertIn(self.revision, result.stdout)
                elif args[0] == 'search':
                    data = json.loads(result.stdout)
                    self.assertEqual(data['read_first']['path'], 'AGENTS.md')
                    self.assertEqual(data['matches'][0]['path'], 'README.md')

    def test_foo_orphaned_values(self):
        self.assert_modes({'GIT_CONFIG_COUNT': '2', config_name('VALUE', 0): 'orphaned',
                           config_name('VALUE', 1): ''})

    def test_valid_config_retained(self):
        catalog.git(self.root, 'remote', 'set-url', 'origin', 'fixture:/offmenu.git')
        self.assert_modes({
            'GIT_CONFIG_COUNT': '1',
            config_name('KEY', 0): 'url.https://github.com/maldous/.insteadOf',
            config_name('VALUE', 0): 'fixture:/',
        })

    def test_named_config_with_a_missing_pair_is_preserved(self):
        for malformed, diagnostic in [
            ({'GIT_CONFIG_COUNT': '2', config_name('KEY', 0): 'core.abbrev',
              config_name('VALUE', 0): '12'}, 'missing config key ' + config_name('KEY', 1)),
            ({'GIT_CONFIG_COUNT': '1', config_name('KEY', 0): 'core.abbrev'},
             'missing config value ' + config_name('VALUE', 0)),
        ]:
            with self.subTest(diagnostic=diagnostic):
                result = self.invoke(malformed, 'check')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(diagnostic, result.stderr)


del _Fixture
