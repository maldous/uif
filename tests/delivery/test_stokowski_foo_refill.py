import asyncio
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_foo_refill import RefillSourceReceipt, ReleasedTerminal, bind_foo_refill
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal, NativeTerminalReceipt


class FooRefillTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original = NativeTerminalOriginal("UIF", "first", "UIF-1", 1, "a"*64,
            "maldous/uif", "b"*40, "c"*32, "d"*64, "e"*64, "comment", "Done")
        self.event = ReleasedTerminal(self.original, NativeTerminalReceipt(
            self.original.operation, digest(asdict(self.original)), "applied", "f"*64), "1"*64)
        self.source = SourcePin("maldous/uif", "develop", "2"*40, "2"*40, "3"*40)
        self.receipt = RefillSourceReceipt(self.event.operation, self.source, self.event.release_sha256)
        self.current = CurrentOrdinarySource(self.source, self.source.base, Path("/approved"), "4"*64)
        self.observe = AsyncMock(return_value=self.event)
        self.observe_refresh = AsyncMock(return_value=None)
        self.select = AsyncMock(return_value=self.current)
        self.refresh = AsyncMock(side_effect=self.publish)
        self.wake = Mock(return_value=True)
        self.available = Mock(return_value=True)

    async def publish(self, witness):
        self.assertEqual(witness, self.event)
        self.observe_refresh.return_value = self.receipt

    def bind(self):
        return bind_foo_refill(project="UIF", repository="maldous/uif", observe_released=self.observe,
            observe_refresh=self.observe_refresh, refresh_source=self.refresh,
            select_standing_source=self.select, can_refill=self.available, request_refill=self.wake)

    async def test_verified_release_wakes_existing_intake_for_unrelated_issue(self):
        # Existing Native owns scan order and admission. The source/refill
        # adapter does not know any of these candidate identities.
        wake = asyncio.Event()
        self.wake.side_effect = lambda: wake.set() or True
        claimed = {"first"}
        candidates = [("first", "5"*40), ("unrelated", self.source.base)]

        async def ordinary_intake():
            await wake.wait()
            return next(issue for issue, base in candidates
                        if issue not in claimed and base == self.current.current_develop)

        scanner = asyncio.create_task(ordinary_intake())
        self.addCleanup(scanner.cancel)
        callback = self.bind()
        self.observe.return_value = None
        self.assertFalse(await callback(self.original.operation))
        self.assertFalse(wake.is_set())
        self.refresh.assert_not_called()
        claimed.remove("first")
        self.observe.return_value = self.event
        self.assertTrue(await callback(self.original.operation))
        self.assertEqual(await asyncio.wait_for(scanner, 1), "unrelated")
        self.refresh.assert_awaited_once_with(self.event)
        self.select.assert_awaited_once_with("UIF")
        self.assertFalse(await callback(self.original.operation))
        self.wake.assert_called_once()

    async def test_lost_effect_reply_observes_same_original_after_rebind(self):
        async def uncertain(witness):
            await self.publish(witness)
            raise TimeoutError

        self.refresh.side_effect = uncertain
        with self.assertRaises(TimeoutError):
            await self.bind()(self.original.operation)
        self.wake.assert_not_called()
        self.assertTrue(await self.bind()(self.original.operation))
        self.refresh.assert_awaited_once_with(self.event)
        self.wake.assert_called_once()

    async def test_mismatched_refused_or_changed_evidence_never_wakes(self):
        callback = self.bind()
        self.observe.return_value = replace(self.event, terminal=replace(self.event.terminal, outcome="refused"))
        with self.assertRaisesRegex(Hold, "foo_refill_terminal"):
            await callback(self.original.operation)
        self.refresh.assert_not_called()
        self.observe.return_value = self.event
        self.select.return_value = replace(self.current, current_develop="6"*40)
        with self.assertRaisesRegex(Hold, "foo_refill_source_changed"):
            await callback(self.original.operation)
        self.observe.side_effect = [self.event, replace(self.event, release_sha256="7"*64)]
        self.select.return_value = self.current
        with self.assertRaisesRegex(Hold, "foo_refill_release_changed"):
            await callback(self.original.operation)
        self.refresh.assert_awaited_once()
        self.wake.assert_not_called()


    async def test_paused_or_stopped_does_not_submit_or_consume_wake(self):
        callback = self.bind()
        self.available.return_value = False
        self.assertFalse(await callback(self.original.operation))
        self.observe.assert_not_called()
        self.available.side_effect = [True, True, False]
        self.assertFalse(await callback(self.original.operation))
        self.refresh.assert_awaited_once()
        self.wake.assert_not_called()
        self.available.side_effect = None
        self.available.return_value = True
        self.assertTrue(await callback(self.original.operation))
        self.refresh.assert_awaited_once()

    async def test_rejected_or_unconfirmed_wake_retries_without_refresh_replay(self):
        callback = self.bind()
        for rejected in (False, None, 1, object()):
            with self.subTest(result=rejected):
                self.wake.return_value = rejected
                self.assertFalse(await callback(self.original.operation))
        self.refresh.assert_awaited_once_with(self.event)
        self.wake.return_value = True
        self.assertTrue(await callback(self.original.operation))
        self.assertFalse(await callback(self.original.operation))
        self.refresh.assert_awaited_once_with(self.event)
        self.assertEqual(self.wake.call_count, 5)

    async def test_stopping_wake_keeps_durable_notice_pending_through_restart(self):
        from uif.stokowski_foo_release_events import FooNativeReleaseEvents

        root = Path(self.enterContext(TemporaryDirectory()))
        pin = self.original.operation
        notice = root / (pin + '.notice')
        raw = wire({'terminal_operation': pin, 'release_sha256': self.event.release_sha256})
        notice.write_bytes(raw)
        owner = NS(project_name='UIF', pool=NS(is_paused=lambda _:False))
        events = FooNativeReleaseEvents(root, NS(read=Mock()))
        events.subscribe(self.bind())
        # The earlier availability probe succeeds; stopping wins at the wake.
        self.wake.return_value = False
        await events.reconcile(owner)
        self.assertEqual(events._pending(), (pin,))
        self.assertFalse((root / (pin + '.delivered')).exists())
        self.assertEqual(notice.read_bytes(), raw)
        # A fresh subscription reconciles the same source original and notice.
        self.wake.return_value = True
        restarted = FooNativeReleaseEvents(root, NS(read=Mock()))
        restarted.subscribe(self.bind())
        await restarted.reconcile(owner)
        self.assertEqual(restarted._pending(), ())
        self.assertTrue((root / (pin + '.delivered')).is_file())
        self.assertEqual(notice.read_bytes(), raw)
        self.refresh.assert_awaited_once_with(self.event)
        self.assertEqual(self.wake.call_count, 2)

    async def test_foreign_project_or_unconfirmed_refresh_never_wakes(self):
        callback = self.bind()
        foreign = replace(self.original, project="OffMenu")
        self.observe.return_value = replace(self.event, original=foreign)
        with self.assertRaisesRegex(Hold, "foo_refill_terminal"):
            await callback(foreign.operation)
        self.refresh.assert_not_called()
        self.observe.return_value = self.event
        self.refresh.side_effect = None
        self.refresh.return_value = self.receipt  # transport acknowledgement only
        self.assertFalse(await callback(self.original.operation))
        self.select.assert_not_called()
        self.wake.assert_not_called()

    async def test_second_release_reaches_existing_wake_while_first_scan_runs(self):
        callback = self.bind()
        original2 = replace(self.original, issue_id="another")
        event2 = ReleasedTerminal(original2, NativeTerminalReceipt(
            original2.operation, digest(asdict(original2)), "applied", "a"*64), "8"*64)
        witnesses = {event.original.operation: event for event in (self.event, event2)}
        self.observe.side_effect = witnesses.__getitem__
        async def refresh(operation):
            witness = next(w for w in witnesses.values() if w.operation == operation)
            return RefillSourceReceipt(operation, self.source, witness.release_sha256)
        self.observe_refresh.side_effect = refresh

        requested = asyncio.Event()
        first_scan_started = asyncio.Event()
        finish_scan = asyncio.Event()

        async def existing_scanner():
            await requested.wait()
            requested.clear()
            first_scan_started.set()
            await finish_scan.wait()
            await requested.wait()  # pending wake retained through first scan

        self.wake.side_effect = lambda: requested.set() or True
        task = asyncio.create_task(existing_scanner())
        self.addCleanup(task.cancel)
        self.assertTrue(await callback(self.original.operation))
        await asyncio.wait_for(first_scan_started.wait(), 1)
        self.assertTrue(await callback(original2.operation))
        self.assertFalse(await callback(original2.operation))
        finish_scan.set()
        await asyncio.wait_for(task, 1)
        self.assertEqual(self.wake.call_count, 2)
        self.refresh.assert_not_called()
