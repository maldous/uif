from hashlib import sha256
from unittest import TestCase

from tools.delivery import render_foo_accounting_launcher as subject
from uif.handoff_store import Hold, digest


class AccountingLauncherRender(TestCase):
    def setUp(self):
        self.root = '/var/lib/uif-stokowski/releases/op-1/forward'
        self.launcher_path = '/var/lib/uif-stokowski/commissioned/tools/delivery/run_foo_effect_observer.py'
        self.raw = b'''import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))\nfrom uif.stokowski_foo_accounting_owner import bind_foo_accounting_owner\nfrom uif.stokowski_foo_effect_feed import read_stream_profile, serve_feed\n'''
        self.pins = {self.root + '/src/uif/' + name: char * 64 for name, char in zip(subject._MODULES, 'ab')}
        self.manifest = {'schema': 'uif.foo-isolation-coupled-artifacts/1', 'members': {
            path: {'forward': {'artifact': {'sha256': pin}}} for path, pin in self.pins.items()}}

        self.manifest['directions'] = dict(forward=dict(roles={
            name: dict(launcher=self.launcher_path) for name in ('accounting', 'feed')}))
        self.manifest['members'][self.launcher_path] = dict(role='shared', forward=dict(
            artifact=dict(sha256=sha256(self.raw).hexdigest()), custody=dict(uid=0, gid=0, mode=0o400, acl=None)))

    def args(self):
        return dict(launcher_path=self.launcher_path, reviewed_launcher=self.raw,
                    reviewed_launcher_sha256=sha256(self.raw).hexdigest(), forward_root=self.root,
                    module_pins=self.pins, manifest=self.manifest, manifest_sha256=digest(self.manifest),
                    role_launchers={'accounting': self.launcher_path, 'feed': self.launcher_path})

    def test_only_replaces_the_pinned_import_root(self):
        rendered = subject.render_accounting_launcher(**self.args())
        self.assertIn(b"sys.path.insert(0, '/var/lib/uif-stokowski/releases/op-1/forward/src')", rendered)
        self.assertEqual(rendered.count(b'sys.path.insert('), 1)
        self.assertIn(b'bind_foo_accounting_owner', rendered)
        self.assertIn(b'serve_feed', rendered)

    def test_requires_exact_review_manifest_modules_and_nonoverlapping_paths(self):
        for changes in (
            {'reviewed_launcher_sha256': '0' * 64},
            {'module_pins': {next(iter(self.pins)): 'a' * 64}},
            {'forward_root': '/var/lib/uif-stokowski/releases/op-1/forward/../forward'},
            {'launcher_path': self.root + '/tools/delivery/run_foo_effect_observer.py'},
            {'role_launchers': {'accounting': self.launcher_path, 'feed': '/other'}},
        ):
            with self.subTest(changes=changes), self.assertRaises(Hold):
                subject.render_accounting_launcher(**(self.args() | changes))
        changed = dict(self.manifest)
        changed['members'] = dict(self.manifest['members'])
        changed['members'].pop(next(iter(self.pins)))
        with self.assertRaises(Hold):
            subject.render_accounting_launcher(**(self.args() | {
                'manifest': changed, 'manifest_sha256': digest(changed)}))

    def test_refuses_unreviewed_launcher_shape_or_extra_import_root(self):
        for raw in (self.raw.replace(b'parents[2] / "src"', b'parent / "other"'),
                    self.raw + b'sys.path.insert(0, "/tmp")\n',
                    self.raw.replace(b'stokowski_foo_effect_feed', b'other')):
            with self.subTest(raw=raw), self.assertRaises(Hold):
                subject.render_accounting_launcher(**(self.args() | {
                    'reviewed_launcher': raw, 'reviewed_launcher_sha256': sha256(raw).hexdigest()}))

    def test_rejects_unbound_or_changed_forward_launcher(self):
        from copy import deepcopy
        for mutation in ('directions', 'feed', 'shared', 'digest', 'custody'):
            manifest = deepcopy(self.manifest)
            member = manifest['members'][self.launcher_path]
            if mutation == 'directions':
                del manifest['directions']
            elif mutation == 'feed':
                manifest['directions']['forward']['roles']['feed']['launcher'] = '/wrong'
            elif mutation == 'shared':
                member['role'] = 'source'
            elif mutation == 'digest':
                member['forward']['artifact']['sha256'] = 'd' * 64
            else:
                member['forward']['custody']['mode'] = 0o600
            with self.subTest(mutation=mutation), self.assertRaises(Hold):
                subject.render_accounting_launcher(**dict(self.args(), manifest=manifest,
                                                           manifest_sha256=digest(manifest)))
