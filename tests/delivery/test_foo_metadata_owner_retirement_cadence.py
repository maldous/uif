"""Retirement cadence is independent of first-source and retained notices."""
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from uif.handoff_store import Hold
from uif.stokowski_foo_metadata_owner import FooMetadataOwner


class RetirementCadenceTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.root.chmod(0o700)
        self.owner = FooMetadataOwner.__new__(FooMetadataOwner)
        self.owner.config = SimpleNamespace(native_workspace_endpoint=SimpleNamespace(uid=os.getuid()))
        self.owner.guard = Mock()
        self.owner.reconcile = AsyncMock()

    async def test_retirement_runs_each_tick_despite_notice_or_delivered(self):
        for suffix in ('notice', 'delivered'):
            with self.subTest(suffix=suffix):
                notice = self.root / ('a' * 64 + '.' + suffix)
                notice.touch()
                stop = asyncio.Event()
                calls = []
                async def retirement():
                    calls.append('retirement')
                    if len(calls) == 3:
                        stop.set()
                first = AsyncMock()
                await asyncio.wait_for(self.owner.run(stop, event_root=self.root,
                    interval=0.001, reconcile_first=first, reconcile_retirement=retirement), 1)
                self.assertEqual(calls, ['retirement'] * 3)
                first.assert_not_awaited()
                if suffix == 'notice':
                    self.assertEqual(self.owner.reconcile.await_count, 2)
                    self.owner.reconcile.assert_awaited_with('a' * 64)
                self.owner.reconcile.reset_mock()
                notice.unlink()

    async def test_retirement_hold_does_not_suppress_notice(self):
        (self.root / ('a' * 64 + '.notice')).touch()
        for error in (Hold('not_ready'), OSError('unavailable'), KeyError('missing'), TypeError('bad')):
            with self.subTest(error=type(error).__name__):
                stop = asyncio.Event()
                retirement = AsyncMock(side_effect=error)
                self.owner.reconcile = AsyncMock(side_effect=lambda pin: stop.set())
                await asyncio.wait_for(self.owner.run(stop, event_root=self.root, interval=0.01,
                    reconcile_retirement=retirement), 1)
                retirement.assert_awaited_once()
                self.owner.reconcile.assert_awaited_once_with('a' * 64)

    async def test_slow_retirement_finishes_before_notice_or_next_tick(self):
        (self.root / ('a' * 64 + '.notice')).touch()
        stop = asyncio.Event()
        release, finished = asyncio.Event(), asyncio.Event()
        calls = []
        async def retirement():
            calls.append('retirement')
            await release.wait()
            finished.set()
        async def notice(pin):
            self.assertTrue(finished.is_set())
            stop.set()
        self.owner.reconcile = AsyncMock(side_effect=notice)
        timer = asyncio.get_running_loop().call_later(0.02, release.set)
        try:
            await asyncio.wait_for(self.owner.run(stop, event_root=self.root, interval=0.001,
                reconcile_retirement=retirement), 1)
        finally:
            release.set()
            timer.cancel()
        self.assertEqual(calls, ['retirement'])
        self.owner.reconcile.assert_awaited_once_with('a' * 64)

    async def test_both_callbacks_run_before_first_release(self):
        stop = asyncio.Event()
        order = []
        async def retirement():
            order.append('retirement')
        async def first():
            order.append('first')
            stop.set()
        await asyncio.wait_for(self.owner.run(stop, event_root=self.root, interval=0.001,
            reconcile_first=first, reconcile_retirement=retirement), 1)
        self.assertEqual(order, ['retirement', 'first'])

    async def test_optional_callback_and_existing_first_hold_behavior(self):
        stop = asyncio.Event()
        async def first():
            stop.set()
            raise Hold('pending first original')
        await asyncio.wait_for(self.owner.run(stop, event_root=self.root, interval=0.001,
            reconcile_first=first), 1)

    async def test_cancellation_is_not_swallowed(self):
        async def retirement():
            raise asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.owner.run(asyncio.Event(), event_root=self.root,
                                 reconcile_retirement=retirement)

    async def test_invalid_callback_refused_before_tick(self):
        with self.assertRaisesRegex(Hold, 'retirement'):
            await self.owner.run(asyncio.Event(), event_root=self.root,
                                 reconcile_retirement=True)


    async def test_initial_queue_retries_after_boot_on_existing_cadence(self):
        stop = asyncio.Event()
        order = []
        async def retirement(): order.append('retirement')
        async def first(): order.append('first')
        async def initial():
            order.append('initial')
            if order.count('initial') == 3: stop.set()
        await asyncio.wait_for(self.owner.run(stop, event_root=self.root, interval=0.001,
            reconcile_first=first, reconcile_retirement=retirement, reconcile_initial=initial), 1)
        self.assertEqual(order, ['retirement', 'first', 'initial'] * 3)
        self.owner.reconcile.assert_not_awaited()

    async def test_retained_release_excludes_initial_queue_but_not_retirement(self):
        for suffix in ('notice', 'delivered'):
            locator = self.root / ('b' * 64 + '.' + suffix)
            locator.touch()
            stop = asyncio.Event()
            async def retirement(): stop.set()
            initial, first = AsyncMock(), AsyncMock()
            await self.owner.run(stop, event_root=self.root, reconcile_initial=initial,
                reconcile_first=first, reconcile_retirement=retirement)
            initial.assert_not_awaited()
            first.assert_not_awaited()
            locator.unlink()

    async def test_initial_hold_preserves_cadence_and_cancellation_propagates(self):
        stop = asyncio.Event()
        async def initial():
            stop.set()
            raise Hold('pending')
        await self.owner.run(stop, event_root=self.root, interval=0.001, reconcile_initial=initial)
        with self.assertRaises(asyncio.CancelledError):
            await self.owner.run(asyncio.Event(), event_root=self.root,
                reconcile_initial=AsyncMock(side_effect=asyncio.CancelledError()))
