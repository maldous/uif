import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import external_free as external
import quota


class PacingFixture(unittest.IsolatedAsyncioTestCase):
    async def test_generic_candidates_are_spaced_but_not_provider_throttled(self):
        pacer = quota.QualificationPacer(spacing=0)
        adapter = external.Adapter('fixture-provider', 'https://fixture.invalid/v1/', 'models', 'openai/')
        active = 0
        peak = 0
        completed = []
        async def qualify(name):
            nonlocal active, peak
            async with pacer.slot(adapter) as allowed:
                self.assertTrue(allowed)
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(.01)
                active -= 1
                completed.append(name)
        candidates = [f'fixture-provider/model-{index}' for index in range(14)]
        await asyncio.gather(*(qualify(candidate) for candidate in candidates))
        self.assertEqual(set(completed), set(candidates))
        self.assertGreater(peak, 2) # no adapter-specific global concurrency cap

    async def test_descriptor_parallelism_is_an_explicit_qualification_cap(self):
        pacer = quota.QualificationPacer(spacing=0)
        adapter = external.Adapter('limited-provider', 'https://fixture.invalid/v1/', 'models', 'openai/', qualification_parallelism=2)
        active = 0
        peak = 0
        async def qualify():
            nonlocal active, peak
            async with pacer.slot(adapter) as allowed:
                self.assertTrue(allowed)
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(.01)
                active -= 1
        await asyncio.gather(*(qualify() for _ in range(6)))
        self.assertEqual(peak, 2)

    async def test_account_spacing_and_refusal_pause_only_qualification(self):
        pacer = quota.QualificationPacer(spacing=.02)
        adapter = external.Adapter('fixture-provider', 'https://fixture.invalid/v1/', 'models', 'openai/')
        starts = []
        async def qualify(name):
            async with pacer.slot(adapter) as allowed:
                self.assertTrue(allowed)
                starts.append(quota.time.monotonic())
        await asyncio.gather(*(qualify(f'other/test{i}') for i in range(4)))
        self.assertTrue(all(b-a>=.018 for a,b in zip(starts,starts[1:])))
        error = type('MockError',(Exception,),{'status_code':429,'response':SimpleNamespace(headers={'retry-after':'30'})})('synthetic')
        with self.assertRaises(type(error)):
            async with pacer.slot(adapter) as allowed:
                self.assertTrue(allowed)
                raise error
        self.assertGreater(pacer.retry_until, quota.time.monotonic()+25)
        async with pacer.slot(adapter) as allowed:
            self.assertFalse(allowed)
        independent = quota.QualificationPacer(spacing=0)
        other = external.Adapter('another-provider', 'https://other.invalid/v1/', 'models', 'openai/')
        async with independent.slot(other) as allowed:
            self.assertTrue(allowed)

    async def test_discovery_returns_first_healthy_while_generic_queue_waits(self):
        from litellm.proxy import proxy_server
        allowance = quota.SharedAllowance()
        ready = set()
        blocked = asyncio.Event()
        slow_started = asyncio.Event()
        adapter = external.Adapter('fixture-provider', 'https://fixture.invalid/v1/', 'models', 'openai/')
        contract = 'c' * 64
        other = 'external:fixture-provider/ready'
        slow = 'external:fixture-provider/slow'
        def mock_ready(*,require_window=True): return set(ready)
        allowance.external_keys = {adapter.identifier: 'fixture'}
        async def qualify(router, route):
            if route == slow:
                slow_started.set()
                await blocked.wait()
            allowance.external_qualified[route] = allowance.external_key_id("fixture")
            ready.add(route)
        def rows(*args,**kwargs):
            vals = []
            if other in ready:
                vals.append({'model_info':{'id':other,quota.QUALIFICATION_CONTRACT_FIELD:contract},'litellm_params':{
                    'model':'openai/ready','api_base':adapter.base_url}})
            return vals
        router=SimpleNamespace(registry=lambda:SimpleNamespace(deployments=rows),
                 health=lambda:SimpleNamespace(cooldowns=SimpleNamespace(async_get_active_cooldowns=AsyncMock(return_value=[]))))
        with patch.object(external, 'adapters', return_value={adapter.identifier: adapter}), \
             patch.object(proxy_server,'llm_router',router),patch.object(allowance,'ready_routes',side_effect=mock_ready), \
             patch.object(allowance,'qualify',side_effect=qualify), \
             patch.object(quota,'qualification_contract',return_value=({},contract)):
            await asyncio.wait_for(allowance.discover({other,slow}),timeout=.25)
            self.assertTrue(slow_started.is_set())
            self.assertFalse(allowance.checking[slow].done())
            self.assertTrue(allowance.checking[other].done())
            blocked.set()
            await asyncio.gather(*allowance.checking.values())
            self.assertEqual(ready,{other,slow})


if __name__ == '__main__':
    unittest.main()
