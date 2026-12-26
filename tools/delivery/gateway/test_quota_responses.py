"""Offline compatibility checks for native Responses and its Cloudflare chat bridge."""
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from litellm import RateLimitError
import httpx

import quota
from quota import SharedAllowance, DIRECT, DIRECT_URL
from litellm.router_rust.steps import precall


def requested_completion_bound(request):
    """Read only a positive, explicit, non-conflicting output limit."""
    if not isinstance(request, dict):
        return None
    values = [request.get(key) for key in ("max_tokens", "max_completion_tokens", "max_output_tokens")
              if key in request]
    if not values or any(type(value) is not int or value <= 0 for value in values):
        return None
    return values[0] if all(value == values[0] for value in values) else None

def combined_tpm_fit(stock_input_tokens, request, limit=8000):
    """Combine only a stock-provided exact input count with an explicit output limit.

    Synthetic comparison only. No verified vendor reservation rule exists.
    """
    output = requested_completion_bound(request)
    if (type(stock_input_tokens) is not int or stock_input_tokens < 0
            or type(limit) is not int or limit <= 0 or output is None):
        return None
    return stock_input_tokens + output <= limit


class ResponsesDialectTests(unittest.IsolatedAsyncioTestCase):
    def test_explicit_completion_bound_requires_one_positive_agreeing_value(self):
        for request in ({}, {'max_tokens':0}, {'max_output_tokens':True},
                        {'max_tokens':1,'max_output_tokens':2},
                        {'max_completion_tokens':'1'}):
            self.assertIsNone(requested_completion_bound(request))
        self.assertEqual(requested_completion_bound({'max_completion_tokens':1}),1)
        self.assertEqual(requested_completion_bound({'max_tokens':1,'max_output_tokens':1}),1)

    def test_combined_bound_is_observational_at_exact_boundary(self):
        for input_tokens, expected in ((7998,True),(7999,True),(8000,False),(8001,False)):
            with self.subTest(input_tokens=input_tokens):
                self.assertEqual(combined_tpm_fit(input_tokens,{'max_output_tokens':1}),expected)
        self.assertIsNone(combined_tpm_fit(None,{'max_output_tokens':1}))

    def test_stock_input_fit_excludes_output(self):
        # Exercise stock request projection and fit with a synthetic tokenizer.
        tools = [{"type": "function", "function": {"name": "fixture", "parameters": {}}}]
        messages = [{"role": "user", "content": "fixture"}]
        for field in ("max_tokens", "max_completion_tokens", "max_output_tokens"):
            for output in (1, 2, 3):
                with self.subTest(field=field, output=output):
                    request = {field: output, "tools": tools}
                    before = deepcopy((request, messages))
                    counter = Mock(return_value=7998)
                    responses = field == "max_output_tokens"
                    count = precall._count_tokens(
                        Mock(), counter, None if responses else messages,
                        messages if responses else None, request, [], 8000)
                    self.assertTrue(counter.call_args.kwargs["messages"])
                    self.assertEqual(counter.call_args.kwargs["tools"], tools)
                    self.assertEqual(precall._fit(8000, precall._DeploymentCount(count, False)),
                                     precall._Fit.FITS)
                    self.assertEqual(combined_tpm_fit(count, request), output <= 2)
                    self.assertEqual((request, messages), before)

    async def test_responses_without_messages_is_not_rewritten(self):
        request = {'model': 'cloudflare/@cf/openai/gpt-oss-20b', 'input': [{'role': 'user', 'content': 'fixture'}]}
        self.assertIsNone(await SharedAllowance().async_pre_call_deployment_hook(request, 'aresponses'))
        self.assertNotIn('messages', request)

    async def test_workers_chat_preserves_string_normalization(self):
        for model, provider in [('cloudflare/@cf/openai/gpt-oss-20b', None), ('@cf/openai/gpt-oss-20b', 'cloudflare')]:
            with self.subTest(model=model, provider=provider):
                request = {'model': model, 'custom_llm_provider': provider, 'messages': [
                    {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'call_fixture'}]},
                    {'role': 'tool', 'tool_call_id': 'call_fixture', 'content': 'fixture'},
                ]}
                original = request['messages'][0].copy()
                result = await SharedAllowance().async_pre_call_deployment_hook(request, 'acompletion')
                self.assertEqual(result['messages'][0]['content'], '')
                self.assertEqual(result['messages'][0]['tool_calls'], original['tool_calls'])
                self.assertEqual(result['messages'][1], request['messages'][1])
                self.assertEqual(request['messages'][0], original)

    async def test_workers_foreign_thought_does_not_become_visible(self):
        messages = [
            {'role': 'user', 'content': 'fixture'},
            {'role': 'assistant', 'content': [
                {'type': 'thinking', 'thinking': [{'type': 'text', 'text': 'private'}]},
                {'type': 'text', 'text': 'visible one'},
                {'type': 'thinking', 'thinking': 'private two'},
                {'type': 'text', 'text': 'visible two'},
            ], 'tool_calls': [{'id': 'call_fixture', 'function': {'name': 'fixture', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'call_fixture', 'content': 'fixture'},
            {'role': 'assistant', 'content': [{'type': 'thinking', 'thinking': 'private'}]},
        ]
        original = deepcopy(messages)
        request = {'model': 'cloudflare/@cf/openai/gpt-oss-20b', 'messages': messages}
        result = await SharedAllowance().async_pre_call_deployment_hook(request, 'acompletion')
        self.assertEqual(result['messages'][1]['content'], 'visible one\nvisible two')
        self.assertEqual(result['messages'][1]['tool_calls'], messages[1]['tool_calls'])
        self.assertEqual(result['messages'][2], messages[2])
        self.assertEqual(result['messages'][3]['content'], '')
        self.assertEqual(messages, original)
        request['model'] = 'mistral/magistral-small'
        self.assertIsNone(await SharedAllowance().async_pre_call_deployment_hook(request, 'acompletion'))
        self.assertEqual(messages, original)

    async def test_unknown_mixed_or_nonassistant_content_is_not_discarded(self):
        chunks = [{'type': 'thinking', 'thinking': 'private'}, {'type': 'future_content'}]
        messages = [{'role': 'assistant', 'content': chunks},
                    {'role': 'user', 'content': [{'type': 'thinking', 'thinking': 'user'}]}]
        result = await SharedAllowance().async_pre_call_deployment_hook(
            {'model': '@cf/openai/gpt-oss-20b', 'custom_llm_provider': 'cloudflare',
             'messages': messages}, 'acompletion')
        self.assertEqual(result['messages'], messages)

    async def test_non_workers_are_not_rewritten(self):
        for model, provider in [('openai/gpt-4o-mini', 'openai'), ('@cf/openai/gpt-oss-20b', 'openrouter')]:
            with self.subTest(model=model, provider=provider):
                request = {'model': model, 'custom_llm_provider': provider, 'messages': []}
                self.assertIsNone(await SharedAllowance().async_pre_call_deployment_hook(request, 'acompletion'))


class DirectQuotaTests(unittest.TestCase):
    def setUp(self):
        self.allowance = SharedAllowance()
        self.aliases = [DIRECT + 'gpt-4.1-mini', DIRECT + 'gpt-5.4-nano']
        self.cache = Mock(default_cooldown_time=60)
        self.cache.get_active_cooldowns.return_value = []
        rows = [{'model_info': {'id': route},
                 'litellm_params': {'model': route.removeprefix('direct:'), 'api_base': DIRECT_URL}}
                for route in self.aliases]
        rows.append({'model_info': {'id': 'openai/responses/gpt-4.1-mini'},
                     'litellm_params': {'model': 'openai/responses/gpt-4.1-mini', 'api_base': 'http://127.0.0.1:19876/v1/'}})
        self.router = SimpleNamespace(
            health=lambda: SimpleNamespace(cooldowns=self.cache),
            registry=lambda: SimpleNamespace(deployments=lambda *a, **k: rows))
        self.enterContext(patch('litellm.proxy.proxy_server.llm_router', self.router))

    def error(self, code, body=None):
        return RateLimitError('synthetic exact vendor response', 'openai', 'gpt-4.1-mini',
                             headers={'retry-after': '120'},
                             body={'error': {'code': code}} if body is None else body)

    def test_real_provider_billing_codes_hold_all_direct_aliases(self):
        for code in ('credit_balance_exhausted', 'organization_usage_limit_exceeded'):
            self.cache.reset_mock()
            error = self.error(code)
            self.allowance.direct_quota(self.aliases[0], error)
            self.assertEqual([call.args[0] for call in self.cache.add_deployment_to_cooldown.call_args_list],
                             [DIRECT, *self.aliases])
            self.assertTrue(all(call.args[1] is error and call.args[2] == 429
                                for call in self.cache.add_deployment_to_cooldown.call_args_list))

    def test_authenticated_original_response_restores_lost_structured_billing_code(self):
        for code in ('project_spend_limit_exceeded','credit_balance_exhausted'):
            self.cache.reset_mock()
            response=httpx.Response(429,json={'error':{'code':code}},request=httpx.Request('POST',DIRECT_URL+'responses'))
            error=RateLimitError('fixture', 'openai','gpt-4.1-mini', response=response,body=None)
            error.litellm_provider_origin_status=429
            self.allowance.direct_quota(self.aliases[0],error)
            self.assertEqual([c.args[0] for c in self.cache.add_deployment_to_cooldown.call_args_list],[DIRECT,*self.aliases])

    def test_no_message_only_wrong_provider_or_mapped_status_hold(self):
        for url, origin, detail in (
                (DIRECT_URL+'responses',429,{'message':'Your project has reached its configured enforced spend limit'}),
                ('https://example.invalid/v1/responses',429,{'code':'project_spend_limit_exceeded'}),
                (DIRECT_URL+'responses',400,{'code':'project_spend_limit_exceeded'}),
                (DIRECT_URL+'responses',429,{'code':['project_spend_limit_exceeded']})):
            response=httpx.Response(origin,json={'error':detail},request=httpx.Request('POST',url))
            error=RateLimitError('fixture','openai','gpt-4.1-mini',response=response,body=None)
            error.litellm_provider_origin_status=origin
            self.allowance.direct_quota(self.aliases[0],error)
        self.cache.add_deployment_to_cooldown.assert_not_called()

    def test_unrelated_or_message_only_error_does_not_hold_account(self):
        for route, error in (
            (self.aliases[0], self.error('rate_limit_exceeded')),
            (self.aliases[0], self.error(None, body='credit_balance_exhausted')),
            ('openai/responses/gpt-4.1-mini', self.error('credit_balance_exhausted')),
            (self.aliases[0], SimpleNamespace(status_code=400, body={'error': {'code': 'credit_balance_exhausted'}})),
        ):
            self.allowance.direct_quota(route, error)
        self.cache.add_deployment_to_cooldown.assert_not_called()


class CatalogSiblingTests(unittest.IsolatedAsyncioTestCase):
    async def test_malformed_openrouter_catalog_and_endpoint_rows_keep_valid_siblings(self):
        left = 'fixture/sibling-left:free'
        right = 'fixture/sibling-right:free'
        endpoint = lambda model: {'data': {'id': model, 'endpoints': [
            {'tag': 'malformed'},
            {'tag': '  ', 'status': 0, 'supported_parameters': ['tools', 'max_tokens'],
             'pricing': {'prompt': '0', 'completion': '0'}},
            {'tag': 'false-status', 'status': False, 'supported_parameters': ['tools', 'max_tokens'],
             'pricing': {'prompt': '0', 'completion': '0'}},
            {'tag': 'bad-parameters', 'status': 0, 'supported_parameters': 'tools max_tokens',
             'pricing': {'prompt': '0', 'completion': '0'}},
            {'tag': 'fixture-provider', 'status': 0,
             'supported_parameters': ['tools', 'max_tokens'],
             'pricing': {'prompt': '0', 'completion': '0'}},
        ]}}
        async def fixture_read(_, path):
            if path == 'key':
                return {'data': {'expires_at': None, 'limit': 0,
                                 'include_byok_in_limit': True,
                                 'free_model_daily_requests': {'remaining': 1}}}
            if path == 'models/user':
                valid = {'canonical_slug': None, 'supported_parameters': ['tools', 'max_tokens'],
                         'pricing': {'prompt': '0', 'completion': '0'}}
                return {'data': [{'id': left, **valid},
                                 None, {'id': 'malformed'},
                                 {'id': 'fixture/bad-parameters:free', 'supported_parameters': 'tools max_tokens',
                                  'pricing': {'prompt': '0', 'completion': '0'}},
                                 {'id': right, **valid}]}
            return endpoint(path.removeprefix('models/').removesuffix('/endpoints'))
        with patch.dict('os.environ', {'UIF_OPENROUTER_DEFERRED': ''}, clear=False), \
             patch.object(quota, 'read', new=AsyncMock(side_effect=fixture_read)):
            routes = await quota.openrouter(object())
        self.assertEqual(routes, {('openrouter/' + left, 'fixture-provider'),
                                  ('openrouter/' + right, 'fixture-provider')})

    async def test_malformed_responses_catalog_row_keeps_valid_unseen_sibling(self):
        name = 'fixture-unseen-sibling'
        malformed_endpoints = 'fixture-malformed-endpoints'
        async def fixture_read(_, path):
            self.assertEqual(path, 'models')
            return {'data': [{'id': None}, {'id': malformed_endpoints}, {'id': name}]}
        def info(model):
            return {'supports_function_calling': True, 'max_input_tokens': 8192,
                    'supported_endpoints': 17 if model.endswith(malformed_endpoints)
                    else ['/v1/responses']}
        with patch.object(quota, 'read', new=AsyncMock(side_effect=fixture_read)), \
             patch('litellm.get_model_info', side_effect=info):
            self.assertEqual(await quota.responses(object(), True),
                             {DIRECT + name: 8192})

if __name__ == '__main__':
    unittest.main()
