import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import quota


class PacingFixture(unittest.IsolatedAsyncioTestCase):
    async def test_documented_group_limits_and_all_candidates_retained(self):
        pacer = quota.XKiroQualificationPacer(spacing=0)
        counts = {'qwen': 0, 'glm': 0, 'other': 0}
        peaks = dict(counts)
        completed = []
        async def qualify(name, group):
            async with pacer.slot(name) as allowed:
                self.assertTrue(allowed)
                counts[group] += 1
                peaks[group] = max(peaks[group], counts[group])
                await asyncio.sleep(.01)
                counts[group] -= 1
                completed.append(name)
        candidates = [(f'qwen/model{i}:free', 'qwen') for i in range(18)] + [
            (f'z-ai/model{i}', 'glm') for i in range(6)] + [
            (f'other/model{i}', 'other') for i in range(14)]
        await asyncio.gather(*(qualify(*c) for c in candidates))
        self.assertEqual(set(completed), {n for n,_ in candidates})
        self.assertEqual(peaks['qwen'], 2)
        self.assertEqual(peaks['glm'], 1)
        self.assertGreater(peaks['other'], 2) # not a global concurrency cap

    async def test_account_spacing_and_refusal_pause_only_qualification(self):
        pacer = quota.XKiroQualificationPacer(spacing=.02)
        starts = []
        async def qualify(name):
            async with pacer.slot(name) as allowed:
                self.assertTrue(allowed)
                starts.append(quota.time.monotonic())
        await asyncio.gather(*(qualify(f'other/test{i}') for i in range(4)))
        self.assertTrue(all(b-a>=.018 for a,b in zip(starts,starts[1:])))
        error = type('MockError',(Exception,),{'status_code':429,'response':SimpleNamespace(headers={'retry-after':'30'})})('synthetic')
        with self.assertRaises(type(error)):
            async with pacer.slot('qwen/held:free') as allowed:
                self.assertTrue(allowed)
                raise error
        self.assertGreater(pacer.retry_until, quota.time.monotonic()+25)
        async with pacer.slot('qwen/next:free') as allowed:
            self.assertFalse(allowed)
        independent = quota.XKiroQualificationPacer(spacing=0)
        async with independent.slot('cohere/ready') as allowed:
            self.assertTrue(allowed)

    async def test_discovery_returns_first_healthy_while_xkiro_queue_waits(self):
        from litellm.proxy import proxy_server
        allowance = quota.SharedAllowance()
        ready = set()
        blocked = asyncio.Event()
        slow_started = asyncio.Event()
        other = 'external:requesty/google/gemma-4-31b-it'
        slow = 'external:xkiro/qwen/slow:free'
        def mock_ready(*,require_window=True): return set(ready)
        allowance.external_keys = {'requesty': 'fixture', 'xkiro': 'fixture'}
        async def qualify(router, route):
            if route == slow:
                slow_started.set()
                await blocked.wait()
            allowance.external_qualified[route] = allowance.external_key_id("fixture")
            ready.add(route)
        def rows(*args,**kwargs):
            vals = []
            if other in ready:
                vals.append({'model_info':{'id':other},'litellm_params':{
                    'model':'openai/google/gemma-4-31b-it','api_base':'https://router.requesty.ai/v1/'}})
            return vals
        router=SimpleNamespace(registry=lambda:SimpleNamespace(deployments=rows),
                 health=lambda:SimpleNamespace(cooldowns=SimpleNamespace(async_get_active_cooldowns=AsyncMock(return_value=[]))))
        with patch.object(proxy_server,'llm_router',router),patch.object(allowance,'ready_routes',side_effect=mock_ready),patch.object(allowance,'qualify',side_effect=qualify):
            await asyncio.wait_for(allowance.discover({other,slow}),timeout=.25)
            self.assertTrue(slow_started.is_set())
            self.assertFalse(allowance.checking[slow].done())
            self.assertTrue(allowance.checking[other].done())
            blocked.set()
            await asyncio.gather(*allowance.checking.values())
            self.assertEqual(ready,{other,slow})


if __name__ == '__main__':
    unittest.main()
