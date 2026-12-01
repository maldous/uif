"""The stock sender must reserve before Native creates a worker Task."""

import asyncio
from contextlib import suppress
from datetime import UTC, datetime
from types import SimpleNamespace
import unittest

from uif.stokowski_cloudflare.budget import BudgetRefused
from uif.stokowski_cloudflare.launcher import _handoff_stock_dispatch_reservation
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute


class StockCodexDispatchReservationTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 2, tzinfo=UTC)
        self.binding = StockCodexBinding.__new__(StockCodexBinding)
        self.binding.route = StockCodexRoute('fixture-model', 'fixture-user', 'pro')
        self.binding._busy = False
        self.binding._cooldown_until = None
        self.binding._dispatch_reservation = None

    def test_only_one_pre_registration_place_exists_and_release_is_owner_scoped(self):
        first = self.binding.reserve_dispatch(self.now, 30, model='fixture-model',
                                              issue_id='issue-a', attempt_id='attempt-a')
        self.assertIsNotNone(first)
        self.assertIsNone(self.binding.reserve_dispatch(self.now, 30, model='fixture-model',
                                                        issue_id='issue-b', attempt_id='attempt-b'))
        self.assertFalse(self.binding.release_dispatch(object()))
        self.assertTrue(self.binding._busy)
        self.assertTrue(self.binding.release_dispatch(first))
        self.assertFalse(self.binding._busy)
        self.assertIsNotNone(self.binding.reserve_dispatch(self.now, 30, model='fixture-model',
                                                            issue_id='issue-b', attempt_id='attempt-b'))

    async def test_wrong_worker_cannot_consume_reservation_and_it_is_released(self):
        reservation = self.binding.reserve_dispatch(self.now, 30, model='fixture-model',
                                                    issue_id='issue-a', attempt_id='attempt-a')
        claim = SimpleNamespace(lease=SimpleNamespace(expires_at=self.now.timestamp() + 90))
        with self.assertRaisesRegex(BudgetRefused, 'admission unavailable'):
            await self.binding.dispatch(
                clock=lambda: self.now, seconds=30, model='fixture-model', claim=claim,
                journal=None, attempt=object(), attempt_id='attempt-a', prompt='fixture', workspace=None,
                project_active=lambda: True, reservation=reservation,
                issue=SimpleNamespace(id='issue-b'))
        # A foreign task must not free the rightful task's launch place.
        self.assertTrue(self.binding._busy)
        self.assertIs(self.binding._dispatch_reservation, reservation)
        self.assertTrue(self.binding.release_dispatch(reservation))

    async def test_inherited_worker_task_keeps_its_own_reservation_ready(self):
        composition = NativeComposition(SimpleNamespace(clock=lambda: self.now), '/unused',
                                        managed_codex=self.binding)
        reservation = composition.reserve_managed_codex_dispatch(
            SimpleNamespace(id='issue-a'), 'attempt-a', 30, model='fixture-model')
        self.assertIsNotNone(reservation)

        async def inherited_runner_task():
            await asyncio.sleep(0)
            return composition.managed_codex_ready(
                30, model='fixture-model', issue_id='issue-a', attempt_id='attempt-a')

        with composition.managed_codex_dispatch_context(reservation):
            self.assertTrue(await asyncio.create_task(inherited_runner_task()))
        # The reservation is not general availability for another worker.
        self.assertFalse(composition.managed_codex_ready(
            30, model='fixture-model', issue_id='issue-b', attempt_id='attempt-a'))
        self.assertFalse(composition.managed_codex_ready(
            30, model='fixture-model', issue_id='issue-a', attempt_id='attempt-b'))
        self.assertTrue(composition.release_managed_codex_dispatch(reservation))

    async def test_no_registered_task_and_cancelled_registered_task_release_once(self):
        owner = SimpleNamespace(running={}, _tasks={})
        first = self.binding.reserve_dispatch(self.now, 30, model='fixture-model',
                                              issue_id='issue-a', attempt_id='attempt-a')
        # This is the exact post-`original_dispatch` state if it raises or
        # returns without registering a worker.
        self.assertFalse(_handoff_stock_dispatch_reservation(
            owner, 'issue-a', object(), first, self.binding.release_dispatch))
        self.assertFalse(self.binding._busy)

        second = self.binding.reserve_dispatch(self.now, 30, model='fixture-model',
                                               issue_id='issue-a', attempt_id='attempt-a')
        running = object()
        task = asyncio.create_task(asyncio.Event().wait())
        owner.running['issue-a'] = running
        owner._tasks['issue-a'] = task
        self.assertTrue(_handoff_stock_dispatch_reservation(
            owner, 'issue-a', object(), second, self.binding.release_dispatch))
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)
        self.assertFalse(self.binding._busy)


if __name__ == '__main__':
    unittest.main()
