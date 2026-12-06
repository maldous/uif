from hashlib import sha256
import hashlib
import importlib.util
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4
from unittest.mock import patch


MODULE = Path(__file__).parents[2] / "tools/delivery/render_foo_review_capacity.py"
SPEC = importlib.util.spec_from_file_location("render_foo_review_capacity", MODULE)
renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renderer)


class RenderFooReviewCapacityTest(unittest.TestCase):
    def test_tiny_fixture_changes_only_exact_guard(self):
        old = renderer._OLD.encode()
        raw = b"prefix\n" + old + b"\nsuffix\n"
        with patch.object(renderer, "TRUSTED_LEGACY_SHA256", sha256(raw).hexdigest()):
            rendered = renderer.render_review_capacity(raw, expected_sha256=sha256(raw).hexdigest())
        self.assertEqual(rendered.replace(renderer._NEW.encode(), old), raw)
        self.assertIn(b"readonly and binding['branch'] == 'develop'", rendered)
        self.assertIn(b"re.fullmatch(r'[0-9a-f]{40}',str(binding['head']))", rendered)

    def test_refuses_wrong_pin_or_nonunique_guard(self):
        raw = renderer._OLD.encode()
        with self.assertRaisesRegex(ValueError, "capacity_pin"):
            renderer.render_review_capacity(raw, expected_sha256="0" * 64)
        duplicate = raw + raw
        with patch.object(renderer, "TRUSTED_LEGACY_SHA256", sha256(duplicate).hexdigest()):
            with self.assertRaisesRegex(ValueError, "capacity_guard"):
                renderer.render_review_capacity(duplicate, expected_sha256=sha256(duplicate).hexdigest())

    def test_read_only_develop_preserves_existing_head_and_write_checks(self):
        definition = ('def check(binding, readonly):\n    ' + renderer._OLD).encode()
        python = {'valid_branch': lambda branch: branch == 'bugfix/example', 're': re,
                  'AdmissionError': ValueError}
        fingerprint = sha256(definition).hexdigest()
        with patch.object(renderer, 'TRUSTED_LEGACY_SHA256', fingerprint):
            exec(renderer.render_review_capacity(definition, expected_sha256=fingerprint), python)
        check = python['check']
        check({'branch': 'develop', 'head': 'a' * 40}, True)
        check({'branch': 'bugfix/example', 'head': 'a' * 40}, False)
        for branch, head, readonly in (
                ('develop', 'a' * 40, False), ('develop', 'invalid', True), ('main', 'a' * 40, True)):
            with self.subTest(branch=branch, head=head, readonly=readonly):
                with self.assertRaisesRegex(ValueError, 'invalid_source_identity'):
                    check({'branch': branch, 'head': head}, readonly)

    def test_trusted_local_artifact_when_available(self):
        artifact = Path("/opt/uif-stokowski/releases/2d2782862330fdc738ebce6d125a9e254ca80f44/capacity/symphony_capacity.py")
        if not artifact.is_file():
            self.skipTest("qualified local capacity artifact unavailable")
        raw = artifact.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), renderer.TRUSTED_LEGACY_SHA256)
        rendered = renderer.render_review_capacity(raw, expected_sha256=renderer.TRUSTED_LEGACY_SHA256)
        self.assertNotEqual(rendered, raw)
        self.assertEqual(rendered.replace(renderer._NEW.encode(), renderer._OLD.encode()), raw)



