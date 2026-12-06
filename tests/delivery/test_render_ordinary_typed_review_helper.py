from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import sys
import types
import unittest

TOOLS = Path(__file__).resolve().parents[2] / 'tools/delivery'
sys.path.insert(0, str(TOOLS))
import render_ordinary_typed_review_helper as helper


ROOT = Path(os.environ.get(
    'UIF_EFFECTIVE_TYPED_REVIEW_PACKAGE_FIXTURE',
    '/var/tmp/uif1348-effective-role-package.bhtcrozt',
))
WRAPPER = Path('/usr/local/libexec/uif-typed-role-helper')
STREAM = Path(__file__).resolve().parents[2] / 'src/uif/stokowski_cloudflare/ordinary_guarded_stock_child.py'
STORE = Path(__file__).resolve().parents[2] / 'src/uif/handoff_store.py'


@unittest.skipUnless(ROOT.is_dir() and WRAPPER.is_file(), 'requires retained Foo helper/package fixtures')
class TypedReviewHelperRenderTest(unittest.TestCase):
    def inputs(self):
        manifest = ROOT / 'uif-role-package.json'
        record = json.loads(manifest.read_text())
        files = {name: (ROOT / 'uif' / name).read_bytes() for name in record['files']}
        return dict(wrapper=WRAPPER.read_bytes(), base_manifest=manifest.read_bytes(), base_files=files,
                    stream_source=STREAM.read_bytes(), handoff_store_source=STORE.read_bytes(),
                    package_root='/opt/uif-stokowski/releases/uif1348-review-helper/uif',
                    typed_config_path='/etc/uif/ordinary-uif1348/typed-review-role-policy.json',
                    typed_config_sha256='ef5cc734678055d7972316d860d5fb13dcba4102c5033879f026bd2ffcee8029')

    def test_exact_preimages_render_deterministic_closed_package(self):
        inputs = self.inputs()
        first = helper.render_ordinary_typed_review_helper(**inputs)
        second = helper.render_ordinary_typed_review_helper(**inputs)
        self.assertEqual(first, second)
        self.assertEqual(first['schema'], 'uif.ordinary-typed-review-helper/1')
        self.assertIn(
            b"python='/opt/uif-stokowski/uif1313-normal-uif1348-414fd1d9/venv/bin/python3.12'\n"
            b"python_sha='e50d468e8b0adfb05733f5b87b3cff34829c4a8c1aea50c865aa8bdfe4bb150f'",
            first['wrapper'],
        )
        self.assertNotIn(b"python='/usr/bin/python3.12'", first['wrapper'])
        manifest = json.loads(first['package_manifest'])
        self.assertEqual(set(manifest['files']), set(first['package_files']))
        self.assertEqual(manifest['files']['role_broker.py'], first['pins']['role_broker_sha256'])
        self.assertIn('ordinary_guarded_stock_child.py', manifest['files'])
        self.assertIn('handoff_store.py', manifest['files'])
        self.assertNotIn(b'subprocess.Popen', first['package_files']['ordinary_guarded_stock_child.py'])
        self.assertIn(b'from .handoff_store import Hold, decode, require, wire',
                      first['package_files']['ordinary_guarded_stock_child.py'])
        self.assertIn(b"helper='/opt/uif-stokowski/releases/uif1348-review-helper/uif/role_broker.py'",
                      first['wrapper'])
        self.assertIn(first['pins']['package_manifest_sha256'].encode(), first['wrapper'])
        self.assertEqual(first['typed_config'], {
            'path': '/etc/uif/ordinary-uif1348/typed-review-role-policy.json',
            'sha256': 'ef5cc734678055d7972316d860d5fb13dcba4102c5033879f026bd2ffcee8029',
        })
        self.assertIn(first['typed_config']['path'].encode(), first['package_files']['role_broker.py'])
        self.assertIn(first['typed_config']['sha256'].encode(), first['package_files']['role_broker.py'])

        # Import the emitted stream under an otherwise empty package.  This
        # catches an accidentally retained parent-relative import: the only
        # support module it is allowed to require is its emitted handoff store.
        package_name = '_typed_review_render_fixture'
        package = types.ModuleType(package_name)
        package.__path__ = []
        sys.modules[package_name] = package
        try:
            for leaf in ('handoff_store.py', 'ordinary_guarded_stock_child.py'):
                name = f'{package_name}.{leaf[:-3]}'
                spec = importlib.util.spec_from_loader(name, loader=None)
                module = importlib.util.module_from_spec(spec)
                module.__file__ = leaf
                module.__package__ = package_name
                sys.modules[name] = module
                exec(compile(first['package_files'][leaf], leaf, 'exec'), module.__dict__)
            self.assertTrue(callable(sys.modules[f'{package_name}.ordinary_guarded_stock_child'].run_stream))
        finally:
            for name in tuple(sys.modules):
                if name == package_name or name.startswith(package_name + '.'):
                    del sys.modules[name]

    def test_rejects_changed_pinned_base_member_before_render(self):
        inputs = self.inputs()
        inputs['base_files'] = dict(inputs['base_files'])
        inputs['base_files']['role_broker.py'] += b'\n'
        with self.assertRaisesRegex(ValueError, 'package member pin differs'):
            helper.render_ordinary_typed_review_helper(**inputs)

    def test_rejects_changed_wrapper_preimage(self):
        inputs = self.inputs()
        inputs['wrapper'] += b'\n'
        with self.assertRaisesRegex(ValueError, 'wrapper pin differs'):
            helper.render_ordinary_typed_review_helper(**inputs)
