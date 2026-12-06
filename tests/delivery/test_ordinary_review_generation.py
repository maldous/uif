"""Bind retirement to one boot, PID namespace, and installed service owner."""
import os
import shutil
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch
from uuid import UUID

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_review_generation import CoreReviewGenerationCustody


class CoreReviewGenerationTest(TestCase):
    def test_cross_boot_and_pid_namespace_refuse_before_pid_lookup(self):
        custody = CoreReviewGenerationCustody(os.getpid)
        # Only the Unix role is simulated outside Foo. All proc evidence is local.
        with patch.object(os, 'getresuid', return_value=(1000,) * 3):
            owner = custody.current()
            old_boot = str(UUID(int=UUID(owner['boot_id']).int ^ 1))
            for other in ({'boot_id': old_boot}, {'pid_namespace': owner['pid_namespace'] + 1}):
                with self.subTest(changed=other), patch.object(os, 'pidfd_open') as pidfd:
                    with self.assertRaisesRegex(Hold, 'ordinary_core_generation_uncertain'):
                        custody.certified_death({**owner, **other})
                    pidfd.assert_not_called()

    def test_same_uid_outside_installed_main_process_is_refused(self):
        custody = CoreReviewGenerationCustody(lambda: os.getpid() + 1)
        with patch.object(os, 'getresuid', return_value=(1000,) * 3):
            with self.assertRaisesRegex(Hold, 'ordinary_core_generation_custody'):
                custody.current()


class CertifiedRetryAuthorTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import test_current_core_review_certified_retirement as recovery

        case = self.case = recovery.CertifiedCoreReviewRetirementTest()
        case.addCleanup = self.addCleanup
        case.addAsyncCleanup = self.addAsyncCleanup
        case.enterContext = self.enterContext
        await case.asyncSetUp()

    async def test_cold_owner_returns_only_original_bytes_after_certified_terminal(self):
        import test_current_core_review_certified_retirement as recovery

        case = self.case
        fixture = case.fixture
        fixture.save_settlement({**fixture.author, 'fixture_note': 'x' * (130 * 1024)})
        before = (fixture.workspace / recovery.SETTLEMENT).read_bytes()
        before_checkpoint = (fixture.workspace / recovery.fixtures.publication.BINDING).read_bytes()
        request, _, _, _, stop = case.start_original_process()
        stop()
        source = fixture.records / (request.original() + '.core-author-settlement')
        self.assertEqual(source.stat().st_mode & 0o777, 0o600)
        self.assertEqual(source.read_bytes(), before)
        checkpoint = fixture.records / (request.original() + '.core-checkpoint')
        self.assertEqual(checkpoint.read_bytes(), before_checkpoint)
        owner = case.native_owner()
        self.assertIsNone(owner.read_core_retry_author(request, route=fixture.route))
        self.assertIsNone(owner.read_core_retry_checkpoint(request, route=fixture.route))
        runner = owner.lookup_core_review(request, route=fixture.route)
        slot = fixture.slots / runner['slot']
        identity = recovery.decode((slot / 'core-owner-generation.json').read_bytes())
        self.assertEqual((identity['slot_dev'], identity['slot_ino']), (slot.stat().st_dev, slot.stat().st_ino))
        moved = slot.with_name('moved-slot')
        slot.rename(moved)
        shutil.copytree(moved, slot)
        self.assertNotEqual(slot.stat().st_ino, moved.stat().st_ino)
        with self.assertRaisesRegex(Hold, 'ordinary_core_generation_record'):
            owner.retire_core_review(request, route=fixture.route)
        with self.assertRaisesRegex(Hold, 'ordinary_core_generation_record'):
            owner.lookup_core_review(request, route=fixture.route)
        self.assertFalse((slot / 'core-owner-retirement.json').exists())
        shutil.rmtree(slot)
        moved.rename(slot)
        port, calls, _ = case.start_passive_transport(owner, lose_ack=False)
        self.assertTrue(await port.retire_unstarted(request))

        # Recreate the owner once more. All inputs now come from protected
        # records and the original Pool row, independently of process memory.
        cold = case.native_owner()
        with patch.object(cold, '_hold_fence', side_effect=AssertionError('Retry read took launch lock')):
            self.assertEqual(cold.read_core_retry_author(request, route=fixture.route), before)
            self.assertEqual(cold.read_core_retry_checkpoint(request, route=fixture.route), before_checkpoint)
            checkpoint.write_bytes(before_checkpoint + b' ')
            with self.assertRaisesRegex(Hold, 'ordinary_core_retry_original'):
                cold.read_core_retry_checkpoint(request, route=fixture.route)
            checkpoint.unlink()
            self.assertIsNone(cold.read_core_retry_checkpoint(request, route=fixture.route))
            source.write_bytes(before + b' ')
            with self.assertRaisesRegex(Hold, 'ordinary_core_retry_original'):
                cold.read_core_retry_author(request, route=fixture.route)
            source.unlink()
            self.assertIsNone(cold.read_core_retry_author(request, route=fixture.route))
        self.assertTrue(all(action in {'observe', 'retire'} for action, _ in calls))

    async def test_intent_only_crash_retains_original_without_retirement_or_readmission(self):
        import test_current_core_review_certified_retirement as recovery
        import test_current_core_review_process_recovery as processes

        case = self.case
        fixture = case.fixture
        persist = recovery.pool_owner._retain_handoff_original

        def stop_after_intent(directory, name, raw, limit):
            handle = persist(directory, name, raw, limit)
            if name.endswith('.core-generation-intent'):
                os._exit(74)
            return handle

        async def stop_before_slot():
            reservation = await fixture.capture()
            intent = fixture.review_intent()
            fixture.save_settlement(intent)
            port = recovery.guarded.GuardedNativeReviewPort(
                fixture.route, fixture.profile.fingerprint(), case.forbidden, case.forbidden,
                core_pool_owner=case.native_owner(),
            )
            sender = await recovery.guarded.reserve_guarded_native_review(
                recovery.fixtures.publication, fixture.stage, fixture.choice, reservation, port,
            )
            with patch.object(recovery.pool_owner, '_retain_handoff_original', side_effect=stop_after_intent):
                await sender.invoke(fixture.model_call(lambda fields:
                    fixture.save_settlement({**intent, 'guarded_review_request': fields})))

        processes.CurrentCoreReviewProcessRecoveryTest.worker_exit(self, stop_before_slot, 74)
        retained = recovery.fixtures.publication.read(fixture.workspace, recovery.SETTLEMENT)
        fields = retained['guarded_review_request']
        request = recovery.guarded.GuardedNativeReviewRequest(**{**fields, 'turn': recovery.TurnKey(**fields['turn'])})
        generation = fixture.records / (request.original() + '.core-generation-intent')
        exact = generation.read_bytes()
        slot = fixture.slots / recovery.decode(exact)['slot']
        owner = case.native_owner()
        with patch.object(owner, '_hold_fence', side_effect=AssertionError('Unexpected launch lock')):
            self.assertIsNone(owner.lookup_core_review(request, route=fixture.route))
            self.assertIsNone(owner.retire_core_review(request, route=fixture.route))
            self.assertIsNone(owner.read_core_retry_author(request, route=fixture.route))
        self.assertEqual(generation.read_bytes(), exact)
        self.assertFalse(slot.exists())
        self.assertEqual(fixture.events(), [])
