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

    async def test_actual_stock_groq_and_zai_local_tools(self):
        for provider,name in [('groq','openai/gpt-oss-20b'),('groq','openai/gpt-oss-120b'),
                              ('zai','glm-4.7-flash'),('zai','glm-4.5-flash'),('zai','glm-4.6v-flash')]:
            with self.subTest(provider=provider,model=name):
                await self.stock_stream(provider,name,None,True)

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

    async def stock_stream(self,provider,name,cost,expected):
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
        fixture=json.dumps(dict(messages=[dict(role='user',content='Call record_color blue')],
                         tools=[dict(type='function',function=dict(name='record_color',parameters=dict(type='object',properties=dict(color=dict(type='string')))))]))
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, 'tool.json').write_text(fixture)
            with patch('litellm.acompletion',complete),patch('quota.__file__',str(Path(directory,'quota.py'))):
                await asyncio.wait_for(allowance.qualify(router,route),timeout=12)
        await http_client.aclose()
        if expected:
            self.assertEqual(len(calls),2)
            router.aapply.assert_awaited_once()
            self.assertNotIn(route,allowance.retry)
        else:
            self.assertEqual(len(calls),1)
            router.aapply.assert_not_awaited()
            self.assertIn(route,allowance.retry)


if __name__=='__main__':
    unittest.main()
