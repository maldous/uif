from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, decode, wire
from uif.stokowski_foo_activation_owner import FooActivationOwner
from uif.stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from uif.stokowski_foo_normal_install_handoff import Active, Intent, Locator, OutcomeUnknown, Prepared
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


class ActivationOwnerTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'installer.lock').touch(mode=0o600)
        self.store = ProtectedInstallOriginals(self.root)
        self.prior = Active(ControlProcessIdentity(11, '1'*32), '1'*40, '1'*64, None, '2'*64, '3'*64)
        self.target = Active(ControlProcessIdentity(12, '2'*32), '2'*40, '4'*64, '5'*64, '6'*64, '7'*64)
        self.intent = Intent(Locator('a'*32, 'b'*64, 'c'*64), Prepared(
            '2'*40, '4'*64, '8'*64, '9'*64, '3'*40, 'a'*64, 'b'*64,
            '5'*64, '6'*64, '7'*64, self.prior))
        self.active = self.prior
        self.calls = 0
        self.lose = False
        self.original = self.root / 'release-original.json'
        with self.store.lock(self.intent.locator):
            self.store.create_intent(self.intent)
        self.patch = patch('uif.stokowski_foo_activation_owner.bind_control_systemd_identity',
                           return_value=lambda: self.active.process)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.owner = self.bind()

    def read(self, intent):
        return decode(self.original.read_bytes()) if self.original.exists() else None

    def transaction(self, intent):
        self.calls += 1
        self.active = self.target
        self.original.write_bytes(wire({'schema': 'uif.foo-release-activation-original/1',
            'intent': asdict(intent), 'selection_original_sha256': intent.prepared.selection_sha256,
            'selected': asdict(self.target)}))
        if self.lose:
            raise TimeoutError('synthetic lost reply')

    def bind(self):
        return FooActivationOwner(originals=self.store, native_unit='synthetic.service',
            observe_active=lambda: self.active, release_transaction=self.transaction,
            read_release_original=self.read)

    def test_activation_and_reconstructed_owner_read_original_without_repeating(self):
        with self.store.lock(self.intent.locator):
            self.assertEqual(self.owner.activate(self.intent), self.target)
            self.assertEqual(self.bind().activate(self.intent), self.target)
            self.assertEqual(self.owner.observe_activation_original(self.intent), self.target)
        self.assertEqual(self.calls, 1)

    def test_lost_reply_reconciles_after_owner_restart_without_activation(self):
        self.lose = True
        with self.store.lock(self.intent.locator):
            with self.assertRaises(OutcomeUnknown):
                self.owner.activate(self.intent)
            self.assertEqual(self.bind().activate(self.intent), self.target)
        self.assertEqual(self.calls, 1)

    def test_reservation_without_original_never_replays(self):
        with self.store.lock(self.intent.locator):
            self.store._write(self.intent.locator, 'activation-attempt-' + self.intent.locator.operation + '.json',
                {'schema': 'uif.foo-activation-attempt/1', 'intent': asdict(self.intent)})
            with self.assertRaises(OutcomeUnknown):
                self.owner.activate(self.intent)
        self.assertEqual(self.calls, 0)

    def test_health_without_original_is_not_activation(self):
        self.active = self.target
        with self.store.lock(self.intent.locator):
            self.assertIsNone(self.owner.observe_activation_original(self.intent))

    def test_later_process_restart_does_not_relabel_original(self):
        with self.store.lock(self.intent.locator):
            self.owner.activate(self.intent)
            self.active = replace(self.target, process=ControlProcessIdentity(13, '3'*32))
            with self.assertRaisesRegex(Hold, 'observed_process_changed'):
                self.owner.observe_activation_original(self.intent)
        self.assertEqual(self.calls, 1)

    def test_foreign_selection_original_refused(self):
        with self.store.lock(self.intent.locator):
            self.owner.activate(self.intent)
            row = self.read(self.intent)
            row['selection_original_sha256'] = 'f'*64
            self.original.write_bytes(wire(row))
            with self.assertRaisesRegex(Hold, 'release_original'):
                self.owner.observe_activation_original(self.intent)

    def test_missing_running_release_authority_is_explicit(self):
        missing = FooActivationOwner(originals=self.store, native_unit='synthetic.service',
                                     observe_active=lambda: self.active)
        with self.store.lock(self.intent.locator):
            with self.assertRaisesRegex(Hold, 'commit_normal_upgrade'):
                missing.activate(self.intent)
        self.assertEqual(self.calls, 0)

    def test_success_reply_without_release_original_is_unknown_and_never_retried(self):
        def reply_only(intent):
            self.calls += 1
            self.active = self.target
            return self.target
        self.owner._transaction = reply_only
        with self.store.lock(self.intent.locator):
            with self.assertRaises(OutcomeUnknown):
                self.owner.activate(self.intent)
            with self.assertRaises(OutcomeUnknown):
                self.bind().activate(self.intent)
        self.assertEqual(self.calls, 1)

    def test_wrong_live_closure_refused_even_with_same_systemd_process(self):
        with self.store.lock(self.intent.locator):
            self.owner.activate(self.intent)
            self.active = replace(self.target, entry_sha256='f'*64)
            with self.assertRaisesRegex(Hold, 'observed_process_changed'):
                self.owner.observe_activation_original(self.intent)

    def test_prepared_intent_cannot_change_before_effect(self):
        changed = replace(self.intent, prepared=replace(self.intent.prepared, recipe_sha256='f'*64))
        with self.store.lock(self.intent.locator):
            with self.assertRaisesRegex(Hold, 'owner_intent'):
                self.owner.activate(changed)
        self.assertEqual(self.calls, 0)
