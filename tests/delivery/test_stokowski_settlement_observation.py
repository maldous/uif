"""Regression coverage for redacted pre-entry settlement holds."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
import asyncio
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import launcher


class SettlementObservationTests(unittest.IsolatedAsyncioTestCase):
    def _inputs(self):
        return object(), object(), object()

    async def test_guard_entry_invalid_json_returns_retained_false_with_correlation_event(self):
        calls = []

        @asynccontextmanager
        async def refused():
            raise Hold("invalid_json")
            yield False

        async def settlement(*_):
            self.fail("a failed guard entry must not call settlement")

        guarded = launcher._guard_native_effect(settlement, held=False, settlement=True)
        with (patch.object(launcher, "_await_native_retirement_admission", refused),
              patch.object(launcher, "record_diagnostic", side_effect=lambda *args, **kwargs: calls.append((args, kwargs)) )):
            self.assertIs(await guarded(*self._inputs()), False)
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(args[:4], ("native", "settlement", "hold", "settlement_guard_invalid_json"))
        self.assertIsInstance(args[4], float)
        self.assertEqual(kwargs, {})

    async def test_hold_after_entering_settlement_is_not_swallowed(self):
        calls = []

        @asynccontextmanager
        async def admitted():
            yield True

        async def settlement(*_):
            raise Hold("invalid_json")

        guarded = launcher._guard_native_effect(settlement, held=False, settlement=True)
        with (patch.object(launcher, "_await_native_retirement_admission", admitted),
              patch.object(launcher, "record_diagnostic", side_effect=lambda *args, **kwargs: calls.append((args, kwargs))),
              self.assertRaisesRegex(Hold, "invalid_json")):
            await guarded(*self._inputs())
        self.assertEqual(calls, [])

    async def test_pickup_requires_matching_scheduler_origin_and_registered_task(self):
        issue = SimpleNamespace(id="01234567-89ab-cdef-abcd-123456789012")
        attempt = object()
        admission = SimpleNamespace(assignment=SimpleNamespace(attempts=("a"*64,)))
        owner = SimpleNamespace(running={issue.id: attempt}, _tasks={issue.id: asyncio.current_task()})
        origin = owner, issue, admission
        with patch.object(launcher, "record_diagnostic") as observe:
            for other in (None, (owner, object(), admission), (object(), issue, admission)):
                launcher._observe_scheduler_pickup(owner, issue, attempt, other, 1)
            launcher._observe_scheduler_pickup(owner, issue, object(), origin, 1)
            owner._tasks.clear()
            launcher._observe_scheduler_pickup(owner, issue, attempt, origin, 1)
            observe.assert_not_called()
            owner._tasks[issue.id] = asyncio.current_task()
            launcher._observe_scheduler_pickup(owner, issue, attempt, origin, 1)
            observe.assert_called_once_with("native", "handoff", "observed", "scheduler_author_pickup", 1)


if __name__ == "__main__":
    unittest.main()
