import asyncio
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from uif.handoff_store import digest, wire
from uif.stokowski_foo_isolated_startup import _rehydrate_settlements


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
