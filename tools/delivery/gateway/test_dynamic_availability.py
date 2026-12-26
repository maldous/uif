"""Synthetic discovery with no real account, endpoint or model invocation."""
import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch

import quota


class DynamicAvailability(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.object(quota, "workers_held", return_value=False))
        self.enterContext(patch.object(quota.external, "load_key", return_value=""))
        self.pool = quota.SharedAllowance()
        self.pool.discover = AsyncMock()
        self.first = ("openrouter/fixture/one:free", "a")
        self.second = ("openrouter/fixture/two:free", "b")
        # A previously registered route must never imply current availability.
        self.pool.ready_routes = lambda: {self.first, self.second}

    async def test_no_subscription_or_direct_account_arrival_loss_and_recovery(self):
        self.assertFalse(self.pool.plan_key or self.pool.api_key)
        self.pool.current = AsyncMock(side_effect=[
            {self.first}, {self.second}, set(), {self.second, self.first},
        ])
        self.assertEqual(await self.pool.availability(), set())
        self.pool.current.assert_not_awaited()
        os.environ["OPENROUTER_API_KEY"] = "fixture"
        for expected in ({self.first}, {self.second}, set(), {self.first, self.second}):
            self.assertEqual(await self.pool.availability(), expected)
        del os.environ["OPENROUTER_API_KEY"]
        self.assertEqual(await self.pool.availability(), set())
        self.assertEqual(self.pool.current.await_count, 4)

    async def test_failed_sibling_cannot_poison_independent_offer(self):
        os.environ.update(OPENROUTER_API_KEY="fixture", CLOUDFLARE_ACCOUNT_ID="fixture",
                          CLOUDFLARE_API_KEY="fixture")
        for failure in (RuntimeError("offline"), asyncio.CancelledError(), None, False):
            async def probe(check, url, key):
                if check is quota.openrouter:
                    return {self.first}
                if isinstance(failure, BaseException):
                    raise failure
                return failure
            self.pool.current = probe
            self.assertEqual(await self.pool.availability(), {self.first})

    async def test_caller_cancellation_propagates(self):
        os.environ["OPENROUTER_API_KEY"] = "fixture"
        entered = asyncio.Event()

        async def probe(*args):
            entered.set()
            await asyncio.Event().wait()

        self.pool.current = probe
        request = asyncio.create_task(self.pool.availability())
        await asyncio.wait_for(entered.wait(), 2)
        request.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await request
        self.pool.discover.assert_not_awaited()

    async def test_timed_out_probe_retires_and_can_recover(self):
        os.environ.update(OPENROUTER_API_KEY="fixture", CLOUDFLARE_ACCOUNT_ID="fixture",
                          CLOUDFLARE_API_KEY="fixture")
        stalled = True

        async def metadata(check, url, key):
            if check is quota.openrouter:
                return {self.first}
            if stalled:
                await asyncio.Event().wait()
            return {self.second}

        self.pool.eligible = metadata
        with patch.object(quota, "PROBE_TIMEOUT_SECONDS", 0.05):
            self.assertEqual(await asyncio.wait_for(self.pool.availability(), 1), {self.first})
            self.assertTrue(self.pool.pending[quota.cloudflare].done())
            stalled = False
            self.assertEqual(await self.pool.availability(), {self.first, self.second})

    async def test_binding_removed_or_replaced_between_selection_and_dispatch(self):
        route = "external:requesty/fixture/model"
        row = {"litellm_params": {"model": "openai/fixture/model",
                                   "api_base": quota.external.BASES["requesty"]}}
        self.assertEqual(quota.identity(row["litellm_params"]), route)
        keys = {"requesty": "old"}
        quota.external.load_key.side_effect = lambda p: keys.get(p, "")
        self.pool.external_qualified[route] = self.pool.external_key_id("old")
        self.pool.selection.set({route})
        select = self.pool.async_filter_deployments
        self.assertEqual(await select("uif-tools", [row]), [row])
        keys.clear()
        self.assertEqual(await select("uif-tools", [row]), [])
        keys["requesty"] = "new"
        self.assertEqual(await select("uif-tools", [row]), [])

    async def test_removed_binding_cannot_publish_late_metadata(self):
        keys = {"requesty": "old"}
        quota.external.load_key.side_effect = lambda p: keys.get(p, "")
        waiting, release = asyncio.Event(), asyncio.Event()

        async def metadata(provider, key):
            waiting.set()
            await release.wait()
            return {"external:requesty/fixture/model": 4096}

        self.pool.external_eligible = metadata
        first = asyncio.create_task(self.pool.availability())
        await asyncio.wait_for(waiting.wait(), 1)
        keys.clear()
        self.assertEqual(await self.pool.availability(), set())
        release.set()
        self.assertEqual(await asyncio.wait_for(first, 1), set())
        self.pool.discover.assert_not_awaited()
