"""Offline Core restart admission; this never proves a live authority reclaim.

The real stopped-before-provider generation3 authorization is covered by the
Authority history tests. Here only external tracker rows and the final worker
body are fixtures: actual Core stop, historical hydration, detached retry holds,
shared pool and dispatch establish that no old custody needs to be erased.
"""
import asyncio
from types import MethodType
import unittest

from stokowski.models import RetryEntry, RunAttempt
from stokowski.orchestrator import Orchestrator
from stokowski.pool import ConcurrencyPool
from uif.stokowski_cloudflare.retained_retry_holds import restore_detached_retry_holds
import test_stokowski_native_intake_scope as intake_fixture
A,B=intake_fixture.A,intake_fixture.B


class RetainedRestartSlotTests(unittest.IsolatedAsyncioTestCase):
 async def test_cold_seven_results_and_two_retries_leave_one_fresh_scoped_slot(self):
  fx=intake_fixture.ActualColdHydrationTests();await fx.asyncSetUp();self.addCleanup(fx.doCleanups)
  owner=fx.owner
  # The observed generation2 has no persisted provider/settlement original.
  # Real stop joins the process-local task; it does not reset its counters.
  old=type(owner)(fx.root/'old-workflow.yaml','UIF',pool=ConcurrencyPool(global_cap=64,per_project_caps={'UIF':1}))
  failed=RunAttempt(A,'UIF-1382',state_name='investigate',status='failed')
  old.running[A]=failed;old.claimed.add(A);self.assertTrue(old._claim_slot(A))
  done=asyncio.create_task(asyncio.sleep(0));await done;old._tasks[A]=done
  await old.stop()
  self.assertEqual(old._tasks,{})
  self.assertEqual(old.pool.project_running('UIF'),1,'stop must not masquerade as a counter reset')
  self.assertIs(old.running[A],failed)
  self.assertFalse((fx.root/'UIF-1382/.stokowski/settlement.json').exists())
  self.assertEqual(owner.pool.total_running(),0)
  rows=[dict(issue_id='d0d35a9f-14a9-44f2-b863-a3bb2009ecfc',issue_identifier='UIF-1359',
             attempt=110,error='paused',session_id=None,state_name=None,status=None),
        dict(issue_id='f342400e-718f-4ef8-81c2-f11914e804a7',issue_identifier='UIF-1381',
             attempt=87,error='paused',session_id=None,state_name=None,status=None)]
  restore_detached_retry_holds(owner,rows,project='UIF',retry_entry=RetryEntry)
  retries=dict(owner.retry_attempts)
  # Actual scope wrapper hydrates all seven files before returning only1382/3.
  await owner._tick();await asyncio.gather(*owner._tasks.values())
  retained=dict(owner.running);self.assertEqual(len(retained),7)
  self.assertEqual(owner.pool.total_running(),0);self.assertEqual(owner._slot_held,set())
  self.assertEqual(owner.retry_attempts,retries);self.assertEqual(owner._retry_timers,{})
  other_holds={'OffMenu','CIX','CQ','ANQR','Cloud'}
  for project in other_holds:owner.pool.pause(project)
  owner.pool.resume('UIF')
  owner._claim_slot=MethodType(Orchestrator._claim_slot,owner)
  owner._dispatch=MethodType(Orchestrator._dispatch,owner)
  entered=asyncio.Event();park=asyncio.Event()
  async def worker(issue,attempt):entered.set();await park.wait()
  owner._run_worker=worker
  await owner._tick();await asyncio.wait_for(entered.wait(),1)
  self.assertEqual(owner.pool.project_running('UIF'),1)
  self.assertEqual(owner.pool.total_running(),1);self.assertEqual(owner._slot_held,{A})
  self.assertIn(A,owner.running);self.assertNotIn(B,owner.running)
  for key,attempt in retained.items():self.assertIs(owner.running[key],attempt)
  self.assertEqual(owner.retry_attempts,retries);self.assertEqual(owner._retry_timers,{})
  self.assertEqual(owner.pool.paused,other_holds)
  self.assertEqual({path:path.read_bytes() for path in fx.before},fx.before)
  self.assertEqual(owner.ledger.path.read_bytes(),fx.ledger_before)
  fx.settlement_effect.assert_not_awaited();owner._transition.assert_not_awaited()
  fx.reader.post_comment.assert_not_awaited();fx.reader.update_issue_state.assert_not_awaited()
  task=owner._tasks[A];task.cancel()
  with self.assertRaises(asyncio.CancelledError):await task
