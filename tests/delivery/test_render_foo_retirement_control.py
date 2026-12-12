import ast
from hashlib import sha256
from pathlib import Path
from unittest import TestCase

from render_foo_retirement_control import FENCE_MODULE, PREDECESSOR_MODULES, SUCCESSOR_MODULES, render
from uif.handoff_store import Hold


def digest(raw):
    return sha256(raw).hexdigest()


class RenderRetirementControlTest(TestCase):
    def setUp(self):
        self.prior = {name: f'VALUE = {name!r}\n'.encode() for name in PREDECESSOR_MODULES}
        self.following = {name: f'VALUE = {name!r}\nFENCED = True\n'.encode() for name in SUCCESSOR_MODULES}
        self.table = {
            'uif': {'path': '/first/uif/__init__.py', 'sha256': 'a' * 64, 'package': True},
            'uif.stokowski_cloudflare': {
                'path': '/first/uif/stokowski_cloudflare/__init__.py', 'sha256': 'b' * 64, 'package': True},
            'uif.local_only': {'path': '/custom/uif/local_only.py', 'sha256': 'c' * 64, 'package': False},
            **{name: {'path': f'/shelf-{index}/{name.replace(".", "/")}.py',
                      'sha256': digest(self.prior[name]), 'package': False}
               for index, name in enumerate(sorted(PREDECESSOR_MODULES))},
        }
        self.before = 'import sys\n'
        self.after = '\nraise RuntimeError("loader must remain unexecuted")\n'
        self.options = {
            'entry_path': Path('/successor/control/entry.py'),
            'package_root': Path('/successor/control/uif'),
            'installed': dict(self.prior),
            'reviewed_predecessor': self.prior,
            'reviewed_successor': self.following,
            'reviewed_successor_sha256': {name: digest(raw) for name, raw in self.following.items()},
        }

    def render(self, **overrides):
        entry = (self.before + 'MODULES = ' + repr(self.table) + self.after).encode()
        return render(**({'entry': entry, 'entry_sha256': digest(entry), **self.options} | overrides))

    def test_only_six_leaves_are_repointed_and_closure_covers_selected_bytes(self):
        result = self.render()
        entry_path = str(self.options['entry_path'])
        entry = result.files[entry_path]
        self.assertTrue(entry.startswith(self.before.encode()) and entry.endswith(self.after.encode()))
        selected = ast.literal_eval(ast.parse(entry).body[1].value)
        self.assertEqual(selected.keys(), self.table.keys() | {FENCE_MODULE})
        for name in self.table.keys() - PREDECESSOR_MODULES:
            self.assertEqual(selected[name], self.table[name])
        for name in SUCCESSOR_MODULES:
            path = '/successor/control/' + name.replace('.', '/') + '.py'
            self.assertEqual(selected[name], {'path': path, 'sha256': digest(self.following[name]), 'package': False})
            self.assertEqual(result.files[path], self.following[name])
        self.assertEqual(result.closure, {path: digest(raw) for path, raw in result.files.items()})
        self.assertEqual(len(result.closure), 7)

    def test_installed_leaf_must_match_both_entry_and_reviewed_preimage(self):
        module = sorted(PREDECESSOR_MODULES)[0]
        installed = self.prior | {module: b'LOCAL = True\n'}
        with self.assertRaisesRegex(Hold, 'installed_pin'):
            self.render(installed=installed)
        self.table[module]['sha256'] = digest(installed[module])
        with self.assertRaisesRegex(Hold, 'reviewed_preimage'):
            self.render(installed=installed)

    def test_refuses_unreviewed_successor_or_prior_already_enrolled(self):
        with self.assertRaisesRegex(Hold, 'successor_pin'):
            self.render(reviewed_successor=self.following | {FENCE_MODULE: b'CHANGED = True\n'})
        self.table[FENCE_MODULE] = {'path': '/other/uif/stokowski_foo_retirement_fence.py',
                                    'sha256': 'e' * 64, 'package': False}
        with self.assertRaisesRegex(Hold, 'entry_table'):
            self.render()

    def test_refuses_destination_inside_existing_source_root(self):
        with self.assertRaisesRegex(Hold, 'destination'):
            self.render(package_root=Path('/first/uif'))
