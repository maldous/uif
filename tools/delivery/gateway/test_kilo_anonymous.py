import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import httpx
import litellm
import external_free as ext
import kilo_anonymous as kilo
from quota import SharedAllowance

class KiloFixtures(unittest.IsolatedAsyncioTestCase):
    def test_dormant_named_catalog(self):
        rows=[]
        for name,(origin,cap) in kilo.MODELS.items():
            rows.append(dict(id=name,inference_provider_ids=[origin],context_length=cap,
                             isFree=True,pricing={'prompt':'0','completion':'0'},
                             supported_parameters=['tools']))
        self.assertEqual(len(ext.catalog_routes('kilo',{'data':rows})),5)
        self.assertEqual(len(ext.catalog_routes('kilo',{'data':rows+[rows[0]]})),4)
        for bad in (dict(isFree=False),dict(pricing={'prompt':'0','completion':'0.1'}),
                    dict(inference_provider_ids=['different']),dict(autoRouting={}),
                    dict(supported_parameters=[]),dict(id='kilo-auto/free')):
            self.assertFalse(ext.catalog_routes('kilo',{'data':[{**rows[0],**bad}]}))
        self.assertFalse(ext.current_account_proof_available('kilo'))
        self.assertFalse(ext.ordinary_scope_available('kilo'))
        with patch.dict(os.environ,{'UIF_KILO_KEY_FILE':'/home/user/.config/uif/kilo-delivery'}):
            self.assertEqual(ext.load_key('kilo'),'')

    async def test_never_admits_unknown_even_forged_marker(self):
        a=SharedAllowance()
        name=next(iter(kilo.MODELS))
        params=dict(model='openai/'+name, api_base=kilo.BASE,
                    metadata={'public_exchange':True}, headers={'X-UIF-Public-Exchange':'true'})
        with self.assertRaisesRegex(Exception,'trusted public whole-exchange'):
            await a.async_pre_call_deployment_hook(params,'acompletion')
        self.assertFalse(await a.external_eligible('kilo'))

    async def linked(self,name,*,substitute=False,limit=False):
        calls=[]
        def transport(request):
            data=json.loads(request.content); calls.append(data)
            self.assertEqual(str(request.url),kilo.BASE+'chat/completions')
            self.assertNotIn('authorization',request.headers)
            self.assertEqual(data['model'],name)
            if limit:
                return httpx.Response(429,headers={'x-should-retry':'false','retry-after':'45'},
                     json={'error':{'code':'PROMOTION_MODEL_LIMIT_REACHED','message':'fixture'},
                           'error_type':'rate_limit_exceeded'})
            i=len(calls)
            if i==2:
                self.assertEqual(data['messages'][-2]['tool_call_id'],'call1')
            def chunk(choices,**extra):
                return dict(id=f'fixture-{i}',object='chat.completion.chunk',created=1,
                       model='paid/model' if substitute else name,choices=choices,**extra)
            rows=[chunk([dict(index=0,delta=dict(role='assistant',tool_calls=[dict(
                index=0,id=f'call{i}',type='function',function=dict(name='record_color',
                arguments=json.dumps({'color':'blue' if i==1 else 'red'})))]),finish_reason=None)]),
                  chunk([dict(index=0,delta={},finish_reason='tool_calls')]),
                  chunk([],usage=dict(prompt_tokens=10,completion_tokens=4,total_tokens=14))]
            return httpx.Response(200,headers={'content-type':'text/event-stream'},
              content=''.join('data: '+json.dumps(c)+'\n\n' for c in rows)+'data: [DONE]\n\n')
        async with kilo.stock_client(transport=httpx.MockTransport(transport)) as client:
            messages=[dict(role='user',content='Call record_color with blue.')]
            tools=[dict(type='function',function=dict(name='record_color',parameters={
                'type':'object','properties':{'color':{'type':'string'}}}))]
            for color in ('blue','red'):
                try:
                    stream=await litellm.acompletion(model='openai/'+name,api_base=kilo.BASE,
                       api_key=kilo._INTERNAL,client=client,stream=True,num_retries=0,
                       timeout=4,messages=messages,tools=tools)
                    chunks=[p async for p in stream]
                except Exception as e:
                    if not limit:
                        raise
                    self.assertEqual(ext.cooldown_seconds('kilo',e),45)
                    self.assertEqual(len(calls),1)
                    return
                if not ext.exact_stream_attribution(chunks,name):
                    self.assertTrue(substitute)
                    self.assertEqual(len(calls),1)
                    return
                self.assertFalse(substitute or limit)
                reply=litellm.stream_chunk_builder(chunks=chunks)
                call,=reply.choices[0].message.tool_calls
                self.assertEqual(json.loads(call.function.arguments),{'color':color})
                messages.extend([dict(role='assistant',content='',tool_calls=[call.model_dump()]),
                    dict(role='tool',tool_call_id=call.id,content='Done'),
                    dict(role='user',content='Now red')])
        self.assertEqual(len(calls),2)

    async def test_stock_two_linked_all_exact_names_and_refusals(self):
        for name in kilo.MODELS:
            await self.linked(name)
        await self.linked(next(iter(kilo.MODELS)),substitute=True)
        await self.linked(next(iter(kilo.MODELS)),limit=True)

    async def test_wire_refuses_paid_override_auth_and_redirect(self):
        data={'model':next(iter(kilo.MODELS)),'messages':[{'role':'user','content':'fixture'}]}
        def req(body,**headers):
            return httpx.Request('POST',kilo.BASE+'chat/completions',json=body,
                                 headers={'authorization':'Bearer '+kilo._INTERNAL,**headers})
        for request in (req({**data,'model':'paid/model'}),req({**data,'models':['paid/model']}),
              req({**data,'provider':{'allow_fallbacks':True}}),req({**data,'tools':[{'type':'web_search'}]}),
              req(data,cookie='owner=secret'),req(data,authorization='Bearer actual'),
              req(data,**{'X-KiloCode-OrganizationId':'owner'})):
            with self.assertRaises(ValueError):
                await kilo.anonymous_wire(request)
        sends=[]
        def redirect(request):
            sends.append(request.url.host)
            return httpx.Response(307,headers={'location':'https://unrelated.invalid/'})
        async with kilo.stock_client(transport=httpx.MockTransport(redirect)) as client:
            with self.assertRaises(Exception):
                await client.chat.completions.create(**data)
        self.assertEqual(sends,['ai-gateway.kilo.ai'])

    def test_anonymous_quota_scope_only(self):
        response=SimpleNamespace(headers={'x-should-retry':'false'})
        err=SimpleNamespace(status_code=429,body={'error':{'code':'PROMOTION_MODEL_LIMIT_REACHED'}},response=response)
        self.assertEqual(ext.cooldown_seconds('kilo',err),60)
        err.body={'error':{'code':'other'}}
        self.assertIsNone(ext.cooldown_seconds('kilo',err))
        self.assertIsNone(ext.cooldown_seconds('groq',err))
