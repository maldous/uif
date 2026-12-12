"""Synthetic adapter tests; no helper effects, host reads or service commands."""
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_foo_release_owner import FooReleaseOwner, ReleaseInputs, _pin
from uif.stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from uif.stokowski_foo_normal_install_handoff import Active, Intent, Locator, Prepared, OutcomeUnknown
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


class ReleaseOwnerTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'installer.lock').touch(mode=0o600)
        self.store = ProtectedInstallOriginals(root)
        self.prior = Active(ControlProcessIdentity(11, '1'*32), '1'*40, '1'*64, None, '2'*64, '3'*64)
        self.selected = Active(ControlProcessIdentity(12, '2'*32), '2'*40, '4'*64, _pin(b'selection'), '6'*64, '7'*64)
        self.intent = Intent(Locator('a'*32, 'b'*64, 'c'*64), Prepared(
            '2'*40, '4'*64, '8'*64, '9'*64, '3'*40, 'a'*64, 'b'*64,
            self.selected.selection_sha256, '6'*64, '7'*64, self.prior))
        self.inputs = ReleaseInputs(root/'apply_foo_dynamic_release.py', '1'*64,
                                    root/'bundle', '2'*64, root/'baseline', '3'*64)
        self.owner = FooReleaseOwner(originals=self.store, inputs=self.inputs,
            verify_prepared=Mock(return_value=True), verify_sealed_claim=Mock(return_value=True),
            observe_active=Mock(return_value=self.prior))
        self.helper = Mock()
        self.helper.process.return_value = {'MainPID':'11', 'InvocationID':'1'*32}
        self.baseline = {'holds': {'synthetic': True}}
        self.phases = dict.fromkeys(('intent', 'stopped', 'files', 'started', 'terminal'))
        for method, value in (('_helper', self.helper), ('_inputs', (self.baseline, []))):
            stub = patch.object(self.owner, method, return_value=value)
            stub.start()
            self.addCleanup(stub.stop)
        stub = patch.object(self.owner, '_phases', side_effect=lambda *args: dict(self.phases))
        stub.start()
        self.addCleanup(stub.stop)
        stub = patch('uif.stokowski_foo_release_owner.subprocess.run')
        self.run = stub.start()
        self.addCleanup(stub.stop)
        with self.store.lock(self.intent.locator):
            self.store.create_intent(self.intent)

    def complete(self):
        binding, operation = self.owner._binding(self.intent)
        self.store._write(self.intent.locator, 'release-' + self.intent.locator.operation + '.json', binding)
        process = {'MainPID':'12', 'InvocationID':'2'*32}
        self.phases.update(intent={'manifest_sha256':self.inputs.manifest_sha256,
            'baseline_sha256':self.inputs.baseline_sha256, 'action':'apply',
            'predecessor':{'MainPID':'11', 'InvocationID':'1'*32}, 'holds':self.baseline['holds']},
            stopped={'process':{'MainPID':'0', 'InvocationID':''}},
            files={'manifest_sha256':self.inputs.manifest_sha256}, started={'process':process},
            terminal={'status':'installed-paused', 'operation_id':operation,
                'manifest_sha256':self.inputs.manifest_sha256,
                'baseline_sha256':self.inputs.baseline_sha256,
                'holds':self.baseline['holds'], 'process':process})
        self.helper.process.return_value = process
        self.owner.observe_active.return_value = self.selected

    def test_success_is_derived_from_independent_complete_phases(self):
        with self.store.lock(self.intent.locator):
            self.complete()
            row = self.owner.read_release_original(self.intent)
            self.assertEqual(row['selected'], asdict(self.selected))
            self.owner.release_transaction(self.intent)
        self.run.assert_not_called()

    def test_successful_exit_without_original_is_unknown_and_never_replayed(self):
        with self.store.lock(self.intent.locator):
            for _ in range(2):
                with self.assertRaises(OutcomeUnknown):
                    self.owner.release_transaction(self.intent)
        self.assertEqual(self.run.call_count, 1)
        argv = self.run.call_args.args[0]
        self.assertEqual(argv[:3], ['/usr/bin/python3', '-I', str(self.inputs.helper)])
        self.assertEqual(argv[-2:], ['--action', 'apply'])

    def test_held_refusal_never_runs_or_reserves(self):
        self.helper.live.side_effect = ValueError('active execution exists')
        with self.store.lock(self.intent.locator):
            with self.assertRaisesRegex(ValueError, 'active execution'):
                self.owner.release_transaction(self.intent)
            self.assertIsNone(self.store._read(self.intent.locator, 'release-' + self.intent.locator.operation + '.json'))
        self.run.assert_not_called()

    def test_missing_seal_or_claim_refuses(self):
        self.owner.verify_sealed_claim.return_value = False
        with self.store.lock(self.intent.locator), self.assertRaises(Hold):
            self.owner.release_transaction(self.intent)
        self.run.assert_not_called()

    def test_missing_phase_does_not_become_success(self):
        with self.store.lock(self.intent.locator):
            self.complete()
            self.phases['files'] = None
            with self.assertRaises(OutcomeUnknown):
                self.owner.release_transaction(self.intent)
        self.run.assert_not_called()

    def test_foreign_operation_and_later_invocation_refused(self):
        with self.store.lock(self.intent.locator):
            self.complete()
            self.phases['terminal']['operation_id'] = 'f'*64
            with self.assertRaises(Hold):
                self.owner.read_release_original(self.intent)
            self.complete()
            self.owner.observe_active.return_value = replace(self.selected,
                process=ControlProcessIdentity(13, '3'*32))
            with self.assertRaises(Hold):
                self.owner.read_release_original(self.intent)

    def test_lost_reply_is_not_retried(self):
        self.run.side_effect = TimeoutError('synthetic')
        with self.store.lock(self.intent.locator):
            for _ in range(2):
                with self.assertRaises(OutcomeUnknown):
                    self.owner.release_transaction(self.intent)
        self.assertEqual(self.run.call_count, 1)

    def test_changed_checkpoint_changes_operation_identity(self):
        with self.store.lock(self.intent.locator):
            _, first = self.owner._binding(self.intent)
            changed = replace(self.intent, prepared=replace(self.intent.prepared, checkpoint_sha256='f'*64))
            with self.assertRaises(Hold):
                self.owner._binding(changed)
            self.assertEqual(len(first), 64)

    def test_enrolled_digest_name_and_shared_owner(self):
        from uif.stokowski_foo_release_owner import bind_dynamic_publish_installer
        def bind(suffix):
            return bind_dynamic_publish_installer(
                inputs=replace(self.inputs, helper=self.inputs.helper.with_name(
                    f'apply_foo_dynamic_release.{suffix}.py')),
                verify_release_inputs=self.owner.verify_prepared, originals=self.store,
                fence=Mock(), read_current=Mock(), observe_active=self.owner.observe_active)
        with patch('uif.stokowski_foo_install_owner_ports.bind_enrolled_publish_installer') as enroll:
            with self.assertRaisesRegex(Hold, 'foo_release_helper'):
                bind('2'*12)
            enroll.assert_not_called()
            bind(self.inputs.helper_sha256[:12])
            kwargs = enroll.call_args.kwargs
            owner = kwargs['release_transaction'].__self__
            self.assertIs(owner, kwargs['read_release_original'].__self__)
            self.assertIs(owner.originals, self.store)
            self.assertIs(owner.observe_active, kwargs['observe_active'])

    def test_restore_before_helper_terminal_keeps_same_install_original(self):
        from threading import Event
        restored = Event()
        with self.store.lock(self.intent.locator):
            self.complete()
            terminal = self.phases.pop('terminal')
            self.phases['terminal'] = None
            # While inside the existing helper startup wait the original is
            # incomplete. Only the authenticated restore may run at this point.
            def restore(intent, active):
                self.assertEqual((intent, active), (self.intent, self.selected))
                with self.assertRaises(OutcomeUnknown):
                    self.owner.read_release_original(intent)
                restored.set()
            self.owner.bind_started_restore(restore)
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1) as pool:
                child = pool.submit(restored.wait, 2)
                self.owner._restore_during_start(self.intent, self.helper, terminal['operation_id'],
                                                 self.baseline, [], child)
                self.assertTrue(child.result())
            self.phases['terminal'] = terminal
            self.assertEqual(self.owner.read_release_original(self.intent)['selected'], asdict(self.selected))
            self.owner.release_transaction(self.intent)
        self.run.assert_not_called()

    def test_changed_started_invocation_never_restores(self):
        from concurrent.futures import Future
        restore = Mock()
        self.owner.bind_started_restore(restore)
        with self.store.lock(self.intent.locator):
            self.complete()
            terminal = self.phases.pop('terminal')
            self.phases['terminal'] = None
            self.helper.process.return_value = {'MainPID': '33', 'InvocationID': 'a'*32}
            with self.assertRaises(Hold):
                self.owner._restore_during_start(self.intent, self.helper, terminal['operation_id'],
                                                 self.baseline, [], Future())
        restore.assert_not_called()
