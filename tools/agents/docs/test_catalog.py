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
        self.cfg = dict(repository='maldous/offmenu', role='offmenu', policy=catalog.policy()[0]['version'],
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

    def test_previous_pin_needs_its_own_tooling(self):
        self.put(catalog.CONFIG, json.dumps(dict(self.cfg, policy='2.1.0')))
        with self.assertRaisesRegex(ValueError, 'version mismatch'):
            catalog.collect(self.root)

    def test_priority(self):
        cfg, rows = catalog.collect(self.root)
        self.assertEqual([r['kind'] for r in rows], ['instructions', 'reference'])
        self.assertNotIn('review candidate', catalog.render(cfg, rows))
        self.put(catalog.CONFIG, json.dumps(dict(self.cfg, current_decisions=['0014'])))
        with self.assertRaises(ValueError):
            catalog.collect(self.root)
        self.put('docs/adr/0014-policy.md', '# Policy\nStatus: accepted')
        self.assertEqual(catalog.collect(self.root)[1][-1]['kind'], 'decision')
        for state in ('superseded', 'accepted but withdrawn', 'proposed', 'unresolved'):
            self.put('docs/adr/0014-policy.md', '# Policy\nStatus: ' + state)
            with self.assertRaises(ValueError):
                catalog.collect(self.root)

    def test_archive_and_missing_decision(self):
        self.put('docs/archive/old.md', '# Old')
        for options in (dict(guides={'old': 'docs/archive/old.md'}),
                        dict(current_decisions=['9999'])):
            self.put(catalog.CONFIG, json.dumps({**self.cfg, **options}))
            with self.assertRaises(ValueError):
                catalog.collect(self.root)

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
        self.put('README.md', '# New overview')
        self.assertNotEqual(self.run_cli('check').returncode, 0)

    def test_export_verifies_each_blob_even_when_status_is_clean(self):
        guide = 'docs/guide with spaces.md'
        self.put(guide, '# Guide')
        self.put(catalog.CONFIG, json.dumps(dict(self.cfg, guides={'guide': guide})))
        self.put(catalog.MAP, catalog.render(*catalog.collect(self.root)))
        catalog.git(self.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-qm', 'fixture')
        for mode in ('export', 'brief'):
            result = self.run_cli(mode)
            self.assertEqual(result.returncode, 0, result.stderr)
        for path in (catalog.CONFIG, 'AGENTS.md', guide):
            with self.subTest(path=path):
                source = self.root / path
                original = source.read_bytes()
                catalog.git(self.root, 'update-index', '--assume-unchanged', path)
                source.write_bytes(original + b'\n')
                self.assertEqual(catalog.git(self.root, 'status', '--porcelain'), '')
                for mode in ('export', 'brief'):
                    result = self.run_cli(mode)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('unbound source ' + path, result.stderr)
                source.write_bytes(original)

    def test_project_policy_must_match_overlay(self):
        reference = dict(schema='uif-worker-policy-reference-v1',
                         required_policy_version=self.cfg['policy'], policy_id='uif-worker-policy',
                         environment_profile='offmenu', repository='maldous/offmenu')
        self.put(catalog.POLICY, json.dumps(reference))
        catalog.collect(self.root)
        for change in (dict(required_policy_version='2.0.0'), dict(repository='maldous/uif'),
                       dict(environment_profile='cix'), dict(policy_id='other')):
            self.put(catalog.POLICY, json.dumps({**reference, **change}))
            with self.assertRaisesRegex(ValueError, 'project policy drift'):
                catalog.collect(self.root)

    def test_status_must_be_unambiguous_and_current(self):
        self.put(catalog.CONFIG, json.dumps(dict(self.cfg, current_decisions=['0014'])))
        for body in ('## Example\nStatus: accepted',
                     'Status: accepted\n\nStatus: withdrawn',
                     '- Status: accepted\n- Superseded by: ADR 0015',
                     'Status: active but retired', 'Status: accepted, now revoked'):
            self.put('docs/adr/0014-policy.md', '# Policy\n\n' + body)
            with self.subTest(body=body), self.assertRaises(ValueError):
                catalog.collect(self.root)

    def test_brief_binds_decision_links_to_source_revision(self):
        self.put(catalog.CONFIG, json.dumps(dict(self.cfg, current_decisions=['0014'])))
        self.put('docs/qualification.md', '# Qualification')
        self.put('docs/adr/0014-policy.md',
                 '# Policy\nStatus: accepted. See [scope](../qualification.md), '
                 '[limits](#limits) and [source](https://example.org/).\n\n## Limits')
        self.assertEqual(self.run_cli('write').returncode, 0)
        self.assertIn('](../../docs/qualification.md)', (self.root / catalog.MAP).read_text())
        catalog.git(self.root, 'add', catalog.MAP)
        catalog.git(self.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-qm', 'fixture')
        revision = catalog.git(self.root, 'rev-parse', 'HEAD')
        brief = self.run_cli('brief')
        self.assertEqual(brief.returncode, 0, brief.stderr)
        base = 'https://github.com/maldous/offmenu/blob/' + revision
        self.assertIn('[scope](' + base + '/docs/qualification.md)', brief.stdout)
        self.assertIn('[limits](' + base + '/docs/adr/0014-policy.md#limits)', brief.stdout)
        self.assertIn('[source](https://example.org/)', brief.stdout)
        self.assertNotIn('](../', brief.stdout)

    def test_policy_guide_tracks_project_reference(self):
        guide = 'docs/agents/uif-worker-policy.md'
        self.put(catalog.CONFIG, json.dumps(dict(self.cfg, guides={'policy': guide})))
        self.put(guide, 'UIF operating policy **2.0.0**')
        with self.assertRaisesRegex(ValueError, 'missing tracked policy manifest'):
            catalog.collect(self.root)
        self.put(catalog.POLICY, json.dumps(dict(
            schema='uif-worker-policy-reference-v1', required_policy_version=self.cfg['policy'],
            policy_id='uif-worker-policy', environment_profile='offmenu',
            repository='maldous/offmenu')))
        with self.assertRaisesRegex(ValueError, 'project policy guide drift'):
            catalog.collect(self.root)
        self.put(guide, f"UIF operating policy **{self.cfg['policy']}**")
        catalog.collect(self.root)
