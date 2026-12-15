import asyncio
from hashlib import sha256
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_isolated_startup import _rehydrate_settlements, _restore_scoped_settlement_slot


try:
    from stokowski.orchestrator import Orchestrator
except ModuleNotFoundError:
    Orchestrator = None


@unittest.skipUnless(Orchestrator is not None, 'requires pinned Native Core')
class IsolatedSettlementStartupTests(unittest.TestCase):
    def test_second_core_reconcile_uses_normal_continuation_after_exact_rehydration(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace = root / 'UIF-1'
            state = workspace / '.stokowski'
            state.mkdir(parents=True)
            workspace.chmod(0o700)
            state.chmod(0o700)
            record = dict(issue_id='00000000-0000-4000-8000-000000000001', identifier='UIF-1',
                state='publish', run=1, target='done', event='complete', attempt=1,
                session_id='attempt-1', phase='transition', report=None, report_posted=False)
            raw = wire(record)
            (state / 'settlement.json').write_bytes(raw)
            (state / 'settlement.json').chmod(0o600)
            info = os.stat(workspace)
            row = dict(project='UIF', issue_id=record['issue_id'], issue_identifier='UIF-1',
                state_name='publish', attempt=1, session_id='attempt-1', status='settling',
                settlement_sha256=sha256(raw).hexdigest(),
                workspace_sha256=digest(dict(path=str(workspace), device=info.st_dev, inode=info.st_ino)))
            owner = Orchestrator(root / 'workflow.yaml', 'UIF')
            owner.workflow = SimpleNamespace(config=SimpleNamespace(
                workspace=SimpleNamespace(resolved_root=lambda: root)))
            _rehydrate_settlements(owner, [row])
            issue = SimpleNamespace(id=row['issue_id'])
            owner._last_issues[issue.id] = issue
            continuation = AsyncMock(return_value=False)
            owner._resume_settlement = continuation
            async def reconcile():
                await owner._reconcile()
                await owner._tasks[issue.id]
            asyncio.run(reconcile())
            continuation.assert_awaited_once_with(issue, owner.running[issue.id])

    def test_null_session_round_trip_retains_only_verified_settling_original(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace = root / 'UIF-2'
            state = workspace / '.stokowski'
            state.mkdir(parents=True)
            workspace.chmod(0o700)
            state.chmod(0o700)
            marker = {key: char * 64 for key, char in zip(
                ('attempt_id', 'scope_sha256', 'workspace_sha256'), 'abc')}
            record = dict(issue_id='00000000-0000-4000-8000-000000000002', identifier='UIF-2',
                state='investigate', attempt=1, session_id=None, kind='worker',
                phase='report-unknown', original_status='failed', scoped_author_delivery=True,
                scoped_author_original=marker, scope_sha256=marker['scope_sha256'],
                report_posted=False, report=None, result_text='', publication_event=None,
                event=None, target=None)
            raw = wire(record)
            (state / 'settlement.json').write_bytes(raw)
            (state / 'settlement.json').chmod(0o600)
            info = os.stat(workspace)
            row = dict(project='UIF', issue_id=record['issue_id'], issue_identifier='UIF-2',
                state_name='investigate', attempt=1, session_id=None, status='settling',
                settlement_sha256=sha256(raw).hexdigest(),
                workspace_sha256=digest(dict(path=str(workspace), device=info.st_dev, inode=info.st_ino)),
                scoped_author_original=marker, slot_held=True)
            owner = Orchestrator(root / 'workflow.yaml', 'UIF')
            owner.workflow = SimpleNamespace(config=SimpleNamespace(
                workspace=SimpleNamespace(resolved_root=lambda: root)))
            restored = _rehydrate_settlements(owner, [row])[0]
            self.assertEqual((restored.status, restored.session_id), ('settling', None))
            self.assertEqual((restored.report, restored.result_text, restored.report_posted,
                              restored.publication_event), (None, '', False, None))
            self.assertFalse(owner._tasks)
            from uif.stokowski_foo_isolated_startup import _preserve_scoped_originals
            issue = SimpleNamespace(id=row['issue_id'], identifier='UIF-2')
            owner._last_issues[issue.id] = issue
            owner._slot_held.add(issue.id)
            continuation = AsyncMock(return_value=True)
            owner._resume_settlement = continuation
            _preserve_scoped_originals(owner, (issue.id,))

            async def reconcile():
                for _ in range(2):
                    await owner._reconcile()
                    self.assertFalse(await owner._tasks[issue.id])
                continuation.assert_not_awaited()
                other = SimpleNamespace(id='ordinary')
                counterpart = SimpleNamespace(issue_id=other.id)
                self.assertTrue(await owner._resume_settlement(other, counterpart))
                continuation.assert_awaited_once_with(other, counterpart)

            with self.assertLogs('uif.native.observation', level='INFO') as events:
                asyncio.run(reconcile())
            self.assertEqual(len(events.output), 1)
            self.assertIn('scoped_slot_preserved', events.output[0])
            self.assertNotIn(issue.identifier, events.output[0])
            owner._release_slot(issue.id)
            self.assertFalse(owner._claim_slot(issue.id))
            self.assertFalse(owner._is_eligible(issue))
            self.assertFalse(owner._observe_terminal(issue, issue))
            self.assertIsNone(owner._dispatch(issue))
            self.assertIsNone(owner._schedule_retry(issue))
            self.assertEqual(owner._slot_held, {issue.id})
            self.assertEqual(owner.claimed, {issue.id})
            self.assertIs(owner.running[issue.id], restored)
            self.assertEqual((state / 'settlement.json').read_bytes(), raw)
            changed = dict(record, scope_sha256='d' * 64)
            (state / 'settlement.json').write_bytes(wire(changed))
            other = Orchestrator(root / 'workflow.yaml', 'UIF')
            other.workflow = owner.workflow
            with self.assertRaisesRegex(Hold, 'settlement'):
                _rehydrate_settlements(other, [row])


class ColdTickTests(unittest.IsolatedAsyncioTestCase):
    async def test_paused_then_unverified_then_owner_confirmed(self):
        from unittest.mock import patch
        from uif.stokowski_foo_isolated_startup import _gate_first_admitted_tick
        tick = AsyncMock()
        lane = SimpleNamespace(project_name='UIF', _tick=tick,
                               pool=SimpleNamespace(is_paused=lambda project: True))
        _gate_first_admitted_tick(lane)
        with patch('uif.stokowski_foo_writer_barrier.successor_ready', side_effect=[False, True]) as ready:
            await lane._tick()
            ready.assert_not_called()
            lane.pool.is_paused = lambda project: False
            await lane._tick()
            tick.assert_not_awaited()
            await lane._tick()
            await lane._tick()
            self.assertEqual(ready.call_count, 2)
            self.assertEqual(tick.await_count, 2)


class ScopedSettlementSlotTests(unittest.TestCase):
    projects = ('ANQR', 'CIX', 'CQ', 'Cloud', 'OffMenu', 'UIF')

    def owner(self, scoped_ids):
        class Pool:
            global_cap = len(ScopedSettlementSlotTests.projects)
            running_per_project = {'UIF': 1}
            paused = set(ScopedSettlementSlotTests.projects)

            def project_cap(self, project):
                return self.global_cap if project == 'UIF' else 1

            def is_paused(self, project):
                return project in self.paused

            def project_running(self, project):
                return self.running_per_project.get(project, 0)

            def total_running(self):
                return sum(self.running_per_project.values())

        failed = 'failed-original'
        owner = SimpleNamespace(project_name='UIF', pool=Pool(),
            running={issue_id: SimpleNamespace(status='settling', session_id=None)
                     for issue_id in scoped_ids},
            claimed={failed, *scoped_ids}, _slot_held={failed}, _tasks={}, retry_attempts={},
            _retry_timers={})
        return owner, SimpleNamespace(reservation=SimpleNamespace(issue_id=failed))

    def call(self, owner, rows, hold):
        pool_module = ModuleType('stokowski.pool')
        pool_module.ConcurrencyPool = type(owner.pool)
        with patch.dict(sys.modules, {'stokowski.pool': pool_module}):
            return _restore_scoped_settlement_slot(owner, rows, hold)

    def test_restores_authenticated_scoped_rows_as_paused_occupied_set(self):
        scoped = ('scoped-a', 'scoped-b')
        owner, hold = self.owner(scoped)
        rows = [dict(issue_id=issue_id, session_id=None, slot_held=True) for issue_id in scoped]
        self.assertEqual(self.call(owner, rows, hold), scoped)
        expected = {'failed-original', *scoped}
        self.assertEqual(owner._slot_held, expected)
        self.assertEqual(owner.pool.project_running('UIF'), len(expected))
        self.assertEqual(owner.pool.total_running(), len(expected))
        self.assertFalse(owner._tasks)
        self.assertFalse(owner.retry_attempts)

    def test_missing_or_false_slot_refuses_without_reclassifying_capacity(self):
        for row in (dict(issue_id='scoped-a', session_id=None),
                    dict(issue_id='scoped-a', session_id=None, slot_held=False)):
            with self.subTest(row=row):
                owner, hold = self.owner(('scoped-a',))
                with self.assertRaisesRegex(Hold, 'scoped_slot'):
                    self.call(owner, [row], hold)
                self.assertEqual(owner._slot_held, {'failed-original'})
                self.assertEqual(owner.pool.total_running(), len(owner._slot_held))
