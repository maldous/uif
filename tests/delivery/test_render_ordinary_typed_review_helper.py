from contextlib import ExitStack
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

    def retirement_broker(self):
        rendered = helper.render_ordinary_typed_review_helper(**self.inputs(), retirement_only=True)
        broker = types.ModuleType('_uif_retirement_broker_fixture')
        self.enterContext(unittest.mock.patch.dict(sys.modules, {broker.__name__: broker}))
        exec(compile(rendered['package_files']['role_broker.py'], '<exact retirement candidate>', 'exec'),
             broker.__dict__)
        return rendered, broker

    def test_detached_retirement_only_wrapper_and_action_cannot_launch(self):
        from unittest.mock import patch

        inputs = self.inputs()
        legacy = helper.render_ordinary_typed_review_helper(**inputs)
        rendered, broker = self.retirement_broker()
        self.assertNotEqual(rendered['wrapper'], legacy['wrapper'])
        self.assertIn(b'case "$1" in retire)', rendered['wrapper'])
        self.assertNotIn(b'in start|observe|cancel)', rendered['wrapper'])
        self.assertIn(b'in start|observe|cancel)', legacy['wrapper'])
        self.assertEqual(legacy, helper.render_ordinary_typed_review_helper(**inputs, retirement_only=False))
        for action in ('start', 'observe', 'cancel'):
            with self.subTest(action=action), patch.object(broker, '_handle_original') as normal:
                with self.assertRaises(broker.LaunchHold):
                    broker._handle({}, action, '0'*64, typed_only=True)
                normal.assert_not_called()

    def test_retirement_confirms_same_namespace_dead_kernel_process(self):
        import subprocess
        from unittest.mock import patch

        _, broker = self.retirement_broker()
        child = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'],
                                 stdin=subprocess.PIPE)
        try:
            owner = {'unit': 'stokowski-foo.service', 'uid': 1000, 'boot_id': broker._boot(),
                     'pid_namespace': os.stat('/proc/self/ns/pid').st_ino, 'pid': child.pid,
                     'start_ticks': broker._start_ticks(child.pid)}
            self.assertFalse(broker._review_prior_exited(owner))
            for changed in ({'boot_id': 'untrusted'}, {'pid_namespace': 0}, {'uid': 0}):
                with self.subTest(owner=changed), self.assertRaises(broker.LaunchHold):
                    broker._review_prior_exited(owner | changed)
            with patch.object(os, 'pidfd_open', side_effect=PermissionError()):
                with self.assertRaises(PermissionError):
                    broker._review_prior_exited(owner)
            child.stdin.close()
            child.wait(timeout=10)
            self.assertTrue(broker._review_prior_exited(owner))
        finally:
            if not child.stdin.closed:
                child.stdin.close()
            child.wait(timeout=10)

    def test_atomic_retirement_races_original_reservation_without_overwriting_it(self):
        from concurrent.futures import ThreadPoolExecutor
        from tempfile import TemporaryDirectory
        from threading import Barrier
        from unittest.mock import patch

        _, broker = self.retirement_broker()
        request = types.SimpleNamespace(digest='a'*64)
        with TemporaryDirectory() as work:
            custody = Path(work)
            slot_root = custody / 'runtime/ordinary-review'
            slot_root.mkdir(parents=True)
            # Substitute only this unprivileged fixture's root-owned stage
            # parent. Renameat2, fsync and both publications use real files.
            check = broker._dir
            def fixture_dir(path, uid, forbidden):
                self.assertEqual((path, uid, forbidden), (custody, 0, 0o022))
                return check(path, os.geteuid(), forbidden)

            with patch.object(broker, '_dir', side_effect=fixture_dir):
                for index in range(8):
                    slot = slot_root / str(index)
                    slot.mkdir(mode=0o700)
                    directory = broker._RetirementDirectory.open(self.enterContext(ExitStack()), slot, os.getuid())
                    witness = slot / '.role-helper'
                    barrier = Barrier(2)
                    def start_original():
                        barrier.wait(5)
                        try:
                            broker._publish_reservation(witness, broker._reservation(request))
                        except FileExistsError:
                            pass
                    def retire_original():
                        barrier.wait(5)
                        broker._publish_retirement(directory, request, directory.check_name)
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        jobs = [pool.submit(start_original), pool.submit(retire_original)]
                        for job in jobs:
                            job.result(5)
                    result = (witness / 'reservation.json').read_bytes()
                    terminal = witness / 'terminal.json'
                    if result == broker._wire(broker._reservation(request)):
                        self.assertFalse(terminal.exists())
                    else:
                        self.assertEqual(result, broker._wire(broker._reservation(
                            request, decision=broker.CANCEL_BEFORE_START)))
                        self.assertEqual(terminal.read_bytes(), broker._wire(broker._cancel_terminal(request)))
                    before = {path.name: path.read_bytes() for path in witness.iterdir()}
                    broker._publish_retirement(directory, request, directory.check_name)
                    self.assertEqual(before, {path.name: path.read_bytes() for path in witness.iterdir()})

    def test_retirement_rechecks_the_open_directory_after_publication(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        _, broker = self.retirement_broker()
        request = types.SimpleNamespace(digest='a'*64)
        with TemporaryDirectory() as work, ExitStack() as stack:
            custody = Path(work)
            slot = custody / 'runtime/ordinary-review/slot'
            slot.mkdir(parents=True, mode=0o700)
            directory = broker._RetirementDirectory.open(stack, slot, os.getuid())
            witness = slot / '.role-helper'
            actual_lstat = Path.lstat
            replacement = custody / 'replacement'
            replacement.mkdir(mode=0o700)

            # Present a changed name-to-inode mapping only during final
            # validation. The fixture always writes to its own opened slot.
            def named_identity(path):
                if path == slot and witness.exists():
                    return actual_lstat(replacement)
                return actual_lstat(path)

            actual_dir = broker._dir
            def fixture_dir(path, owner, forbidden):
                self.assertEqual((path, owner), (custody, 0))
                return actual_dir(path, os.getuid(), forbidden)

            system = broker._linux()
            def checked_rename(number, parent, source, target_fd, target, flags):
                self.assertEqual((target_fd, target, flags), (directory.fd, b'.role-helper', 1))
                return system.syscall(number, parent, source, target_fd, target, flags)

            with (patch.object(Path, 'lstat', named_identity),
                  patch.object(broker, '_dir', side_effect=fixture_dir),
                  patch.object(broker, '_linux', return_value=types.SimpleNamespace(syscall=checked_rename)),
                  self.assertRaisesRegex(broker.LaunchHold, 'ordinary_retirement_directory_changed')):
                broker._publish_retirement(directory, request, directory.check_name)
            self.assertTrue((witness / 'terminal.json').is_file())
            self.assertFalse((replacement / '.role-helper').exists())
