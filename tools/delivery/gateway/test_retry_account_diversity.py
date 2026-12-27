"""Offline owner receipt correlation; no credentials or provider traffic."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import httpx
from litellm import RateLimitError, Router
from litellm.router_rust.steps.callbacks import _PICK_SCOPE, _PickScope
import external_free as external
from owner_quota_receipt import Original, RetryAccountDiversity
import quota
from quota import SharedAllowance, DIRECT, DIRECT_URL

RUN = 'run-0123456789abcdef'
ISSUE = '11111111-1111-4111-8111-111111111111'
SESSION = 'ses_fixture'
CALL1 = '22222222-2222-4222-8222-222222222222'
CALL2 = '33333333-3333-4333-8333-333333333333'
ROUTE = DIRECT + 'gpt-4.1'
ADAPTER = external.Adapter('fixture-provider', 'https://fixture.invalid/v1/', 'models', 'openai/')
EXTERNAL_ROUTE = 'external:fixture-provider/free-tool-model'
CONTRACT = 'c' * 64

def original(call=CALL1, digest='a'*64, run=RUN, session=SESSION):
    return Original(call, run, session, ISSUE, digest)

def request(o):
    return {'litellm_call_id': o.call_id, 'proxy_server_request': {'headers': {
        'x-litellm-call-id':o.call_id, 'x-uif-run-id':o.run_id,
        'x-opencode-session-id':o.native_session_id, 'x-uif-issue-id':o.issue_id}}}

def error(status=429, category='vendor_rate_limit', body=None):
    response=httpx.Response(status, json=body or {'error':{'code':'rate_limit_exceeded'}},
                           request=httpx.Request('POST', DIRECT_URL+'responses'))
    result=RateLimitError('fixture', 'openai','gpt-4.1', response=response, category=category)
    result.litellm_provider_origin_status=status
    return result

class DiversityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.div=RetryAccountDiversity(self.root)
        self.log=self.root/'requests.jsonl'
    def rejected(self, e=None, *, account='direct-openai', final=None):
        o=original(); r=request(o); e=e or error();self.div.pre()
        self.div.deployment(o,r,e,account,ROUTE)
        self.div.finish(o,r,final or e)
    def receipt(self, **changes):
        row={'request_id':CALL1,'call':CALL1,'run':RUN,'session':SESSION,'issue_id':ISSUE,
             'deployment':ROUTE,'status':429}; row.update(changes)
        self.log.write_text(json.dumps(row)+'\n'); self.log.chmod(0o600)
    def test_exact_previous_terminal_and_one_time_next_retry(self):
        self.rejected(); self.receipt();self.assertIsNone(self.div.rejected_account(original()))
        self.assertEqual(self.div.rejected_account(original(CALL2)), 'direct-openai')
        self.assertIsNone(self.div.rejected_account(original(CALL2)))
    def test_no_qualified_terminal_or_foreign_correlation(self):
        for change in ({'status':200},{'call':CALL2},{'run':'run-ffffffffffffffff'},
                       {'session':'ses_other'},{'issue_id':'foreign'},{'deployment':'foreign'}):
            self.rejected();self.receipt(**change)
            self.assertIsNone(self.div.rejected_account(original(CALL2)))
        self.rejected();self.receipt()
        for o in (original(CALL2,'b'*64),original(CALL2,run='run-ffffffffffffffff'),
                  original(CALL2,session='ses_other')):self.assertIsNone(self.div.rejected_account(o))
    def test_internal_limiter_and_unknown_not_vendor_evidence(self):
        self.receipt()
        for e in (error(category='litellm_rate_limit'),error(status=400),RuntimeError('fixture')):
            self.rejected(e); self.assertIsNone(self.div.rejected_account(original(CALL2)))
    def test_multiple_candidates_cannot_claim_single_account(self):
        o=original();r=request(o);e=error();self.div.pre();self.div.deployment(o,r,e,'direct-openai',ROUTE)
        self.div.deployment(o,r,e,'groq','other');self.div.finish(o,r,e);self.receipt()
        self.assertIsNone(self.div.rejected_account(original(CALL2)))
    async def test_stock_fit_and_only_current_eligible_alternatives(self):
        from copy import deepcopy
        rows=[{'model_name':'uif-tools','litellm_params':{'model':'openai/responses/gpt-4.1','api_base':DIRECT_URL,'api_key':'fixture'},'model_info':{'id':ROUTE,'max_input_tokens':131072,quota.QUALIFICATION_CONTRACT_FIELD:CONTRACT}},
              {'model_name':'uif-tools','litellm_params':{'model':'openai/free-tool-model','api_base':ADAPTER.base_url,'api_key':'fixture'},'model_info':{'id':EXTERNAL_ROUTE,'max_input_tokens':8000,quota.QUALIFICATION_CONTRACT_FIELD:CONTRACT}}]
        router=Router(model_list=rows,enable_pre_call_checks=True,num_retries=0,set_verbose=False)
        allowance=SharedAllowance();allowance.retry_diversity=self.div
        from quota import identity
        with patch.object(external, 'adapters', return_value={ADAPTER.identifier: ADAPTER}), \
             patch('quota.external.load_key', side_effect=lambda p: 'fixture' if p == ADAPTER.identifier else ''), \
             patch('litellm.proxy.proxy_server.llm_router',router), patch('quota.workers_held',return_value=False), \
             patch.object(quota, 'qualification_contract', return_value=({}, CONTRACT)):
            eligible={identity(r['litellm_params']) for r in rows}
            self.assertIn(ROUTE,eligible)
            allowance.external_qualified[EXTERNAL_ROUTE] = allowance.external_key_id('fixture')
            for content, expected in [('short',[EXTERNAL_ROUTE]),('fixture '*17000,[ROUTE,EXTERNAL_ROUTE])]:
                self.rejected();self.receipt();allowance.owner_quota_receipt.state.set(SimpleNamespace(original=original(CALL2)))
                allowance.selection.set(eligible);scope=_PICK_SCOPE.set(_PickScope('uif-tools',None))
                try:
                    result=await allowance.async_filter_deployments('uif-tools',deepcopy(rows),messages=[{'role':'user','content':content}],request_kwargs={})
                finally:_PICK_SCOPE.reset(scope)
                self.assertEqual([r['model_info']['id'] for r in result],expected)

    async def test_unproven_combined_estimate_leaves_chat_and_responses_routing_to_stock(self):
        from copy import deepcopy
        rows=[{'model_name':'uif-tools','litellm_params':{'model':'openai/responses/gpt-4.1','api_base':DIRECT_URL,'api_key':'fixture'},'model_info':{'id':ROUTE,'max_input_tokens':131072,quota.QUALIFICATION_CONTRACT_FIELD:CONTRACT}},
              {'model_name':'uif-tools','litellm_params':{'model':'openai/free-tool-model','api_base':ADAPTER.base_url,'api_key':'fixture'},'model_info':{'id':EXTERNAL_ROUTE,'max_input_tokens':8000,quota.QUALIFICATION_CONTRACT_FIELD:CONTRACT}}]
        router=Router(model_list=rows,enable_pre_call_checks=True,num_retries=0,set_verbose=False)
        allowance=SharedAllowance();allowance.retry_diversity=self.div
        from quota import identity
        cases=(
            ({'max_tokens':1},[{'role':'user','content':'fixture'}],None),
            ({'max_output_tokens':1},None,[{'role':'user','content':'fixture'}]),
        )
        with patch.object(external, 'adapters', return_value={ADAPTER.identifier: ADAPTER}), \
             patch('quota.external.load_key', side_effect=lambda p: 'fixture' if p == ADAPTER.identifier else ''), \
             patch('litellm.proxy.proxy_server.llm_router',router), patch('quota.workers_held',return_value=False), \
             patch.object(quota, 'qualification_contract', return_value=({}, CONTRACT)):
            eligible={identity(row['litellm_params']) for row in rows}
            allowance.external_qualified[EXTERNAL_ROUTE] = allowance.external_key_id('fixture')
            for request,messages,input_value in cases:
                with self.subTest(request=request):
                    before=deepcopy(request)
                    self.rejected();self.receipt();allowance.owner_quota_receipt.state.set(SimpleNamespace(original=original(CALL2)))
                    allowance.selection.set(eligible);scope=_PICK_SCOPE.set(_PickScope('uif-tools',input_value))
                    try:
                        result=await allowance.async_filter_deployments('uif-tools',deepcopy(rows),messages=messages,request_kwargs=request)
                    finally:_PICK_SCOPE.reset(scope)
                    self.assertEqual([row['model_info']['id'] for row in result],[EXTERNAL_ROUTE])
                    self.assertEqual(request,before)

if __name__=='__main__':unittest.main()
