import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
from types import SimpleNamespace

import httpx
import litellm
from openai import AsyncOpenAI

import external_free as ext
from owner_key_entry import write_new
from quota import SharedAllowance, identity


def usage(remaining=400000):
    return dict(object='usage', plan=None, subscription=None, user={'name':None}, windows=[],
                wallet=None, free_tokens={'limit_per_day':500000,'remaining':remaining})


def row(name='qwen/model:free', provider='xkiro'):
    if provider=='xkiro':
        return dict(id=name, modality='chat', access_tier='free', capabilities={'tools':True},
                    pricing={'input':0,'output':0}, context_length=12345)
    return dict(id=name, supports_tool_calling=True, data_used_for_training=False,
                input_price=0, output_price=0, pricing=[dict(input_price=0,output_price=0)],
                context_window=12345)


class ExternalFixtures(unittest.IsolatedAsyncioTestCase):
    def test_explicit_file_binding_and_no_secret_storage_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            root.chmod(0o700)
            key='synthetic-not-provider-credential'
            file=write_new(root,'xkiro',key)
            with patch.dict(os.environ,{},clear=True):
                self.assertEqual(ext.load_key('xkiro',root),'')
                os.environ['UIF_XKIRO_KEY_FILE']=str(file)
                self.assertEqual(ext.load_key('xkiro',root),key)
                file.chmod(0o600)
                self.assertEqual(ext.load_key('xkiro',root),'')
                file.chmod(0o400)
                os.link(file,root/'alias')
                self.assertEqual(ext.load_key('xkiro',root),'')

    def test_exact_origin_and_model_no_alias(self):
        params={'api_base':ext.BASES['xkiro'],'model':'openai/qwen/model:free'}
        self.assertEqual(identity(params),'external:xkiro/qwen/model:free')
        self.assertNotEqual(identity({**params,'api_base':'https://api.xkiro.com.evil/v1/'}),identity(params))
        self.assertEqual(identity({'model':'openrouter/a/b:free','extra_body':{'provider':{'only':['tag']}}}),('openrouter/a/b:free','tag'))
        self.assertIsNone(ext.split('external:xkiro/auto'))

    def test_exact_free_and_no_paid_or_training_route(self):
        self.assertIs(ext.xkiro_entitlement(usage()),True)
        self.assertIsNone(ext.xkiro_entitlement(usage(0)))
        for bad in [dict(plan='paid'),dict(wallet={'balance_usd':'1'}),dict(free_tokens={'remaining':None,'limit_per_day':None})]:
            try:
                value=ext.xkiro_entitlement({**usage(),**bad})
            except KeyError:
                value=False
            self.assertIs(value,False)
        valid=row()
        rows=[valid,{**valid,'id':'other/paid','access_tier':'paid'}, {**valid,'id':'policy/auto'}]
        self.assertEqual(ext.catalog_routes('xkiro',{'data':rows}),{'external:xkiro/qwen/model:free':12345})
        valid=row('google/gemma-4-31b-it','requesty')
        rows=[valid,{**valid,'id':'nvidia/model','data_used_for_training':True},
              {**valid,'id':'policy/free'},{**valid,'id':'paid/model','input_price':1}]
        self.assertEqual(ext.catalog_routes('requesty',{'data':rows}),{'external:requesty/google/gemma-4-31b-it':12345})

    async def test_metadata_mock_unknown_exhausted_and_healthy_independent(self):
        allowance=SharedAllowance()
        allowance.external_keys={'xkiro':'synthetic-xkiro','requesty':'synthetic-requesty'}
        remaining=0
        def transport(request):
            if request.url.host=='api.xkiro.com':
                if request.url.path=='/v1/usage':
                    return httpx.Response(200,json=usage(remaining))
                return httpx.Response(200,json={'data':[row()]})
            elif request.url.host=='router.requesty.ai':
                return httpx.Response(200,json={'data':[row('google/gemma-4-31b-it','requesty')]})
            raise AssertionError('unexpected host')
        original=httpx.AsyncClient
        with patch('quota.httpx.AsyncClient',side_effect=lambda **kwargs:original(transport=httpx.MockTransport(transport),**kwargs)):
            self.assertIsNone(await allowance.external_eligible('xkiro'))
            self.assertIn('external:requesty/google/gemma-4-31b-it',await allowance.external_eligible('requesty'))
            remaining=None
            self.assertIs(await allowance.external_eligible('xkiro'),False)
            remaining=1000
            self.assertIn('external:xkiro/qwen/model:free',await allowance.external_eligible('xkiro'))

    async def test_account_hold_keeps_other_routes_available(self):
        allowance=SharedAllowance()
        routes={'external:xkiro/qwen/model:free','external:xkiro/other/model:free',
                'external:requesty/google/gemma-4-31b-it','openai/responses/gpt'}
        allowance.selection.set(routes)
        allowance.external_qualified = {r: allowance.external_key_id('fixture') for r in routes if ext.split(r)}
        self.enterContext(patch.object(ext, 'load_key', return_value='fixture'))
        error=SimpleNamespace(status_code=429,body={'error':{'code':'free_token_quota_exceeded'}})
        allowance.external_quota('external:xkiro/qwen/model:free',error)
        def deployment(route):
            parsed=ext.split(route)
            params=dict(model='openai/'+parsed[1],api_base=ext.BASES[parsed[0]]) if parsed else dict(model=route,api_base='http://127.0.0.1:1/v1/')
            return {'litellm_params':params}
        with patch.dict(os.environ,{'UIF_PLAN_URL':'http://127.0.0.1:1/v1/'},clear=True):
            self.assertEqual(await allowance.async_filter_deployments('uif-tools',[deployment(r) for r in sorted(routes)]),
                             [deployment(r) for r in sorted(routes) if not r.startswith('external:xkiro')])

    def test_groq_and_zai_exact_documented_models_only(self):
        official={"object":"list","data":[
            {"id":"openai/gpt-oss-120b","active":True,"context_window":131072},
            {"id":"openai/gpt-oss-20b","active":False},
            {"id":"qwen/qwen3.8-27b","active":True},
            {"id":"openai/gpt-oss-safeguard-20b","active":True},
            {"id":"whisper-large-v3","active":True}]}
        self.assertEqual(ext.catalog_routes('groq',official),{'external:groq/openai/gpt-oss-120b':131072})
        self.assertEqual(ext.catalog_routes('zai',{'data':[
            {'id':'glm-4.7-flash'},{'id':'glm-4.5-flash'},{'id':'glm-4.6v-flash'},
            {'id':'glm-5.3-flash'},{'id':'glm-4.7-flashx'},{'id':'glm-4.7'}]}),{
                'external:zai/glm-4.7-flash':200000,
                'external:zai/glm-4.5-flash':128000,
                'external:zai/glm-4.6v-flash':128000})
        for provider, name in [('groq','openai/gpt-oss-20b'),('zai','glm-4.6v-flash')]:
            params={'model': ext.native_model(provider,name),'api_base':ext.BASES[provider]}
            self.assertEqual(identity(params),f'external:{provider}/{name}')
            self.assertNotEqual(identity({**params,'api_base':'https://wrong.invalid/v1/'}),identity(params))
            self.assertIsNone(ext.split(f'external:{provider}/paid/not-known'))

    async def test_direct_candidates_hosted_paid_tools_refused_without_affecting_others(self):
        allowance=SharedAllowance()
        for provider,name in [('groq','openai/gpt-oss-20b'),('zai','glm-4.7-flash')]:
            params={'model':ext.native_model(provider,name),'api_base':ext.BASES[provider],
                    'tools':[{'type':'function','function':{'name':'local'}}]}
            immediate=await allowance.async_pre_call_deployment_hook(params,'acompletion')
            if provider=='groq':
                self.assertEqual(immediate['service_tier'],'on_demand')
                response=await allowance.async_pre_call_deployment_hook(
                    {**params,'service_tier':'auto'},'aresponses')
                self.assertEqual(response['service_tier'],'default')
            else:
                self.assertIsNone(immediate)
                self.assertNotIn('service_tier',await allowance.async_pre_call_deployment_hook(
                    {**params,'service_tier':'auto'},'acompletion'))
            for forbidden in ({'tools':[{'type':'web_search'}]},
                              {'web_search_options':{}}, {'service_tier':'flex'},
                              {'extra_body':{'tools':[{'type':'mcp'}]}}):
                with self.assertRaisesRegex(Exception,"local function tools"):
                    await allowance.async_pre_call_deployment_hook({**params,**forbidden},'acompletion')
            self.assertIsNone(await allowance.async_pre_call_deployment_hook(
                {**params,'api_base':'https://unrelated.invalid/v1/','tools':[{'type':'web_search'}]},'acompletion'))

    async def test_groq_foreign_reasoning_details_at_actual_stock_wire(self):
        from copy import deepcopy
        from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler
        allowance = SharedAllowance()
        for name in ('openai/gpt-oss-20b', 'openai/gpt-oss-120b'):
            request = {
                'model': ext.native_model('groq', name), 'api_base': ext.BASES['groq'],
                'messages': [
                    {'role': 'user', 'content': 'fixture'},
                    {'role': 'assistant', 'content': 'visible',
                     'reasoning_details': [{'type': 'reasoning.text', 'text': 'private-fixture'}],
                     'tool_calls': [{'id': 'call_fixture', 'type': 'function',
                                     'function': {'name': 'local', 'arguments': '{}'}}]},
                    {'role': 'tool', 'tool_call_id': 'call_fixture', 'content': 'result'},
                ],
                'tools': [{'type': 'function', 'function': {'name': 'local',
                           'parameters': {'type': 'object', 'properties': {}}}}],
            }
            original = deepcopy(request)
            calls = []
            def transport(http_request):
                data = json.loads(http_request.content)
                calls.append(data)
                assistant = data['messages'][1]
                if 'reasoning_details' in assistant:
                    return httpx.Response(400, json={'error': {'message':
                        'messages: reasoning_details unsupported', 'type': 'invalid_request_error'}})
                self.assertEqual(assistant['content'], 'visible')
                self.assertEqual(assistant['tool_calls'][0]['id'], 'call_fixture')
                self.assertEqual(data['messages'][2]['tool_call_id'], 'call_fixture')
                self.assertEqual(data['messages'][2]['content'], 'result')
                self.assertNotIn('private-fixture', json.dumps(data))
                self.assertEqual(data['service_tier'], 'on_demand')
                return httpx.Response(200, json={'id': 'fixture', 'object': 'chat.completion',
                    'created': 1, 'model': name, 'choices': [{'index': 0,
                    'message': {'role': 'assistant', 'content': 'done'}, 'finish_reason': 'stop'}],
                    'usage': {'prompt_tokens': 5, 'completion_tokens': 2, 'total_tokens': 7}})
            normalized = await allowance.async_pre_call_deployment_hook(request, 'acompletion')
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http_client:
                result = await litellm.acompletion(**normalized, api_key='synthetic-not-real',
                    client=AsyncHTTPHandler(client=http_client), timeout=4, num_retries=0)
            self.assertEqual(result.choices[0].message.content, 'done')
            self.assertEqual(len(calls), 1)
            self.assertEqual(request, original)
            self.assertIsNone(await allowance.async_pre_call_deployment_hook(
                {**request, 'api_base': 'https://unrelated.invalid/v1/'}, 'acompletion'))
            self.assertEqual(request, original)

    async def test_groq_zai_generic_rate_limit_not_unjustified_account_hold(self):
        allowance=SharedAllowance()
        error=SimpleNamespace(status_code=429,body={'error':{'message':'shared account full'}},
                              response=SimpleNamespace(headers={'retry-after':'10'}))
        for provider,name in [('groq','openai/gpt-oss-20b'),('zai','glm-4.7-flash')]:
            allowance.external_quota(f'external:{provider}/{name}',error)
            self.assertEqual(allowance.external_holds,{})
            self.assertFalse(allowance.external_held(f'external:{provider}/{name}'))

    async def test_groq_zai_current_authenticated_catalog_unknown_refuses_only_account(self):
        allowance=SharedAllowance()
        allowance.external_keys={'groq':'synthetic-groq','zai':'synthetic-zai'}
        def transport(request):
            self.assertIn(request.headers.get('Authorization'),('Bearer synthetic-groq','Bearer synthetic-zai'))
            if request.url.host=='api.groq.com':
                return httpx.Response(401,json={'error':'synthetic'})
            self.assertEqual(request.url.path,'/api/paas/v4/models')
            return httpx.Response(200,json={'data':[{'id':'glm-4.7-flash'},{'id':'glm-5.3-flash'}]})
        original=httpx.AsyncClient
        with patch('quota.httpx.AsyncClient',side_effect=lambda **kw:original(
                transport=httpx.MockTransport(transport),**kw)):
            self.assertIs(await allowance.external_eligible('groq'),False)
            self.assertEqual(await allowance.external_eligible('zai'),{'external:zai/glm-4.7-flash':200000})

    @staticmethod
    def bazaar_key(**overrides):
        return {'data':dict(usage_scope='key',is_free_tier=True,
                            is_management_key=False,is_provisioning_key=False,
                            limit=None,limit_remaining=0,expires_at=None,**overrides)}

    @staticmethod
    def bazaar_row(name='qwen/qwen3.7-flash:free',**overrides):
        return dict(id=name,pricing={'prompt':'0','completion':'0'},
                    architecture={'input_modalities':['text'],'output_modalities':['text']},
                    context_length=123456,**overrides)

    def test_bazaar_key_credits_named_model_only(self):
        key=self.bazaar_key()
        credits={'data':{'total_credits':0}}
        self.assertTrue(ext.bazaarlink_entitlement(key,credits))
        for bad in ({'is_free_tier':False},{'is_management_key':True},
                    {'is_provisioning_key':True},{'limit_remaining':1},{'usage_scope':'organization'}):
            self.assertFalse(ext.bazaarlink_entitlement({'data':{**key['data'],**bad}},credits))
        self.assertFalse(ext.bazaarlink_entitlement(key,{'data':{'total_credits':'0.01'}}))
        valid=self.bazaar_row()
        paid={**self.bazaar_row('provider/paid:free'),'pricing':{'prompt':'0.01','completion':'0'}}
        rows=[valid,paid,self.bazaar_row('auto:free'),self.bazaar_row('provider/plain'),
              self.bazaar_row('provider/floor:floor')]
        self.assertEqual(ext.catalog_routes('bazaarlink',{'data':rows}),{
            'external:bazaarlink/qwen/qwen3.7-flash:free':123456})
        self.assertEqual(identity({'api_base':ext.BASES['bazaarlink'],
                    'model':'openai/qwen/qwen3.7-flash:free'}),
                    'external:bazaarlink/qwen/qwen3.7-flash:free')

    async def test_bazaar_metadata_and_exact_receipt(self):
        allowance=SharedAllowance()
        allowance.external_keys={'bazaarlink':'synthetic-key-no-real'}
        mode='good'
        def transport(request):
            self.assertEqual(request.url.host,'api.bazaarlink.ai')
            self.assertEqual(request.headers.get('Authorization'),'Bearer synthetic-key-no-real')
            if request.url.path=='/v1/key':
                return httpx.Response(200,json=self.bazaar_key())
            if request.url.path=='/v1/credits':
                return httpx.Response(200,json={'data':{'total_credits':0 if mode!='funded' else 1}})
            if request.url.path=='/v1/models':
                return httpx.Response(200,json={'data':[self.bazaar_row()]})
            self.assertEqual(request.url.path,'/v1/generation')
            self.assertEqual(request.url.params['id'],'fixture-id')
            return httpx.Response(200,json={'data':{'id':'wrong-id' if mode=='wrong' else 'fixture-id',
              'model':'qwen/qwen3.7-flash','status':200,'provider':'actual-host',
              'usage':{'cost':0 if mode!='paid' else .01}}})
        original=httpx.AsyncClient
        with patch('quota.httpx.AsyncClient',side_effect=lambda **kw:original(
                transport=httpx.MockTransport(transport),**kw)):
            self.assertEqual(await allowance.external_eligible('bazaarlink'),{
                'external:bazaarlink/qwen/qwen3.7-flash:free':123456})
            self.assertTrue(await allowance.bazaarlink_zero_receipt('qwen/qwen3.7-flash:free','fixture-id'))
            for mode in ('wrong','paid'):
                self.assertFalse(await allowance.bazaarlink_zero_receipt('qwen/qwen3.7-flash:free','fixture-id'))
            mode='funded'
            self.assertFalse(await allowance.external_eligible('bazaarlink'))

    async def test_bazaar_enforces_header_and_no_routing_override(self):
        allowance=SharedAllowance()
        args={'model':'openai/qwen/qwen3.7-flash:free','api_base':ext.BASES['bazaarlink'],
              'tools':[{'type':'function','function':{'name':'local'}}],
              'headers':{'x-free-fallback':'true','Other':'safe'},
              'extra_headers':{'X-Free-FALLBACK':'true'}}
        normalized=await allowance.async_pre_call_deployment_hook(args,'acompletion')
        self.assertEqual(normalized['headers'],{'Other':'safe','X-Free-Fallback':'false'})
        self.assertEqual(normalized['extra_headers'],{'X-Free-Fallback':'false'})
        for bad in ({'model':'openai/qwen/paid'},{'models':['paid']},{'provider':{'allow_fallbacks':True}},
                    {'plugins':[{'id':'web'}]},{'extra_body':{'models':['paid']}},{'extra_body':{'model':'paid'}},
                    {'tools':[{'type':'web_search'}]}):
            with self.assertRaisesRegex(Exception,'named local function'):
                await allowance.async_pre_call_deployment_hook({**args,**bad},'acompletion')

    async def test_bazaar_shared_rate_scope_only_exact_metadata(self):
        allowance=SharedAllowance()
        route='external:bazaarlink/qwen/qwen3.7-flash:free'
        error=SimpleNamespace(status_code=429,body={'error':{'code':'host_busy'}},
                              response=SimpleNamespace(headers={'retry-after':'15'}))
        allowance.external_quota(route,error)
        self.assertFalse(allowance.external_held(route))
        error.body={'error':{'code':429}}
        error.response.headers['x-ratelimit-remaining']='0'
        allowance.external_quota(route,error)
        self.assertTrue(allowance.external_held('external:bazaarlink/other/model:free'))
        self.assertFalse(allowance.external_held('external:requesty/google/gemma-4-31b-it'))

    async def test_actual_stock_bazaar_named_free_header_and_cost_receipt(self):
        await self.stock_stream('bazaarlink','qwen/qwen3.7-flash:free',0,True)
        await self.stock_stream('bazaarlink','qwen/qwen3.7-flash:free',0.01,False)

    async def test_actual_stock_groq_and_zai_local_tools(self):
        for provider,name in [('groq','openai/gpt-oss-20b'),('groq','openai/gpt-oss-120b'),
                              ('zai','glm-4.7-flash'),('zai','glm-4.5-flash'),('zai','glm-4.6v-flash')]:
            with self.subTest(provider=provider,model=name):
                await self.stock_stream(provider,name,None,True)

    async def test_groq_free_native_fit_preserves_healthy_large_context_alternatives(self):
        from litellm import Router
        from copy import deepcopy
        routes = [
            {'model_name': 'uif-tools',
             'litellm_params': {'model': 'groq/openai/gpt-oss-'+name,
                                'api_base': ext.BASES['groq'], 'api_key': 'synthetic-not-real'},
             'model_info': {'id': name, 'supports_function_calling': True,
                            'max_input_tokens': 8000, 'uif_catalog_context_window': 131072}}
            for name in ('20b', '120b')]
        routes.append({'model_name': 'uif-tools',
                       'litellm_params': {'model': 'openai/gpt-4.1', 'api_key': 'synthetic-not-real'},
                       'model_info': {'id': 'independent', 'supports_function_calling': True,
                                      'max_input_tokens': 131072}})
        router = Router(model_list=routes, enable_pre_call_checks=True,
                        num_retries=0, set_verbose=False)
        rows = router.registry().deployments('uif-tools', source='named')
        original = deepcopy(rows)
        def ids(result):
            return {row['model_info']['id'] for row in result}
        small_history = [{'role': 'user', 'content': 'fixture'}]
        large_history = [
            {'role': 'user', 'content': 'fixture'},
            {'role': 'assistant', 'content': '', 'tool_calls': [
                {'id': 'call_fixture', 'type': 'function',
                 'function': {'name': 'local', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'call_fixture', 'content': 'fixture ' * 56000},
        ]
        # Test history and schema pressure independently; both must count.
        for history, description, expected in (
            (small_history, 'test', {'20b','120b','independent'}),
            (large_history, 'test', {'independent'}),
            (small_history, 'schema ' * 56000, {'independent'}),
        ):
            for dialect in ('chat', 'responses'):
                function = {'name': 'local', 'description': description,
                            'parameters': {'type':'object','properties':{}}}
                chat_tools = [{'type':'function','function':function}]
                response_tools = [{'type':'function',**function}]
                if dialect == 'chat':
                    kwargs = {'messages': history, 'request_kwargs': {'tools': chat_tools}}
                else:
                    inputs = []
                    for message in history:
                        if message['role'] == 'tool':
                            inputs.append({'type':'function_call_output',
                                           'call_id':message['tool_call_id'],
                                           'output':message['content']})
                        elif message['role'] == 'assistant':
                            inputs.append({'type':'function_call','call_id':'call_fixture',
                                           'name':'local','arguments':'{}'})
                        else:
                            inputs.append(message)
                    kwargs = {'input': inputs, 'request_kwargs': {
                              'instructions':'fixture','tools':response_tools}}
                untouched = deepcopy(kwargs)
                # Actual installed stock fit check and tokenizer; no injected
                # token count, no upstream call, unchanged request.
                result = router._pre_call_checks(model='uif-tools',
                            healthy_deployments=rows, **kwargs)
                self.assertEqual(ids(result), expected, dialect)
                self.assertEqual(kwargs, untouched)
        self.assertEqual(rows, original)

    async def test_new_direct_reported_positive_cost_refuses(self):
        await self.stock_stream('zai','glm-4.7-flash',0.01,False)

    async def test_actual_stock_streaming_two_linked_tool_calls(self):
        for provider,name in [('requesty','google/gemma-4-31b-it'),('xkiro','qwen/model:free')]:
            with self.subTest(provider=provider):
                await self.stock_stream(provider,name,0,True)

    async def test_actual_requesty_cost_missing_positive_fail(self):
        for cost in [None, 0.0001]:
            with self.subTest(cost=cost):
                await self.stock_stream('requesty','google/gemma-4-31b-it',cost,False)

    async def test_binding_disappears_during_router_update(self):
        await self.stock_stream('requesty','google/gemma-4-31b-it',0,True,rotate=True)

    async def stock_stream(self,provider,name,cost,expected,*,rotate=False):
        allowance=SharedAllowance()
        allowance.external_keys={provider:'synthetic-not-real-key'}
        route=f'external:{provider}/{name}'
        allowance.windows[route]=12345
        calls=[]
        def transport(request):
            data=json.loads(request.content)
            calls.append(data)
            i=len(calls)
            self.assertEqual(str(request.url),ext.BASES[provider]+'chat/completions')
            self.assertEqual(data['model'],name)
            self.assertNotIn('provider',data)
            if provider=='bazaarlink':
                self.assertEqual(request.headers.get('X-Free-Fallback'),'false')
            if i==2:
                self.assertEqual(data['messages'][-2]['tool_call_id'],'call1')
            chunks=[]
            def chunk(choices,**extra):
                return dict(id=f'synthetic-{i}',object='chat.completion.chunk',created=1,
                          model=data['model'],choices=choices,**extra)
            chunks.append(chunk([dict(index=0,delta=dict(role='assistant',tool_calls=[dict(
                index=0,id=f'call{i}',type='function',function=dict(name='record_color',arguments=json.dumps({'color':'blue' if i==1 else 'red'})))]),finish_reason=None)]))
            chunks.append(chunk([dict(index=0,delta={},finish_reason='tool_calls')]))
            usage_data=dict(prompt_tokens=10,completion_tokens=4,total_tokens=14)
            if cost is not None:
                usage_data['cost']=cost
            chunks.append(chunk([],usage=usage_data))
            return httpx.Response(200,headers={'content-type':'text/event-stream'},
                 content=''.join('data: '+json.dumps(c)+'\n\n' for c in chunks)+'data: [DONE]\n\n')
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport))
        if provider == 'groq':
            from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler
            client=AsyncHTTPHandler(client=http_client)
        else:
            client=AsyncOpenAI(api_key='synthetic-not-real-key',base_url=ext.BASES[provider],
                           http_client=http_client,max_retries=0)
        original=litellm.acompletion
        async def complete(**kw):
            return await original(client=client,timeout=4,**kw)
        router=SimpleNamespace(aapply=AsyncMock(),retry_after=60)
        if rotate:
            async def rotate_during_update(*args):
                with patch.object(ext, "load_key", return_value=""):
                    allowance.refresh_external_keys()
                with patch.object(ext, "load_key", side_effect=lambda p: "synthetic-not-real-key" if p == provider else ""):
                    allowance.refresh_external_keys()
            router.aapply.side_effect = rotate_during_update
        def receipt_transport(request):
            self.assertEqual(request.url.host,'api.bazaarlink.ai')
            self.assertEqual(request.url.path,'/v1/generation')
            response_id=request.url.params['id']
            self.assertEqual(response_id,'synthetic-'+str(len(calls)))
            return httpx.Response(200,json={'data':dict(id=response_id,model=name.removesuffix(':free'),
                   status=200,provider='synthetic-actual-host',usage={'cost':cost})})
        fixture=json.dumps(dict(messages=[dict(role='user',content='Call record_color blue')],
                         tools=[dict(type='function',function=dict(name='record_color',parameters=dict(type='object',properties=dict(color=dict(type='string')))))]))
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, 'tool.json').write_text(fixture)
            original_httpx=httpx.AsyncClient
            def receipt_client(**kwargs):
                return original_httpx(transport=httpx.MockTransport(receipt_transport),**kwargs)
            with patch('litellm.acompletion',complete),patch('quota.__file__',str(Path(directory,'quota.py'))):
                if provider=='bazaarlink':
                    with patch('quota.httpx',SimpleNamespace(AsyncClient=receipt_client)):
                        await asyncio.wait_for(allowance.qualify(router,route),timeout=12)
                else:
                    await asyncio.wait_for(allowance.qualify(router,route),timeout=12)
        await http_client.aclose()
        if rotate:
            router.aapply.assert_awaited_once()
            self.assertFalse(allowance.external_binding_ready(route))
            self.assertNotIn(route, allowance.external_qualified)
            return
        if expected:
            self.assertEqual(len(calls),2)
            router.aapply.assert_awaited_once()
            info = router.aapply.await_args.args[0].upsert[0].model_info.model_dump()
            self.assertEqual(info['max_input_tokens'], 8000 if provider == 'groq' else 12345)
            if provider == 'groq':
                self.assertEqual(info['uif_catalog_context_window'], 12345)
                self.assertEqual(allowance.windows[route], 12345)
            if provider=='bazaarlink':
                deployment=router.aapply.await_args.args[0].upsert[0]
                self.assertEqual(deployment.litellm_params.extra_headers,
                                 {'X-Free-Fallback':'false'})
                self.assertEqual(identity(deployment.litellm_params.model_dump()),route)
            self.assertNotIn(route,allowance.retry)
        else:
            self.assertEqual(len(calls),1)
            router.aapply.assert_not_awaited()
            self.assertIn(route,allowance.retry)


if __name__=='__main__':
    unittest.main()
