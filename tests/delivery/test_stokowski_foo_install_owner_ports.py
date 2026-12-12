from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

import test_stokowski_foo_normal_install_handoff as fixture
from uif.handoff_store import Hold
from uif.stokowski_foo_install_owner_ports import (
    ProtectedInstallOriginals, bind_active_publish_effect_fence, bind_bounded_started_native_readback,
)


class ProtectedOwnerPorts(TestCase):
    def setUp(self):
        self.fixture = fixture.Regression()
        self.fixture.addCleanup = self.addCleanup
        self.fixture.setUp()
        self.__dict__.update({k: v for k, v in vars(self.fixture).items() if not k.startswith("_")})
        self.create = self.fixture.activate
        lock = self.path / "installer.lock"
        lock.touch(mode=0o600)
        self.journal = ProtectedInstallOriginals(self.path)
        self.bound_fence = Mock(return_value=True)
        self.native = Mock(return_value=True)
        self.ports = replace(self.ports, originals=self.journal, activate=self.activate,
                             observe_active=lambda: self.fixture.active,
                             rehydrate=self.rehydrate(self.bound_fence))

    def activate(self, intent):
        self.intent = intent
        self.fixture.journal = self.journal
        return self.create(intent)

    def run_candidate(self):
        self.fixture.ports = self.ports
        return self.fixture.run_candidate()

    def rehydrate(self, freeze):
        return bind_bounded_started_native_readback(originals=self.journal,
            verify_restarted_publish=self.native, read_current=lambda _: self.proof,
            read_frozen_current=freeze)

    def test_actual_shelf_round_trip_native_preimage_and_successor(self):
        original = self.run_candidate()
        expected = self.native.call_args.args[0]
        self.assertEqual((expected.previous, expected.selected), (self.prior.process, self.target.process))
        self.assertEqual(expected.checkpoint_sha256, self.prepared.checkpoint_sha256)
        self.assertEqual(expected.publish_attempt_id, self.proof.claim.attempt_id)
        self.assertEqual(self.bound_fence.call_count, 2)
        self.assertEqual(original, self.run_candidate())
        self.native.assert_called_once()
        self.assertTrue((self.path / f"install-{self.op}.json").is_file())

    def test_no_freeze_means_no_native_read_and_no_completed_record(self):
        rehydrate = self.rehydrate(None)
        with self.assertRaisesRegex(Hold, "active_claim_fence_unavailable"):
            with self.journal.lock(self._create_original_intent().locator):
                rehydrate(self.intent, self.target)
        self.native.assert_not_called()
        self.assertFalse((self.path / f"install-{self.op}.json").exists())

    def _create_original_intent(self):
        self.ports = replace(self.ports, verify_effect_fence=Mock(return_value=False))
        from uif.stokowski_foo_normal_install_handoff import Intent, Locator, _canonical
        from uif.stokowski_normal_terminal_completion import continuation_fingerprint
        from uif.handoff_store import digest
        self.intent = Intent(Locator(self.op, continuation_fingerprint(self.proof),
                                     digest(_canonical(self.proof, self.canonical))), self.prepared)
        with self.journal.lock(self.intent.locator):
            self.journal.create_intent(self.intent)
        return self.intent

    def test_shelf_refuses_contended_destination_and_different_original(self):
        intent = self._create_original_intent()
        other = ProtectedInstallOriginals(self.path)
        with self.journal.lock(intent.locator):
            with self.assertRaisesRegex(Hold, "owner_busy"):
                with other.lock(replace(intent.locator, operation="f" * 32)):
                    self.fail("a different issue cannot install concurrently on this destination")
            with self.assertRaisesRegex(Hold, "owner_readback"):
                self.journal.create_intent(replace(intent, prepared=replace(self.prepared, recipe_sha256="0" * 64)))

    def test_missing_enrolled_freeze_refuses_before_install_intent_or_activation(self):
        verify = bind_active_publish_effect_fence(read_current=lambda _: self.proof,
                                                  read_frozen_current=None)
        self.ports = replace(self.ports, verify_effect_fence=verify)
        with self.assertRaisesRegex(Hold, "active_claim_fence_unavailable"):
            self.run_candidate()
        self.assertFalse(hasattr(self, "intent"))
        self.assertEqual([p.name for p in self.path.iterdir()], ["installer.lock"])
        self.assertEqual(self.fixture.installs, 0)
        self.native.assert_not_called()
