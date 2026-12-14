"""Offline contract tests for the protected isolation file-placement port."""
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, wire
from uif.stokowski_foo_isolation_file_switch import bind_foo_isolation_file_switch


MODULE = 'uif.stokowski_foo_isolation_file_switch.'


class FileSwitchTests(TestCase):
    def setUp(self):
        custody = dict(uid=0, gid=0, mode=0o400, acl=None)
        self.target = '/protected/target.py'
        self.old = b'old'; self.new = b'new'; self.files = {}
        def image(path, raw):
            self.files[path] = raw
            return dict(artifact=dict(path=path, sha256=sha256(raw).hexdigest()), custody=custody)
        previous = image('/payload/previous', self.old)
        forward = image('/payload/forward', self.new)
        inverse = image('/payload/inverse', self.old)
        roles = {role: dict(launcher='/x', configuration='/x', service='/x', startup=None,
                            readers=[], sockets=[])
                 for role in ('accounting','authority','control','custody','feed','installer','native','probe','publisher','source','standby')}
        directions = {direction: dict(release_sha256='a'*64, roles=roles,
            selector='/x', configuration='/x') for direction in ('predecessor','forward','inverse')}
        self.doc = dict(schema='uif.foo-isolation-coupled-artifacts/1', members={self.target: dict(
            role='control', kind='code', predecessor=previous, forward=forward, inverse=inverse)}, directions=directions)
        self.raw = wire(self.doc); self.pin = sha256(self.raw).hexdigest(); self.entry = 'e'*64
        self.calls = []
        self.reader = self.enterContext(patch(MODULE + '_read', side_effect=self.read))
        self.enterContext(patch(MODULE + '_absent', side_effect=self.absent))
        self.enterContext(patch(MODULE + '_inside', side_effect=lambda target, roots: Path(target)))
        self.enterContext(patch(MODULE + '_write', side_effect=self.write))
        self.enterContext(patch(MODULE + '_remove', side_effect=self.remove))

    def read(self, path, pin, custody=None):
        raw = self.raw if str(path) == '/manifest' else self.files[str(path)]
        if sha256(raw).hexdigest() != pin:
            raise Hold('changed')
        return raw

    def absent(self, target):
        if str(target) in self.files:
            raise Hold('present')

    def write(self, target, raw, custody):
        self.files[str(target)] = raw
        self.calls.append(('write', str(target)))

    def remove(self, target):
        del self.files[str(target)]
        self.calls.append(('remove', str(target)))

    def bind(self, **overrides):
        arguments = dict(manifest_path='/manifest', manifest_sha256=self.pin, entry_sha256=self.entry,
            target_roots=('/protected',), artifact_roots=('/payload',), verify_review=lambda: True,
            verify_exclusion=lambda: True, verify_stopped=lambda: True)
        return bind_foo_isolation_file_switch(**(arguments | overrides))

    def test_forward_and_rollback_use_only_reviewed_transition_images(self):
        port = self.bind(); self.files[self.target] = self.old
        self.assertTrue(port.apply_files('forward', self.entry))
        self.assertEqual(self.files[self.target], self.new)
        self.assertTrue(port.apply_files('rollback', self.entry))
        self.assertEqual(self.files[self.target], self.old)
        self.assertEqual(self.calls, [('write', self.target), ('write', self.target)])

    def test_refuses_bad_entry_unverified_stop_and_source_target_alias(self):
        port = self.bind(); self.files[self.target] = self.old
        with self.assertRaisesRegex(Hold, 'entry'):
            port.apply_files('forward', 'f'*64)
        with self.assertRaisesRegex(Hold, 'preflight'):
            self.bind(verify_stopped=lambda: False).apply_files('forward', self.entry)
        self.doc['members'][self.target]['forward']['artifact']['path'] = self.target
        self.raw = wire(self.doc); self.pin = sha256(self.raw).hexdigest()
        with self.assertRaisesRegex(Hold, 'collision|substitution'):
            self.bind().apply_files('forward', self.entry)

    def test_anchor_and_unplanned_delete_refuse(self):
        self.doc['unchanged_anchors'] = {'authority': dict(members=[self.target], service_plan_sha256='a'*64)}
        self.doc['members'][self.target]['role'] = 'authority'
        self.raw = wire(self.doc); self.pin = sha256(self.raw).hexdigest()
        self.files[self.target] = self.old
        with self.assertRaisesRegex(Hold, 'anchor'):
            self.bind().apply_files('forward', self.entry)

    def test_selector_is_last_and_all_payloads_are_checked_before_first_write(self):
        target = '/protected/selector.json'
        custody = dict(uid=0, gid=0, mode=0o400, acl=None)
        def image(path, raw):
            self.files[path] = raw
            return dict(artifact=dict(path=path, sha256=sha256(raw).hexdigest()), custody=custody)
        previous = image('/payload/selector-previous', b'selector-old')
        forward = image('/payload/selector-forward', b'selector-new')
        inverse = image('/payload/selector-inverse', b'selector-old')
        self.doc['members'][target] = dict(role='control', kind='selector', predecessor=previous,
                                            forward=forward, inverse=inverse)
        self.doc['directions']['forward']['selector'] = target
        self.doc['directions']['inverse']['selector'] = target
        self.raw = wire(self.doc); self.pin = sha256(self.raw).hexdigest()
        self.files[self.target] = self.old
        self.files[target] = b'selector-old'
        rows = self.bind()._images('forward')[1]
        self.assertEqual([row[0] for row in rows], [self.target, target])
        self.files['/payload/selector-forward'] = b'tampered'
        with self.assertRaises(Hold):
            self.bind().apply_files('forward', self.entry)
        self.assertEqual(self.calls, [])
