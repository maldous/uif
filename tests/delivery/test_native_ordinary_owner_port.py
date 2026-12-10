"""Offline exercise of the native candidate-to-enrolled-owner seam."""
from dataclasses import asdict
import asyncio
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_ordinary_provisioning as provisioning_fixture
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import launcher
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.native_provisioned_assignments import verify_record


class NativeOrdinaryOwnerPortTest(unittest.IsolatedAsyncioTestCase):
    def setup_native(self, *, port=None, retained_probe=None, yield_refresh=False):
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
                self.retry_attempts = {}
                self.comments = {}
                self.issues = [held, liar, gated, valid]
                self.full = False

            async def _tick(self):
                for issue in self.issues:
                    snapshot = (issue, self.comments.get(issue.id, []))
                    await self._refresh_management_holds([issue], snapshots={issue.id: snapshot})
                    decisions.append((issue.id, self._is_eligible(issue)))

            async def stop(self):
                self.stop_called = True

            async def _refresh_management_holds(self, candidates, *, snapshots=None):
                if yield_refresh:
                    await asyncio.sleep(0)
                if candidates[0] is gated:
                    self._input_hold_repairs[gated.id] = 'existing hold'

            def _entry_state_for(self, issue):
                return 'investigate'

            def _states_for(self, issue):
                return {'investigate': plan_stage}

            def _has_slot(self):
                return not self.full, None

            def _intake_snapshot_custody(self, issue_id):
                return (None, None, False, None, self._issue_current_state.get(issue_id),
                        self._issue_state_runs.get(issue_id), self._input_hold_repairs.get(issue_id))

            def _settlement_path(self, issue):
                return fixture.workspace / issue.identifier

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
        if retained_probe is not None:
            composition.retained_ordinary_claim_hold_probe = retained_probe
        self.composition = composition
        original_reader.side_effect = lambda *args: bool(readback(args[0], args[1].id, args[2]))
        orchestration = SimpleNamespace(Orchestrator=Owner,
            MultiOrchestrator=type('Multi', (), {'start': AsyncMock()}), logger=Mock(),
            state_key=lambda x: x.lower(), parse_latest_tracking=lambda comments: next(iter(comments), None))
        policy = dict(provider_mode='codex', projects=['UIF'], accounts=dict(zip(launcher.PROJECTS, (d * 32 for d in 'abcde'))), admissions={})
        original = Owner._refresh_management_holds
        self.enterContext(patch.object(launcher, '_protected_json', return_value=policy))
        self.enterContext(patch.object(launcher, 'install_native_runner'))
        launcher.configure(SimpleNamespace(), orchestration, SimpleNamespace(scope=lambda x: x.scope),
            policy=Path('/unused'), database=fixture.workspace / 'budget.sqlite',
            authority_lifecycle=composition, ordinary_owner_admission=port)
        return fixture, Owner, decisions, (held, liar, gated, valid), protected_record, original, dispatch_spy

    async def test_owner_publication_wakes_native_tick_without_waiting_for_poll(self):
        for lost_ack in (False, True):
            with self.subTest(lost_ack=lost_ack):
                hints = []

                async def owner_port(hint):
                    hints.append(hint)
                    fixture.publish()
                    if lost_ack:
                        raise TimeoutError('owner committed before reply was lost')

                fixture, Owner, decisions, issues, _, _, _ = self.setup_native(port=owner_port)
                owner = Owner()
                valid = issues[-1]
                owner.issues = [valid]
                await owner._tick()
                # No second caller tick: the authoritative assignment readback
                # after notification must wake existing native intake itself.
                for _ in range(10):
                    if (valid.id, True) in decisions:
                        break
                    await asyncio.sleep(0)
                self.assertIn((valid.id, True), decisions)
                self.assertEqual(len(hints), 1)
                self.assertEqual(fixture.calls.count('/v1/grant'), 1)
                await owner.stop()

    async def test_transport_ack_without_assignment_does_not_schedule_a_poll_loop(self):
        hints = []

        async def owner_port(hint):
            hints.append(hint)
            return {'admitted': True}

        fixture, Owner, decisions, issues, _, _, _ = self.setup_native(port=owner_port)
        owner = Owner()
        owner.issues = [issues[-1]]
        await owner._tick()
        for _ in range(5):
            await asyncio.sleep(0)
        self.assertEqual(len(decisions), 1)
        self.assertEqual(len(hints), 1)
        self.assertEqual(fixture.calls, [])
        await owner.stop()

    async def test_refill_wake_during_scan_is_coalesced_into_a_following_scan(self):
        async def owner_port(hint):
            return None

        _, Owner, decisions, issues, _, _, _ = self.setup_native(port=owner_port)
        owner = Owner()
        owner.issues = [issues[-1]]
        started, release, scanned_again = asyncio.Event(), asyncio.Event(), asyncio.Event()
        refresh = Owner._refresh_management_holds
        scans = 0

        async def hold_first_scan(bound_owner, candidates, *, snapshots=None):
            nonlocal scans
            scans += 1
            if scans == 1:
                started.set()
                await release.wait()
            else:
                scanned_again.set()
            return await refresh(bound_owner, candidates, snapshots=snapshots)

        Owner._refresh_management_holds = hold_first_scan
        owner._uif_request_refill()
        await asyncio.wait_for(started.wait(), 0.5)
        owner._uif_request_refill()
        owner._uif_request_refill()
        release.set()
        await asyncio.wait_for(scanned_again.wait(), 0.5)
        await owner.stop()
        self.assertEqual(scans, 2)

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

    async def test_todo_replaces_only_the_unstarted_backlog_entry(self):
        seen = []
        notified = asyncio.Event()

        async def owner_port(hint):
            seen.append(hint.issue_id)
            notified.set()

        fixture, Owner, _, issues, _, _, dispatch_spy = self.setup_native(port=owner_port)
        held, liar, _, valid = issues
        owner = Owner()
        owner.issues = [held, liar, valid]
        fixture.path.rmdir()
        for issue in owner.issues:
            issue.state = 'Backlog'
            owner._issue_current_state[issue.id] = 'assess'
            owner._issue_state_runs[issue.id] = 1
        owner.comments[held.id] = [{'type': 'state', 'state': 'assess', 'run': 1}]
        owner._settlement_path(liar).mkdir()

        await owner._tick()
        self.assertEqual(seen, [])
        for issue in owner.issues:
            issue.state = 'Todo'
        await owner._tick()
        await asyncio.wait_for(notified.wait(), timeout=0.2)
        await owner.stop()

        self.assertEqual(seen, [valid.id])
        self.assertEqual(owner._issue_current_state,
                         {held.id: 'assess', liar.id: 'assess', valid.id: 'investigate'})
        self.assertEqual(fixture.calls, [])
        dispatch_spy.assert_not_called()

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

    async def test_batched_advisory_coalesces_candidates_when_each_refresh_yields(self):
        """The real scanner awaits per issue; that must not defeat batching."""
        batches = []

        async def owner_port(hint):
            self.fail('A paired batch port must not send singleton fallbacks')

        async def notify_batch(hints):
            batches.append(hints)

        owner_port.batch = notify_batch
        _, Owner, _, issues, _, _, _ = self.setup_native(port=owner_port, yield_refresh=True)
        held, liar, gated, valid = issues
        await Owner()._tick()
        await asyncio.sleep(0)

        self.assertEqual([[hint.issue_id for hint in batch] for batch in batches],
                         [[held.id, liar.id, valid.id]])

    async def test_batched_advisory_chunks_more_than_sixteen_after_one_tick(self):
        batches = []

        async def owner_port(hint):
            self.fail('A paired batch port must not send singleton fallbacks')

        async def notify_batch(hints):
            batches.append(hints)

        owner_port.batch = notify_batch
        _, Owner, _, _, _, _, _ = self.setup_native(port=owner_port, yield_refresh=True)
        owner = Owner()
        owner.issues = [SimpleNamespace(
            id=f'00000000-0000-0000-0000-{number:012d}', identifier=f'UIF-{number}',
            title='Eligible', state='Todo', blocked_by=[], scope=f'{number:064x}',
        ) for number in range(101, 118)]

        await owner._tick()
        await asyncio.sleep(0)

        self.assertEqual([len(batch) for batch in batches], [16, 1])
        self.assertEqual([hint.issue_id for batch in batches for hint in batch],
                         [issue.id for issue in owner.issues])

    async def test_tick_boundary_batch_rechecks_local_eligibility_before_send(self):
        batches = []

        async def owner_port(hint):
            self.fail('A paired batch port must not send singleton fallbacks')

        async def notify_batch(hints):
            batches.append(hints)

        owner_port.batch = notify_batch
        fixture, Owner, _, _, _, _, dispatch_spy = self.setup_native(
            port=owner_port, yield_refresh=True)
        owner = Owner()
        await owner._tick()
        # Tick collection does not authorize a later send: the existing drain
        # must independently reject an owner that lost local capacity before
        # the first UDS notification, without creating a grant/effect.
        owner.full = True
        await asyncio.sleep(0)

        self.assertEqual(batches, [])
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

    async def test_historical_claim_read_yields_and_hold_is_scoped_to_its_scan(self):
        loop = asyncio.get_running_loop()
        reading = asyncio.Event()
        fresh_notified = asyncio.Event()
        release_read = Event()
        seen = []

        def prepare(project, identifier, scope):
            if (project, identifier, scope) != ('UIF', held.id, held.scope):
                return None

            def read():
                loop.call_soon_threadsafe(reading.set)
                release_read.wait()
                return True

            return read

        async def owner_port(hint):
            seen.append(hint.issue_id)
            if hint.issue_id == valid.id:
                fresh_notified.set()

        fixture, Owner, decisions, issues, _, _, dispatch_spy = self.setup_native(
            port=owner_port, retained_probe=prepare)
        held, _, _, valid = issues
        owner = Owner()
        owner.issues = [valid, held]
        readback = Mock(wraps=self.composition.ordinary_admissions)
        self.composition.ordinary_admissions = readback
        scan = asyncio.create_task(owner._tick())
        try:
            await asyncio.wait_for(reading.wait(), timeout=2)
            await asyncio.wait_for(fresh_notified.wait(), timeout=2)
            self.assertFalse(scan.done())
        finally:
            release_read.set()
            await scan

        self.assertEqual(seen, [valid.id])
        self.assertEqual(decisions, [(valid.id, False), (held.id, False)])
        self.assertNotIn(('UIF', held.id, held.scope), [call.args for call in readback.call_args_list])
        owner._is_eligible(held)
        self.assertIn(('UIF', held.id, held.scope), [call.args for call in readback.call_args_list])
        self.assertEqual(fixture.calls, [])
        dispatch_spy.assert_not_called()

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

        await second._tick()
        release.set()
        await stopping
        await asyncio.sleep(0.05)

        self.assertTrue(first.stop_called)
        self.assertNotIn(later.id, seen)
        self.assertIn(second_issue.id, seen)
        self.assertFalse(fixture.filename.exists())
        await second.stop()
