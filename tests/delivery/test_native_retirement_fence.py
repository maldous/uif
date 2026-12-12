"""Offline checks at the Native reservation, dispatch and placement boundaries."""
import asyncio
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_detached_normal_launch_worker as native_fixture
import test_ordinary_provisioning_caller as workspace_fixture
import test_stokowski_scoped_author_launcher as scoped_fixture
from uif.handoff_store import Hold, wire
from uif import stokowski_foo_retirement_fence as fence
from uif import stokowski_normal_delivery_native as delivery
from uif.stokowski_cloudflare import launcher, ordinary_owner_dispatch, ordinary_provisioning_caller
from uif.stokowski_cloudflare.native_composition import NativeComposition


class NativeRetirementFenceTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory())
        lock = Path(scratch) / 'retirement'
        original = wire(dict(schema=fence.SCHEMA, installation_sha256='1' * 64,
                             release_sha256='2' * 64))
        lock.write_bytes(original)
        self.enterContext(patch.dict(os.environ, {fence.FILE_ENV: str(lock),
                                                  fence.PIN_ENV: sha256(original).hexdigest()}))
        # Real flock operations on a disposable regular file. Root custody is
        # checked by the fence's own tests and is unavailable in this fixture.
        self.enterContext(patch.object(fence, '_metadata', side_effect=lambda _, fd: os.fstat(fd)))

    def core(self):
        case = native_fixture.NormalLaunchAcceptance()
        case.addCleanup, case.enterContext = self.addCleanup, self.enterContext
        case.setUp()
        owner = case.owner
        owner.pool.available_for = lambda _: 1
        linear = SimpleNamespace(fetch_issue=AsyncMock(return_value=case.issue))
        owner._ensure_linear_client = lambda: linear
        owner.__class__ = type('GuardedOwner', (type(owner),), {})
        launcher._install_native_retirement_admission(type(owner))
        return owner, case.issue

    async def test_core_retries_original_after_reservation_and_dispatch_contention(self):
        owner, issue = self.core()
        owner.claimed.add(issue.id)
        owner._schedule_retry(issue, attempt_num=0, delay_ms=100_000, error='retained original')
        self.addCleanup(lambda: owner._consume_retry(issue.id))
        retry = owner.retry_attempts[issue.id]
        timer = owner._retry_timers[issue.id]
        with fence.retirement_lock(exclusive=True):
            self.assertFalse(owner._claim_slot('another'))
            await owner._handle_retry(issue.id, retry)
            self.assertFalse(owner._slot_held)
            self.assertFalse(owner._tasks)
            owner._ensure_linear_client().fetch_issue.assert_not_awaited()
        self.assertIs(owner.retry_attempts[issue.id], retry)
        self.assertIn(issue.id, owner.claimed)
        self.assertTrue(timer.cancelled())
        self.assertEqual(retry.error, 'retained original')

        # Ordinary polling reserves first, then invokes dispatch. If the
        # exclusive owner has just won the lock, release the provisional slot.
        self.assertTrue(owner._claim_slot(issue.id))
        with fence.retirement_lock(exclusive=True):
            self.assertIsNone(owner._dispatch(issue))
            self.assertFalse(owner._slot_held)
            self.assertFalse(owner._tasks)
            attempt = SimpleNamespace()
            self.assertFalse(await owner._resume_settlement(issue, attempt))
            self.assertFalse(hasattr(attempt, 'error'))
            self.assertFalse(await owner._handle_gate_responses())
            self.assertFalse(await owner._evict_terminal_gates())
            self.assertFalse(await owner._rebuild_gates_from_linear())
        self.assertIs(owner.retry_attempts[issue.id], retry)
        self.assertIn(issue.id, owner.claimed)

        entered, finish = asyncio.Event(), asyncio.Event()

        async def worker(*_):
            entered.set()
            await finish.wait()

        with patch.object(owner, '_run_worker', new=worker):
            await owner._handle_retry(issue.id, retry)
            task = owner._tasks[issue.id]
            try:
                await asyncio.wait_for(entered.wait(), 2)
                # Registration is protected, but a running provider task
                # does not own the short exclusion. The exclusive owner reads
                # the existing slot/task instead of waiting for completion.
                with fence.retirement_lock(exclusive=True):
                    self.assertIsNone(owner._dispatch(issue))
                    self.assertIn(issue.id, owner._slot_held)
                    self.assertIs(owner._tasks[issue.id], task)
                    self.assertFalse(task.done())
            finally:
                finish.set()
                await task
        self.assertNotIn(issue.id, owner.retry_attempts)

    async def test_registered_gate_waits_without_effect_and_pause_remains_effective(self):
        enter = AsyncMock(return_value='settled')
        gate = launcher._guard_native_effect(enter, wait=True)
        manager = SimpleNamespace(paused=True)
        manager.is_paused = lambda _: manager.paused

        def resume(owner, _):
            owner.paused = False
            return True

        def toggle(owner, _):
            owner.paused = not owner.paused
            return owner.paused

        resume = launcher._guard_native_resume(resume)
        toggle = launcher._guard_native_resume(toggle, toggle=True)
        with fence.retirement_lock(exclusive=True):
            task = asyncio.create_task(gate('retained-original'))
            await asyncio.sleep(0)
            enter.assert_not_awaited()
            self.assertFalse(resume(manager, 'UIF'))
            self.assertTrue(toggle(manager, 'UIF'))
            self.assertTrue(manager.paused)
            manager.paused = False
            self.assertTrue(toggle(manager, 'UIF'))
        self.assertEqual(await asyncio.wait_for(task, 2), 'settled')
        enter.assert_awaited_once_with('retained-original')
        self.assertTrue(resume(manager, 'UIF'))
        self.assertFalse(manager.paused)

    async def test_cold_restore_rejects_new_registration_and_retains_canceled_pending_read(self):
        composition = NativeComposition(SimpleNamespace(routes={}), '/unused')
        owner = type('Owner', (), {})()
        owner.project_name = 'UIF'
        owner.pool = SimpleNamespace(is_paused=lambda _: False)
        owner._uif_request_refill = Mock()
        issue = SimpleNamespace(id='issue')
        scope = '3' * 64
        proof = object()
        entered, finish = Event(), Event()

        def reader(*_):
            entered.set()
            if not finish.wait(3):
                raise AssertionError('restore fixture did not release reader')
            return proof

        composition.install_normal_delivery_reader(reader)
        with fence.retirement_lock(exclusive=True):
            self.assertFalse(composition.request_normal_delivery_restore(owner, issue, scope))
            self.assertFalse(composition._normal_delivery_restore_tasks)
            with patch.object(delivery, 'install') as install:
                with self.assertRaisesRegex(Hold, 'foo_retirement_fence_busy'):
                    composition.restore_normal_delivery(owner, issue, proof)
                install.assert_not_called()
        self.assertTrue(composition.request_normal_delivery_restore(owner, issue, scope))
        key = owner, issue.id, scope
        task = composition._normal_delivery_restore_tasks[key]
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            with fence.retirement_lock(exclusive=True):
                self.assertIs(composition._normal_delivery_restore_tasks[key], task)
        finally:
            finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 3)
        self.assertFalse(composition._normal_delivery_restore_tasks)
        owner._uif_request_refill.assert_not_called()

    def test_dashboard_counts_pending_restore_and_settlement_callbacks(self):
        native = scoped_fixture.ScopedAuthorLauncherTests()
        native.addCleanup = self.addCleanup
        native.setUp()
        owner = native.owner
        type(owner).get_state_snapshot = lambda _: {'counts': {'tracked_tasks': 2}}
        native.mount(assess_only=False)
        self.assertEqual(owner.get_state_snapshot()['counts']['tracked_tasks'], 2)
        native.lifecycle._normal_delivery_restore_tasks[(owner, native.issue.id, '3' * 64)] = object()
        native.lifecycle._ordinary_native_broker = SimpleNamespace(_settlement_events={
            (owner.project_name, 'same-project', 'original'): object(),
            ('another-project', 'other', 'other-original'): object(),
        })
        self.assertEqual(owner.get_state_snapshot()['counts']['tracked_tasks'], 4)

    async def test_workspace_ingress_excludes_before_lookup_and_until_placement_finishes(self):
        case = workspace_fixture.WorkspaceOwnerTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        plan = case.inputs.plan
        hint = launcher.OrdinaryAdmissionCandidate(plan.project, plan.attempt.scope.key.issue_id,
                                                     plan.attempt.scope_sha256)
        resolver = Mock(return_value=case.inputs)
        receive = ordinary_owner_dispatch.mount_workspace_intake(root=case.journal,
            workspace_roots={plan.project: case.target.parent}, resolve_reviewed=resolver)
        with fence.retirement_lock(exclusive=True):
            with self.assertRaisesRegex(Hold, 'foo_retirement_fence_busy'):
                receive(hint)
        resolver.assert_not_called()
        self.assertFalse(tuple(case.journal.iterdir()))

        entered, finish = Event(), Event()
        real_place = ordinary_provisioning_caller.place_prepared_workspace

        def place(*args):
            entered.set()
            if not finish.wait(3):
                raise AssertionError('placement fixture did not release workspace')
            return real_place(*args)

        with patch.object(ordinary_provisioning_caller, 'place_prepared_workspace', side_effect=place):
            worker = asyncio.create_task(asyncio.to_thread(receive, hint))
            waiter = asyncio.shield(worker)
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                waiter.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await waiter
                # Releasing a second concurrent participant does not drop
                # the placement thread's lock.
                with fence.shared_retirement_fence():
                    pass
                with self.assertRaisesRegex(Hold, 'foo_retirement_fence_busy'):
                    with fence.retirement_lock(exclusive=True):
                        self.fail('retired while a placement was in flight')
            finally:
                finish.set()
                result = await asyncio.wait_for(worker, 3)
        with fence.retirement_lock(exclusive=True):
            self.assertEqual(result['workspace']['inode'], case.target.stat().st_ino)
