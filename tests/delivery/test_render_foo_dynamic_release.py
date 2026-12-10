import hashlib
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('dynamic_release', ROOT / 'tools/delivery/render_foo_dynamic_release.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class DynamicReleaseTests(unittest.TestCase):
    def inputs(self):
        site = b'def install_assessment():\n    pass\n'
        before = b'x = 1\n'
        pin = M.digest(before)
        launch = ("def launch():\n"
                  f"    _mixed_site = _module_bytes('ordinary_assessment_site.assess-author-v8.py', '{M.digest(site)}')\n"
                  "    _dedicated_binding, _assess_inputs = _dedicated[\"build_assessor\"](\n"
                  "        _RemoteComposition.managed_codex, _lineage[\"existing_lineage\"](), max_turn_seconds=60)\n"
                  f"    for _Name, _Pin in ((\"launcher\", '{pin}'),):\n        pass\n"
                  f"    if (arbitrary != \"{pin}\"):\n        pass\n").encode()
        select = json.dumps({'schema': 'uif.stokowski-commissioned-normal/1', 'unit': 'stokowski-foo.service',
                            'mode': 'normal', 'stage': '/opt/uif-stokowski/current',
                            'launcher_sha256': M.digest(launch), 'protected': 'unchanged'}).encode()
        return launch, select, site, before

    def render(self, *, scope=None):
        launch, select, site, before = self.inputs()
        return M.render(launch, select, site, site + b'# successor\n',
                        site_name='ordinary_assessment_site.optional-v9.py', stock_scope=scope,
                        modules={'stokowski_cloudflare/launcher.py': (before, b'x = 2\n')})

    def test_paired_pins_and_rollback_preserve_protected_values(self):
        out = self.render()
        selected = json.loads(out['forward/selection.json'])
        self.assertEqual(selected['launcher_sha256'], M.digest(out['forward/launch.py']))
        self.assertEqual(selected['protected'], 'unchanged')
        self.assertEqual(out['rollback/launch.py'], self.inputs()[0])
        self.assertEqual(out['rollback/selection.json'], self.inputs()[1])
        self.assertNotIn(b'_lineage["existing_lineage"]()', out['forward/launch.py'])
        self.assertIn(b'stock_project_scope_unavailable', out['forward/launch.py'])
        manifest = json.loads(out['manifest.json'])
        self.assertFalse(manifest['installed'])
        self.assertFalse(manifest['state_effects'])
        self.assertEqual(len(manifest['effects']), 4)

    def test_independent_scope_retains_installed_stock_helper_validation(self):
        out = self.render(scope={'workspace_id': 'workspace', 'project_id': 'project', 'repository': 'maldous/uif'})
        self.assertIn(b'SimpleNamespace', out['forward/launch.py'])
        self.assertIn(b'_dedicated["build_assessor"]', out['forward/launch.py'])
        self.assertNotIn(b'_lineage["existing_lineage"]()', out['forward/launch.py'])

    def test_mismatched_preimage_and_unknown_protection_pin_refused(self):
        launch, select, site, before = self.inputs()
        with self.assertRaises(ValueError):
            M.render(launch + b'\n', select, site, site, site_name='ordinary_assessment_site.optional-v9.py')
        with self.assertRaises(ValueError):
            M.render(launch, select, site + b'\n', site, site_name='ordinary_assessment_site.optional-v9.py')
        with self.assertRaisesRegex(ValueError, 'Unresolved launcher protection'):
            M.render(launch, select, site, site, site_name='ordinary_assessment_site.optional-v9.py',
                     modules={'different.py': (before, b'x = 2\n')})

    def test_no_path_escape_or_invented_repository_scope(self):
        launch, select, site, before = self.inputs()
        for name in ('../bad.py', 'ordinary_assessment_site.assess-author-v8.py'):
            with self.assertRaises(ValueError):
                M.render(launch, select, site, site, site_name=name)
        with self.assertRaises(ValueError):
            self.render(scope={'workspace_id': 'w', 'project_id': 'p', 'repository': 'other/repo'})