class CoreReviewCapacityTest(unittest.TestCase):
    def setUp(self):
        self.task = 'ordinary-review-' + '5' * 64
        self.checkpoint = {'issue': 'UIF-444', 'repo': 'maldous/uif', 'kind': 'git',
                           'state': 'independent-review', 'candidate': 'f' * 40,
                           'branch': 'stokowski/uif-444/' + uuid4().hex}
        self.raw = json.dumps(self.checkpoint, sort_keys=True).encode()
        self.binding = {'mode': 'native-review-read-only', 'owner': 'ordinary-reviewer',
                        'read_roots': ['/work'], 'write_roots': [], 'task_sha256': '1' * 64,
                        'source_sha256': sha256(self.raw).hexdigest(),
                        'head': self.checkpoint['candidate'], 'branch': self.checkpoint['branch']}

    def test_guard_needs_same_core_checkpoint_and_leaves_legacy_calls_unchanged(self):
        source = ('class Pool:\n' + renderer._ADMIT + '\n'
                  "        readonly = binding.get('mode') == 'native-review-read-only'\n"
                  '        ' + renderer._OLD + '\n').encode()
        pin = sha256(source).hexdigest()
        with patch.object(renderer, 'TRUSTED_LEGACY_SHA256', pin):
            render = renderer.render_core_review_capacity(source, expected_sha256=pin)
        ns = {'re': re, 'json': json, 'hashlib': hashlib, 'AdmissionError': ValueError,
              'valid_branch': lambda branch: branch == 'feature/existing'}
        exec(render, ns)
        pool = ns['Pool']()
        def admit(task, binding, checkpoint):
            pool.admit(task, binding, None, None, core_checkpoint_json=checkpoint)

        admit(self.task, self.binding, self.raw)
        admit(self.task, self.binding | {'branch': 'develop'}, None)
        admit(self.task, self.binding | {'branch': 'feature/existing', 'mode': 'writable'}, None)
        for task, changes, raw in (
                (self.task, {}, None), (self.task, {}, self.raw + b' '),
                ('legacy-review', {}, self.raw), (self.task, {'owner': 'other'}, self.raw),
                (self.task, {'mode': 'writable'}, self.raw), (self.task, {'write_roots': ['a']}, self.raw),
                (self.task, {'read_roots': ['/a', '/b']}, self.raw), (self.task, {'head': '0' * 40}, self.raw)):
            with self.subTest(task=task, changes=changes, current=raw is not None):
                with self.assertRaisesRegex(ValueError, 'invalid_source_identity'):
                    admit(task, self.binding | changes, raw)
        for changes in ({'issue': 'UIF-445'}, {'repo': 'maldous/OffMenu'}, {'kind': 'text'},
                        {'state': 'investigate'}, {'branch': 'stokowski/uif-444/' + '0' * 32},
                        {'branch': self.checkpoint['branch'] + '/tail'}):
            with self.subTest(checkpoint=changes):
                invalid = self.checkpoint | changes
                raw = json.dumps(invalid).encode()
                binding = self.binding | {'branch': invalid['branch'], 'source_sha256': sha256(raw).hexdigest()}
                with self.assertRaisesRegex(ValueError, 'invalid_source_identity'):
                    admit(self.task, binding, raw)

    def test_real_foo_module_creates_and_finishes_disposable_capacity_lease(self):
        artifact = Path('/opt/uif-stokowski/releases/2d2782862330fdc738ebce6d125a9e254ca80f44/'
                        'capacity/symphony_capacity.py')
        policy_file = Path('/etc/uif-stokowski/capacity-policy.json')
        if not artifact.is_file() or not policy_file.is_file():
            self.skipTest('requires the enrolled local Foo module and capacity policy')
        rendered = renderer.render_core_review_capacity(artifact.read_bytes(),
                                                        expected_sha256=renderer.TRUSTED_LEGACY_SHA256)
        ns = {'__file__': str(artifact)}
        exec(compile(rendered, '<disposable Foo capacity>', 'exec'), ns)
        policy = json.loads(policy_file.read_bytes())
        provider = {'available': True, 'route': 'codex-chatgpt', 'session_ceiling': 1,
                    'checked_at': time.time()}
        resources = policy['symphony']['default_resources']
        reserve = policy['host']
        host = {'cpu_millis': reserve['cpu_reserve'] * 1000 + resources['cpu_millis'],
                'available_memory_bytes': reserve['memory_reserve_bytes'] + resources['memory_bytes'],
                'available_disk_bytes': reserve['disk_reserve_bytes'] + resources['output_bytes']}
        with TemporaryDirectory() as work:
            binding = self.binding | {'read_roots': [work], 'resources': resources}
            pool = ns['Pool'](Path(work) / 'pool', policy)
            with self.assertRaisesRegex(ns['AdmissionError'], 'invalid_source_identity'):
                pool.admit(self.task, binding, provider, host)
            self.assertEqual(pool.status(), [])
            for expected_reuse in (False, True):
                row = pool.admit(self.task, binding, provider, host, core_checkpoint_json=self.raw)
                self.assertEqual((row['binding'], row['reused']), (binding, expected_reuse))
            self.assertEqual(len(pool.status()), 1)
            pool.finish(self.task, True, 'succeeded')
            self.assertEqual(pool.status()[0]['outcome'], 'succeeded')
