import ast
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('held_render', ROOT / 'tools/delivery/render_foo_held_startup.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


def pinned(raw):
    return raw, sha256(raw).hexdigest()


class RenderHeldStartupTests(TestCase):
    def setUp(self):
        self.source = (
            'def start(owner):\n'
            '    try:\n'
            '        from uif.stokowski_cloudflare.retained_retry_holds import bind_retained_startup\n'
            f'        _restore_retained_startup = bind_retained_startup("/opt/previous", "{"a"*64}")\n'
            '        _restore_retained_startup(owner)\n'
            '    finally:\n        pass\n'
            'if __name__ == "__main__":\n    _StartupSys.path.insert(0, str(_Site))\n').encode()
        self.options = dict(forward=pinned(self.source + b'# reviewed forward\n'), inverse=pinned(self.source),
            previous=dict(path='/opt/previous', sha256='a'*64), profile=dict(path='/opt/retained', sha256='b'*64),
            checkpoint=dict(path='/opt/capture', sha256='c'*64),
            module_payloads={name: (ROOT/'src'/name).read_bytes() for name in M.MEMBERS},
            module_pins={name: sha256((ROOT/'src'/name).read_bytes()).hexdigest() for name in M.MEMBERS})

    def test_both_launchers_bind_one_verified_checkpoint_before_registration(self):
        pair = M.render_pair(**self.options)
        self.assertNotEqual(*pair.values())
        for value in pair.values():
            tree = ast.parse(value)
            self.assertNotIn(b'bind_retained_startup', value)
            self.assertEqual(value.count(b'_restore_retained_startup(owner)'), 1)
            self.assertEqual(value.count(b'bind_verified_held_startup('), 1)
            self.assertIn(self.options['checkpoint']['sha256'].encode(), value)
            loop, = [n for n in ast.walk(tree) if isinstance(n, ast.For)]
            self.assertEqual(dict(ast.literal_eval(loop.iter)), self.options['module_pins'])
            self.assertLess(value.index(b'_CRaw(_Site'), value.index(b'_StartupSys.path.insert'))

    def test_refuses_changed_inputs_omitted_pins_or_missing_owner_callback(self):
        for change in (dict(forward=(self.source, 'd'*64)), dict(module_pins={}),
                       dict(profile=self.options['previous']),
                       dict(previous=dict(path='/opt/older', sha256='a'*64)),
                       dict(inverse=pinned(self.source.replace(b'_startup(owner)', b'_startup(None)'))),
                       dict(inverse=pinned(self.source.replace(b'_StartupSys.path', b'other')))):
            with self.subTest(keys=list(change)), self.assertRaises(ValueError):
                M.render_pair(**(self.options | change))

    def test_rejects_modified_payload_even_if_pin_is_well_formed(self):
        self.options['module_payloads'][M.MEMBERS[0]] += b'# drift'
        with self.assertRaisesRegex(ValueError, 'Unverified held module'):
            M.render_pair(**self.options)

    def test_isolated_pair_binds_independent_directional_records(self):
        payloads = dict(self.options['module_payloads'])
        payloads[M.ISOLATED_STARTUP] = (ROOT/'src'/M.ISOLATED_STARTUP).read_bytes()
        isolated = dict(
            forward=self.options['forward'], inverse=self.options['inverse'],
            previous=self.options['previous'],
            forward_profile=dict(path='/opt/isolated-forward-profile', sha256='d'*64),
            forward_checkpoint=dict(path='/opt/isolated-forward-checkpoint', sha256='e'*64),
            inverse_profile=dict(path='/opt/isolated-inverse-profile', sha256='f'*64),
            inverse_checkpoint=dict(path='/opt/isolated-inverse-checkpoint', sha256='0'*64),
            module_payloads=payloads,
            module_pins={name: sha256(raw).hexdigest() for name, raw in payloads.items()},
        )
        pair = M.render_isolated_pair(**isolated)
        self.assertNotEqual(*pair.values())
        for direction, value in (('forward', pair['forward/launch.py']),
                                 ('rollback', pair['inverse/launch.py'])):
            self.assertIn(b'bind_verified_isolated_startup(', value)
            self.assertIn(f'direction={direction!r}'.encode(), value)
            self.assertNotIn(b'bind_verified_held_startup(', value)
            loop, = [n for n in ast.walk(ast.parse(value)) if isinstance(n, ast.For)]
            self.assertEqual(dict(ast.literal_eval(loop.iter)), isolated['module_pins'])

    def test_isolated_pair_refuses_missing_module_or_shared_direction_records(self):
        payloads = dict(self.options['module_payloads'])
        payloads[M.ISOLATED_STARTUP] = b'pass\n'
        options = dict(
            forward=self.options['forward'], inverse=self.options['inverse'],
            previous=self.options['previous'],
            forward_profile=dict(path='/opt/isolated-forward-profile', sha256='d'*64),
            forward_checkpoint=dict(path='/opt/isolated-forward-checkpoint', sha256='e'*64),
            inverse_profile=dict(path='/opt/isolated-inverse-profile', sha256='f'*64),
            inverse_checkpoint=dict(path='/opt/isolated-inverse-checkpoint', sha256='0'*64),
            module_payloads=payloads,
            module_pins={name: sha256(raw).hexdigest() for name, raw in payloads.items()},
        )
        for change in (dict(module_pins={}),
                       dict(inverse_checkpoint=options['forward_checkpoint']),
                       dict(inverse_checkpoint=dict(options['forward_checkpoint'], sha256='0'*64)),
                       dict(inverse_profile=dict(options['inverse_profile'], sha256='d'*64))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                M.render_isolated_pair(**(options | change))

    def test_pinned_foo_launcher_when_available(self):
        core = os.environ.get('UIF_FULL_NATIVE_CORE')
        if not core or len(Path(core).parents) < 4:
            self.skipTest('requires offline Foo launcher input')
        stage = Path(core).parents[3]
        launcher = stage/'launch.py'
        if not launcher.is_file():
            self.skipTest('requires offline Foo launcher input')
        raw = launcher.read_bytes()
        if sha256(raw).hexdigest() != 'e66fbbf5a5825b77cc71cd68f2a91dddcdeeb28a62ac863d5541a9e6482f3f25':
            self.skipTest('different predecessor')
        previous = dict(path=str(stage/'retained-startup.json'),
                        sha256='b755fdf96bb11e2c182f843c721a2a108c743fb8f95f043ba8e1a923bbec277b')
        pair = M.render_pair(**(self.options | dict(previous=previous, forward=pinned(raw), inverse=pinned(raw))))
        for value in pair.values():
            self.assertIn(b'_CRaw(_Site / _HeldName', value)
            self.assertEqual(value.count(b'_restore_retained_startup(owner)'), 1)
            self.assertNotIn(b'bind_retained_startup(', value)

        payloads = {name: (ROOT/'src'/name).read_bytes() for name in M.ISOLATED_MEMBERS}
        isolated = M.render_isolated_pair(
            previous=previous, forward=pinned(raw), inverse=pinned(raw),
            forward_profile=dict(path='/opt/forward-profile', sha256='d'*64),
            forward_checkpoint=dict(path='/opt/forward-checkpoint', sha256='e'*64),
            inverse_profile=dict(path='/opt/inverse-profile', sha256='f'*64),
            inverse_checkpoint=dict(path='/opt/inverse-checkpoint', sha256='0'*64),
            module_payloads=payloads,
            module_pins={name: sha256(value).hexdigest() for name, value in payloads.items()})
        for key, direction in [('forward', 'forward'), ('inverse', 'rollback')]:
            value = isolated[key + '/launch.py']
            self.assertEqual(value.count(b'bind_verified_isolated_startup('), 1)
            self.assertEqual(value.count(b'_restore_retained_startup(owner)'), 1)
            self.assertIn(f'direction={direction!r}'.encode(), value)
