"""Trusted generic tool-contract admission tests; no providers or credentials."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import quota


PAYLOAD = {
    'model': 'uif-tools',
    'messages': [{'role': 'user', 'content': 'Call record_color once with the color blue.'}],
    'tools': [{'type': 'function', 'function': {'name': 'record_color',
              'parameters': {'type': 'object'}}}],
    'max_tokens': 512,
}


class QualificationContractTest(unittest.IsolatedAsyncioTestCase):
    def tool_file(self, payload=PAYLOAD):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / 'tool.json'
        path.write_text(json.dumps(payload, separators=(',', ':')))
        return path

    def test_contract_is_hashed_exactly_and_rejects_bad_shape(self):
        path = self.tool_file()
        payload, digest = quota.qualification_contract(path)
        self.assertEqual(payload, PAYLOAD)
        self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest())
        for malformed in ({'model': 'uif-tools', 'tools': []}, None, [], 'fixture'):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                quota.qualification_contract(self.tool_file(malformed))

    def test_contract_requires_current_digest(self):
        path = self.tool_file()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        unmarked = {'model_info': {'id': 'unmarked'}}
        current = {'model_info': {quota.QUALIFICATION_CONTRACT_FIELD: digest}}
        stale = {'model_info': {quota.QUALIFICATION_CONTRACT_FIELD: '0' * 64}}
        self.assertFalse(quota.contract_current(unmarked, digest))
        self.assertTrue(quota.contract_current(current, digest))
        self.assertFalse(quota.contract_current(stale, digest))

    async def test_filter_rejects_unmarked_and_stale_contract(self):
        allowance = quota.SharedAllowance()
        token = allowance.selection.set({'fixture'})
        digest = 'a' * 64
        current = {'litellm_params': {'model': 'fixture'},
                   'model_info': {'id': 'fixture', quota.QUALIFICATION_CONTRACT_FIELD: digest}}
        unmarked = {'litellm_params': {'model': 'fixture'}, 'model_info': {'id': 'fixture'}}
        stale = {'litellm_params': {'model': 'fixture'},
                 'model_info': {'id': 'fixture', quota.QUALIFICATION_CONTRACT_FIELD: 'b' * 64}}
        try:
            with patch.object(quota, 'qualification_contract', return_value=(PAYLOAD, digest)):
                result = await allowance.async_filter_deployments('uif-tools', [current, unmarked, stale])
            self.assertEqual(result, [current])
            with patch.object(quota, 'qualification_contract', side_effect=FileNotFoundError):
                result = await allowance.async_filter_deployments('uif-tools', [current])
            self.assertEqual(result, [])
        finally:
            allowance.selection.reset(token)

    async def test_discovery_requalifies_stale_route_without_counting_it_ready(self):
        from litellm.proxy import proxy_server
        allowance = quota.SharedAllowance()
        route = 'fixture'
        digest = 'a' * 64
        stale = {'litellm_params': {'model': route},
                 'model_info': {'id': route, quota.QUALIFICATION_CONTRACT_FIELD: 'b' * 64}}
        router = SimpleNamespace(
            registry=lambda: SimpleNamespace(deployments=lambda *args, **kwargs: [stale]),
            health=lambda: SimpleNamespace(cooldowns=SimpleNamespace(
                async_get_active_cooldowns=AsyncMock(return_value=[]))),
        )
        allowance.ready_routes = Mock(return_value={route})
        allowance.qualify = AsyncMock()
        with patch.object(proxy_server, 'llm_router', router), \
             patch.object(quota, 'qualification_contract', return_value=(PAYLOAD, digest)):
            await allowance.discover({route})
        allowance.qualify.assert_awaited_once_with(router, route)

    async def test_stock_registry_requalification_replaces_digest_under_same_route_id(self):
        from litellm import Router
        from litellm.router_api import ChangeSet
        from litellm.types.router import Deployment, LiteLLM_Params
        router = Router(model_list=[], enable_pre_call_checks=True, num_retries=0, set_verbose=False)

        async def upsert(digest):
            deployment = Deployment(
                model_name='uif-tools',
                litellm_params=LiteLLM_Params(model='openai/fixture', api_key='fixture'),
                model_info={'id': 'fixture-route', 'supports_function_calling': True,
                            quota.QUALIFICATION_CONTRACT_FIELD: digest},
            )
            await router.aapply(ChangeSet(upsert=[deployment], refresh_model_info=False))
            rows = router.registry().deployments('uif-tools', source='named') or ()
            self.assertEqual(len(rows), 1)
            return rows[0]

        first = await upsert('a' * 64)
        self.assertTrue(quota.contract_current(first, 'a' * 64))
        self.assertFalse(quota.contract_current(first, 'b' * 64))
        second = await upsert('b' * 64)
        self.assertTrue(quota.contract_current(second, 'b' * 64))
        self.assertFalse(quota.contract_current(second, 'a' * 64))

    async def test_untrusted_request_shape_is_rejected_before_availability(self):
        allowance = quota.SharedAllowance()
        allowance.availability = AsyncMock(return_value=set())
        with self.assertRaises(quota.HTTPException) as refused:
            await allowance.async_pre_call_hook({}, None, {
                'model': 'uif-tools', 'tools': [{'type': 'web_search'}]}, 'acompletion')
        self.assertEqual(refused.exception.status_code, 400)
        allowance.availability.assert_not_awaited()

    async def test_local_function_request_reaches_availability(self):
        allowance = quota.SharedAllowance()
        allowance.owner_quota_receipt = SimpleNamespace(pre=Mock(),
                                                        state=SimpleNamespace(get=Mock(return_value=None)))
        allowance.retry_diversity.pre = Mock()
        allowance.availability = AsyncMock(return_value={'fixture'})
        with patch.object(quota.overflow, 'pre', return_value=None), \
             patch.object(quota.overflow, 'available'), \
             patch.object(quota, 'qualification_contract', return_value=(PAYLOAD, 'a' * 64)):
            await allowance.async_pre_call_hook({}, None, {
                'model': 'uif-tools', 'tools': [{'type': 'function'}]}, 'acompletion')
        allowance.availability.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
