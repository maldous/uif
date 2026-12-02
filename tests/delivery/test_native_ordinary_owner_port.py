"""Offline exercise of the native candidate-to-enrolled-owner seam."""
from dataclasses import asdict
import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_ordinary_provisioning as provisioning_fixture
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import launcher
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.native_provisioned_assignments import verify_record


class NativeOrdinaryOwnerPortTest(unittest.IsolatedAsyncioTestCase):
    def setup_native(self, *, port=None):
        fixture = provisioning_fixture.OrdinaryProvisioningTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        plan = fixture.plan
        valid = SimpleNamespace(id=plan.attempt.scope.key.issue_id, identifier=plan.issue_identifier,
                                title='Read only', state='Ready', blocked_by=[], scope='e' * 64)
        held = SimpleNamespace(id='00000000-0000-0000-0000-000000000009', identifier='UIF-9',
                               title='Held original', state='Todo', blocked_by=[], scope='9' * 64)
        liar = SimpleNamespace(id='00000000-0000-0000-0000-000000000010', identifier='UIF-10',
                               title='Receipt but no publication', state='Ready', blocked_by=[], scope='8' * 64)
        gated = SimpleNamespace(id='00000000-0000-0000-0000-000000000011', identifier='UIF-11',
                                title='Management hold', state='Ready', blocked_by=[held], scope='7' * 64)

        plan_stage = SimpleNamespace(type='agent', runner='codex', permission_mode='plan',
                                     session='fresh', hooks=None, admission_review=False, publication=False)
        decisions = []
        dispatch_spy = Mock()

        class Owner:
            def __init__(self, project='UIF'):
                self.project_name = project
                self.pool = SimpleNamespace(is_paused=lambda _: self.paused)
                self.paused = False
                self.stop_called = False
                self._input_hold_repairs = {}
                self._issue_state_runs = {}
                self._issue_current_state = {}
                self.issues = [held, liar, gated, valid]
                self.full = False
                self.after_refresh = None

            async def _tick(self):
                for issue in self.issues:
                    await self._refresh_management_holds([issue], snapshots={issue.id:(issue, [])})
                    decisions.append((issue.id, self._is_eligible(issue)))
                    if self.after_refresh is not None:
                        entered, release = self.after_refresh
                        self.after_refresh = None
                        entered.set()
                        await release.wait()

            async def stop(self):
                self.stop_called = True

            async def _refresh_management_holds(self, candidates, *, snapshots=None):
                if candidates[0] is gated:
                    self._input_hold_repairs[gated.id] = 'existing hold'

            def _entry_state_for(self, issue):
                return 'investigate'

            def _states_for(self, issue):
                return {'investigate': plan_stage}

            def _has_slot(self):
                return not self.full, None

            def _is_eligible(self, issue):
                return not bool(issue.blocked_by)

            _dispatch = dispatch_spy
            _run_worker = AsyncMock()

        composition = NativeComposition(SimpleNamespace(routes={}), '/unused')
        from uif.stokowski_cloudflare.stock_codex import StockCodexBinding
        composition.managed_codex = StockCodexBinding.__new__(StockCodexBinding)
        original_reader = Mock()
        composition.selected = original_reader

        def protected_record():
            return verify_record(fixture.filename.read_bytes(), valid.id,
                schema=provisioning_fixture.module.PROVISIONING_SCHEMA, limit=65536,
                identity=fixture.native, epoch=2, workspace_id=plan.attempt.scope.key.workspace_id)

        def readback(project, issue_id, sha):
            if project != 'UIF' or issue_id != valid.id or sha != valid.scope or not fixture.filename.exists():
                return {}
            return protected_record()['admissions']

        composition.ordinary_admissions = readback
        original_reader.side_effect = lambda *args: bool(readback(args[0], args[1].id, args[2]))
        orchestration = SimpleNamespace(Orchestrator=Owner,
            MultiOrchestrator=type('Multi', (), {'start': AsyncMock()}), logger=Mock(),
            state_key=lambda x: x.lower())
        policy = dict(provider_mode='codex', projects=['UIF'], accounts=dict(zip(launcher.PROJECTS, (d * 32 for d in 'abcde'))), admissions={})
        original = Owner._refresh_management_holds
        self.enterContext(patch.object(launcher, '_protected_json', return_value=policy))
        self.enterContext(patch.object(launcher, 'install_native_runner'))
        launcher.configure(SimpleNamespace(), orchestration, SimpleNamespace(scope=lambda x: x.scope),
            policy=Path('/unused'), database=fixture.workspace / 'budget.sqlite',
            authority_lifecycle=composition, ordinary_owner_admission=port)
        return fixture, Owner, decisions, (held, liar, gated, valid), protected_record, original, dispatch_spy

    async def test_fresh_candidate_uses_owner_publication_and_only_existing_readback_admits(self):
        hints = []
        async def owner_port(hint):
            hints.append(hint)
            candidate = asdict(hint)
            self.assertEqual(set(candidate), {'project', 'issue_id', 'scope_sha256'})
            if hint.issue_id == held.id:
                raise Hold('fixture_original_held')
            if hint.issue_id == liar.id:
                return {'admitted':True, 'workspace':'/untrusted/fake'}
            self.assertEqual(candidate, {'project':'UIF','issue_id':valid.id,'scope_sha256':valid.scope})
            # Exercise the real owner writer behind the fixture's separate
            # Control transport; the native caller cannot supply owner inputs.
            fixture.publish()
            return None

        fixture, Owner, decisions, issues, protected_record, _, dispatch_spy = self.setup_native(port=owner_port)
        held, liar, gated, valid = issues
        owner = Owner()
        self.assertTrue(owner._uif_fresh_ordinary_candidate(valid))
        self.assertFalse(owner._is_eligible(valid))
        self.assertFalse(owner._uif_fresh_ordinary_candidate(gated))
        await owner._tick()
        await asyncio.sleep(0)
        self.assertEqual([hint.issue_id for hint in hints], [held.id, liar.id, valid.id])
        # The advisory owner call no longer gates the same intake tick; the
        # candidate is evaluated before its protected owner readback completes.
        self.assertEqual(decisions, [(held.id,False),(liar.id,False),(gated.id,False),(valid.id,False)])
        self.assertEqual(fixture.calls.count('/v1/grant'), 1)
        actual = protected_record()
        self.assertEqual(actual['assignment']['workspace_binding']['device'], fixture.path.stat().st_dev)
        self.assertEqual(actual['assignment']['workspace_binding']['inode'], fixture.path.stat().st_ino)
        self.assertEqual(actual['grant_sha256'], digest(fixture.original.body()['grant']))
        self.assertFalse(owner._uif_fresh_ordinary_candidate(valid))
        dispatch_spy.assert_not_called()

        hints.clear()
        await owner._tick()
        await asyncio.sleep(0)
        self.assertEqual([hint.issue_id for hint in hints], [held.id, liar.id])
        self.assertEqual(fixture.calls.count('/v1/grant'), 1)
        hints.clear()
        owner.paused = True
        await owner._tick()
        await Owner('Future')._tick()
        owner.paused = False
        owner.full = True
        await owner._tick()
        self.assertEqual(hints, [])

    async def test_uninjected_seam_does_not_patch_native_or_publish(self):
        fixture, Owner, decisions, _, _, original, _ = self.setup_native()
        self.assertIs(Owner._refresh_management_holds, original)
        await Owner()._tick()
        self.assertTrue(all(not bound for _, bound in decisions))
        self.assertEqual(fixture.calls, [])
        self.assertFalse(fixture.filename.exists())

    async def test_batched_advisory_uses_one_ordered_owner_notification_and_no_singleton_fallback(self):
        batches = []

        async def owner_port(hint):
            self.fail('A paired batch port must not send singleton fallbacks')

        async def notify_batch(hints):
            batches.append(hints)
            raise Hold('authority_unavailable')

        owner_port.batch = notify_batch
        fixture, Owner, decisions, issues, _, _, dispatch_spy = self.setup_native(port=owner_port)
        held, liar, gated, valid = issues
        await Owner()._tick()
        await asyncio.sleep(0)
        self.assertEqual([[hint.issue_id for hint in batch] for batch in batches],
                         [[held.id, liar.id, valid.id]])
        self.assertEqual(decisions, [(issue.id, False) for issue in (held, liar, gated, valid)])
        self.assertEqual(fixture.calls, [])
        dispatch_spy.assert_not_called()

    async def test_blocked_advisory_does_not_starve_later_candidates(self):
        blocked = asyncio.Event()
        seen = []

        async def owner_port(hint):
            seen.append(hint.issue_id)
            if hint.issue_id == held.id:
                await blocked.wait()

        fixture, Owner, decisions, issues, _, _, _ = self.setup_native(port=owner_port)
        held, _, _, valid = issues
        owner = Owner()
        await asyncio.wait_for(owner._tick(), timeout=0.2)
        await asyncio.sleep(0)

        self.assertEqual([issue_id for issue_id, _ in decisions],
                         [held.id, issues[1].id, issues[2].id, valid.id])
        # A blocked first FIFO entry does not stop the intake loop from
        # examining later rows, but it does correctly hold later sends.
        self.assertEqual(set(seen), {held.id})
        self.assertFalse(fixture.filename.exists())

        blocked.set()
        await asyncio.sleep(0)
        self.assertEqual(set(seen), {held.id, issues[1].id, valid.id})
        await owner.stop()

    async def test_two_owner_scans_share_one_physical_notification(self):
        active = 0
        maximum = 0
        seen = []

        async def owner_port(hint):
            nonlocal active, maximum
            active += 1
            maximum = max(maximum, active)
            seen.append(hint.issue_id)
            await asyncio.sleep(0.01)
            active -= 1

        fixture, Owner, _, issues, _, _, _ = self.setup_native(port=owner_port)
        first = Owner()
        second = Owner()
        second.issues = [SimpleNamespace(
            id='00000000-0000-0000-0000-000000000012', identifier='UIF-12',
            title='Second owner', state='Todo', blocked_by=[], scope='c' * 64)]

        await asyncio.gather(first._tick(), second._tick())
        await asyncio.sleep(0.1)
        self.assertEqual(maximum, 1)
        self.assertEqual(len(seen), 4)
        await first.stop()
        await second.stop()

    async def test_notification_waits_for_all_competing_intake_ticks(self):
        seen = []
        first_entered = asyncio.Event()
        second_entered = asyncio.Event()
        release_first = asyncio.Event()
        release_second = asyncio.Event()

        async def owner_port(hint):
            seen.append(hint.issue_id)

        _, Owner, _, issues, _, _, dispatch_spy = self.setup_native(port=owner_port)
        first = Owner()
        second = Owner()
        second.issues = [SimpleNamespace(
            id='00000000-0000-0000-0000-000000000012', identifier='UIF-12',
            title='Second owner', state='Todo', blocked_by=[], scope='c' * 64)]
        first.after_refresh = (first_entered, release_first)
        second.after_refresh = (second_entered, release_second)

        first_tick = asyncio.create_task(first._tick())
        await asyncio.wait_for(first_entered.wait(), timeout=0.2)
        second_tick = asyncio.create_task(second._tick())
        await asyncio.wait_for(second_entered.wait(), timeout=0.2)
        self.assertEqual(seen, [])

        release_first.set()
        await first_tick
        await asyncio.sleep(0)
        self.assertEqual(seen, [])

        release_second.set()
        await second_tick
        await asyncio.sleep(0)
        self.assertEqual(len(seen), 4)
        dispatch_spy.assert_not_called()
        await first.stop()
        await second.stop()

    async def test_stop_drops_unsent_deferred_notification(self):
        entered = asyncio.Event()
        release = asyncio.Event()
        seen = []

        async def owner_port(hint):
            seen.append(hint.issue_id)

        _, Owner, _, _, _, _, dispatch_spy = self.setup_native(port=owner_port)
        owner = Owner()
        owner.after_refresh = (entered, release)
        tick = asyncio.create_task(owner._tick())
        await asyncio.wait_for(entered.wait(), timeout=0.2)
        await owner.stop()
        release.set()
        await tick
        await asyncio.sleep(0)
        self.assertTrue(owner.stop_called)
        self.assertEqual(seen, [])
        dispatch_spy.assert_not_called()

    async def test_later_tick_waits_for_released_cohort_before_refreshing(self):
        seen = []
        cohort_started = asyncio.Event()
        cohort_release = asyncio.Event()
        first_entered = asyncio.Event()
        second_entered = asyncio.Event()
        later_entered = asyncio.Event()
        release_first = asyncio.Event()
        release_second = asyncio.Event()
        release_later = asyncio.Event()

        async def owner_port(hint):
            seen.append(hint.issue_id)
            if not cohort_started.is_set():
                cohort_started.set()
                await cohort_release.wait()
                raise Hold('bounded_cohort_hold')

        _, Owner, _, _, _, _, dispatch_spy = self.setup_native(port=owner_port)
        first = Owner()
        second = Owner()
        later = Owner()
        second.issues = [SimpleNamespace(
            id='00000000-0000-0000-0000-000000000012', identifier='UIF-12',
            title='Second owner', state='Todo', blocked_by=[], scope='c' * 64)]
        later.issues = [SimpleNamespace(
            id='00000000-0000-0000-0000-000000000013', identifier='UIF-13',
            title='Later owner', state='Todo', blocked_by=[], scope='b' * 64)]
        first.after_refresh = (first_entered, release_first)
        second.after_refresh = (second_entered, release_second)
        later.after_refresh = (later_entered, release_later)

        first_tick = asyncio.create_task(first._tick())
        await asyncio.wait_for(first_entered.wait(), timeout=0.2)
        second_tick = asyncio.create_task(second._tick())
        await asyncio.wait_for(second_entered.wait(), timeout=0.2)
        release_first.set()
        await first_tick
        release_second.set()
        await second_tick
        await asyncio.wait_for(cohort_started.wait(), timeout=0.2)

        later_tick = asyncio.create_task(later._tick())
        await asyncio.sleep(0)
        self.assertFalse(later_entered.is_set())

        cohort_release.set()
        await asyncio.wait_for(later_entered.wait(), timeout=0.2)
        release_later.set()
        await later_tick
        self.assertTrue(seen)
        dispatch_spy.assert_not_called()
        await first.stop()
        await second.stop()
        await later.stop()

    async def test_stop_waits_for_active_and_drops_same_owner_queue(self):
        started = asyncio.Event()
        release = asyncio.Event()
        seen = []

        async def owner_port(hint):
            seen.append(hint.issue_id)
            if hint.issue_id == held.id:
                started.set()
                await release.wait()

        fixture, Owner, _, issues, _, _, _ = self.setup_native(port=owner_port)
        held, later, _, _ = issues
        first = Owner()
        second = Owner()
        second_issue = SimpleNamespace(
            id='00000000-0000-0000-0000-000000000013', identifier='UIF-13',
            title='Other owner', state='Todo', blocked_by=[], scope='b' * 64)
        second.issues = [second_issue]

        await first._tick()
        await asyncio.wait_for(started.wait(), timeout=0.2)
        stopping = asyncio.create_task(first.stop())
        await asyncio.sleep(0)
        self.assertFalse(stopping.done())

        release.set()
        await stopping
        await second._tick()
        await asyncio.sleep(0.05)

        self.assertTrue(first.stop_called)
        self.assertNotIn(later.id, seen)
        self.assertIn(second_issue.id, seen)
        self.assertFalse(fixture.filename.exists())
        await second.stop()
