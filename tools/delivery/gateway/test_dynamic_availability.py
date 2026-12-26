"""Synthetic discovery with no real account, endpoint or model invocation."""
import asyncio
import builtins
import os
import unittest
from unittest.mock import AsyncMock, patch
from pathlib import Path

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

    async def test_removed_then_restored_same_key_requires_requalification(self):
        route = "external:requesty/google/gemma-4-31b-it"
        keys = {"requesty": "same-binding"}
        quota.external.load_key.side_effect = lambda provider: keys.get(provider, "")
        self.pool.ready_routes = lambda: {route}
        self.pool.discover = AsyncMock()

        async def metadata(provider, key):
            self.assertEqual((provider, key), ("requesty", "same-binding"))
            return {route: 128000}

        self.pool.external_current = metadata
        self.pool.refresh_external_keys()
        first_epoch = self.pool.external_binding_epochs["requesty"]
        self.pool.external_qualified[route] = self.pool.external_key_id("same-binding")
        keys.clear()
        self.pool.refresh_external_keys()
        self.assertNotIn(route, self.pool.external_qualified)
        keys["requesty"] = "same-binding"
        self.pool.refresh_external_keys()
        self.assertGreater(self.pool.external_binding_epochs["requesty"], first_epoch)
        self.assertFalse(self.pool.external_binding_current("requesty", "same-binding", first_epoch))
        self.assertEqual(await self.pool.availability(), set())
        self.pool.external_qualified[route] = self.pool.external_key_id("same-binding")
        self.assertEqual(await self.pool.availability(), {route})

    async def test_restored_binding_cannot_share_an_earlier_pending_lookup(self):
        route = "external:requesty/fixture/late"
        sibling = "external:groq/openai/gpt-oss-20b"
        keys = {"requesty": "same", "groq": "other"}
        quota.external.load_key.side_effect = lambda p: keys.get(p, "")
        self.pool.refresh_external_keys()
        self.pool.ready_routes = lambda: {route, sibling}
        self.pool.external_qualified[sibling] = self.pool.external_key_id("other")
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def metadata(provider, key):
            if provider == "groq":
                return {sibling: 4096}
            calls.append(provider)
            if len(calls) == 1:
                started.set()
                await release.wait()
                return {route: 8192}
            return {}

        self.pool.external_eligible = metadata
        earlier = asyncio.create_task(self.pool.availability())
        await asyncio.wait_for(started.wait(), 2)
        del keys["requesty"]
        self.pool.refresh_external_keys()
        keys["requesty"] = "same"
        try:
            self.assertEqual(await asyncio.wait_for(self.pool.availability(), 2), {sibling})
        finally:
            release.set()
        self.assertEqual(await earlier, {sibling})
        self.assertEqual(len(calls), 2)
        self.assertNotIn(route, self.pool.windows)

    async def test_module_removal_revokes_qualification_even_if_split_forgets_it(self):
        route = "external:requesty/fixture/model"
        quota.external.load_key.side_effect = lambda p: "same" if p == "requesty" else ""
        self.pool.refresh_external_keys()
        self.pool.external_qualified[route] = self.pool.external_key_id("same")
        with patch.dict(quota.external.BASES):
            del quota.external.BASES["requesty"]
            self.pool.refresh_external_keys()
            self.assertFalse(self.pool.external_binding_ready(route))
        self.pool.refresh_external_keys()
        self.assertFalse(self.pool.external_binding_ready(route))

    async def test_partial_registry_removal_keeps_stock_request_path(self):
        request = {"model": "openrouter/fixture", "api_base": "https://stock.invalid/v1/"}
        with patch.dict(quota.external.BASES):
            del quota.external.BASES["bazaarlink"]
            del quota.external.BASES["groq"]
            self.assertIsNone(await self.pool.async_pre_call_deployment_hook(request, "acompletion"))

    async def test_missing_optional_registry_keeps_stock_discovery(self):
        source = Path(quota.__file__).read_text()
        original_import = builtins.__import__

        def without_external(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "external_free":
                raise ModuleNotFoundError("synthetic missing optional registry", name=name)
            return original_import(name, globals, locals, fromlist, level)

        isolated = {"__name__": "quota_without_external", "__file__": quota.__file__}
        with patch("builtins.__import__", side_effect=without_external):
            exec(compile(source, quota.__file__, "exec"), isolated)
        alternative = isolated["SharedAllowance"]()
        stock = ("openrouter/fixture/one:free", "fixture")
        alternative.ready_routes = lambda: {stock}
        alternative.discover = AsyncMock()
        alternative.current = AsyncMock(return_value={stock})
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "fixture"}, clear=True):
            self.assertEqual(await alternative.availability(), {stock})
        request = {"model": "openrouter/fixture", "api_base": "https://stock.invalid/v1/"}
        self.assertIsNone(await alternative.async_pre_call_deployment_hook(request, "acompletion"))
        self.assertFalse(alternative.external_binding_ready("external:requesty/fixture/model"))

    def test_nested_optional_registry_import_error_is_not_hidden(self):
        source = Path(quota.__file__).read_text()
        original_import = builtins.__import__

        def broken_external(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "external_free":
                raise ModuleNotFoundError("synthetic nested dependency error", name="urllib3")
            return original_import(name, globals, locals, fromlist, level)

        with patch("builtins.__import__", side_effect=broken_external):
            with self.assertRaises(ModuleNotFoundError) as error:
                exec(compile(source, quota.__file__, "exec"),
                     {"__name__": "quota_with_broken_external", "__file__": quota.__file__})
        self.assertEqual(error.exception.name, "urllib3")
