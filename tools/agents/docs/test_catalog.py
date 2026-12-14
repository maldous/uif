import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import catalog


class CatalogTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        catalog.git(self.root, 'init', '-q')
        catalog.git(self.root, 'remote', 'add', 'origin', 'https://github.com/maldous/offmenu.git')
        self.cfg = dict(repository='maldous/offmenu', role='offmenu', policy='2.0.1',
                        guides={}, schema=1, boundary='Keep holds.')
        self.put(catalog.CONFIG, json.dumps(self.cfg))
        self.put('AGENTS.md', '# Instructions')
        self.put('README.md', '# Overview')
        self.put('docs/adr/0014-policy.md', '# Policy\n- Status: review candidate')
        self.put('examples/docs/adr/0014-policy.md', '# Example')
        self.put('docs/agents/history/old.md', '# History')

    def put(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        catalog.git(self.root, 'add', name)

    def run_cli(self, mode):
        return subprocess.run(['python3', catalog.__file__, self.root, mode],
                              capture_output=True, text=True)

    def test_priority(self):
        cfg, rows = catalog.collect(self.root)
        self.assertEqual([r['kind'] for r in rows], ['instructions', 'reference', 'decision'])
        self.assertIn('review candidate', catalog.render(cfg, rows))

    def test_wrong_repository_or_version(self):
        for change in [dict(role='cix'), dict(policy='2.0.0'), dict(guides={'x': '../a.md'}),
                       dict(guides={'x': 'docs/agents/history/old.md'})]:
            self.put(catalog.CONFIG, json.dumps({**self.cfg, **change}))
            with self.assertRaises(ValueError):
                catalog.collect(self.root)

    def test_duplicate(self):
        self.put('docs/adr/0014-other.md', '# Other')
        with self.assertRaises(ValueError):
            catalog.collect(self.root)

    def test_drift_and_dirty_export(self):
        self.assertEqual(self.run_cli('write').returncode, 0)
        self.assertEqual(self.run_cli('check').returncode, 0)
        self.assertNotEqual(self.run_cli('export').returncode, 0)
        self.put('docs/adr/0014-policy.md', '# Policy\nStatus: withdrawn')
        self.assertNotEqual(self.run_cli('check').returncode, 0)
