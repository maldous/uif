"""In-process deterministic ASGI tests, no stock provider or network call."""
import asyncio, unittest
from groq_overflow_retry import CURRENT, Request, OneGroqOversizeFallback, select_alternative, reserve_invocation

class OverflowASGI(unittest.IsolatedAsyncioTestCase):
    async def scenario(self, *, status=429, armed=True, different=True, fit=True, streaming=False, disconnect=False, expired=False, second_failure=False):
        calls=[]; sent=[]
        body=b'{"model":"uif-tools","messages":[]}'
        headers=[(b'x-litellm-call-id',b'fixture')]
        async def app(scope,receive,send):
            msg=await receive()
            self.assertEqual(msg["body"],body)
            self.assertEqual(scope["headers"],headers)
            s=CURRENT.get()
            if not s.second:
                calls.append("first")
                s.armed=armed
                s.eligible_accounts=frozenset({"openrouter"}) if different else frozenset()
                s.attempted={"groq"}
                from datetime import datetime,timezone
                s.free_proofs={"openrouter":datetime(2000,1,1,tzinfo=timezone.utc) if expired else None}
                await send({"type":"http.response.start","status":status,"headers":[]})
                await send({"type":"http.response.body","body":b'original',"more_body":False})
                return
            calls.append("filter")
            s.retry_bound=True
            rows=select_alternative(["groq","openrouter","direct-openai"],lambda x:x,lambda x:x,lambda x:x if fit else [])
            if not rows:
                await send({"type":"http.response.start","status":429,"headers":[]})
                await send({"type":"http.response.body","body":b'no fit',"more_body":False})
                return
            self.assertEqual(rows,["openrouter"])
            self.assertEqual(select_alternative(rows,lambda x:x,lambda x:x,lambda x:x),[])
            self.assertTrue(reserve_invocation("openrouter"))
            self.assertFalse(reserve_invocation("openrouter"))
            calls.append("other")
            await send({"type":"http.response.start","status":429 if second_failure else 200,"headers":[]})
            await send({"type":"http.response.body","body":b'other',"more_body":streaming})
            if streaming: await send({"type":"http.response.body","body":b'end',"more_body":False})
        wrapped=OneGroqOversizeFallback(app)
        read=False
        async def receive():
            nonlocal read
            if not read:
                read=True
                return {"type":"http.request","body":body,"more_body":False}
            if disconnect:return {"type":"http.disconnect"}
            await asyncio.Future()
        async def send(x):sent.append(x)
        await wrapped({"type":"http","method":"POST","path":"/v1/chat/completions","headers":headers},receive,send)
        self.assertIsNone(CURRENT.get())
        return calls,sent
    async def test_exact_one_other(self):
        calls,sent=await self.scenario(streaming=True)
        self.assertEqual(calls,["first","filter","other"])
        self.assertEqual(sent[0]["status"],200)
        self.assertEqual(b''.join(x.get("body",b"") for x in sent),b'otherend')
    async def test_unproven_no_attempt(self):
        for kwargs in (dict(status=200),dict(armed=False),dict(different=False)):
            calls,sent=await self.scenario(**kwargs)
            self.assertEqual(calls,["first"])
            self.assertEqual(sent[-1]["body"],b"original")
    async def test_no_current_stock_fit_preserves_refusal(self):
        calls,sent=await self.scenario(fit=False)
        self.assertEqual(calls,["first","filter"])
        self.assertEqual(sent[0]["status"],429)
        self.assertEqual(sent[-1]["body"],b"original")
    async def test_disconnect_expired_and_failed_alternate(self):
        calls,sent=await self.scenario(disconnect=True)
        self.assertEqual(calls,["first"]);self.assertEqual(sent,[])
        calls,sent=await self.scenario(expired=True)
        self.assertEqual(calls,["first","filter"])
        self.assertEqual(sent[-1]["body"],b"original")
        calls,sent=await self.scenario(second_failure=True)
        self.assertEqual(calls,["first","filter","other"])
        self.assertEqual(sent[-1]["body"],b"original")
    async def test_concurrent_isolation(self):
        (a,_),(b,_)=await asyncio.gather(self.scenario(),self.scenario(armed=False))
        self.assertEqual(a,["first","filter","other"])
        self.assertEqual(b,["first"])
    def test_only_exact_attribution_no_reservation_success(self):
        from groq_overflow_retry import audit_receipt,observe_alternate
        from owner_quota_receipt import Original
        orig=Original("11111111-1111-4111-8111-111111111111","run-0123456789abcdef","ses_fixture","22222222-2222-4222-8222-222222222222","a"*64)
        route=("openrouter/synthetic/model:free","Provider")
        s=Request(original=orig,armed=True,second=True,retry_bound=True,alternate_selected=True,
                  selected_routes={route},free_proofs={route:None},
                  last=(Exception("private synthetic failure message"),"external:groq/openai/gpt-oss-20b"))
        token=CURRENT.set(s)
        try:
            self.assertTrue(reserve_invocation(route,"openrouter"))
            self.assertEqual(audit_receipt(s)["alternate_outcome"],"unknown")
            self.assertIsNone(audit_receipt(s)["alternate_deployment"])
            data={"litellm_call_id":orig.call_id,"proxy_server_request":{"headers":{"x-litellm-call-id":orig.call_id,"x-uif-run-id":orig.run_id,"x-opencode-session-id":orig.native_session_id,"x-uif-issue-id":orig.issue_id},"body":{"messages":["private synthetic content"]}}}
            observe_alternate(orig,data,"workers","other",route)
            self.assertEqual(audit_receipt(s)["alternate_outcome"],"unknown")
            observe_alternate(orig,data,"openrouter","model@provider",route)
            s.client_status=200;s.client_complete=True
            receipt=audit_receipt(s)
            self.assertEqual(receipt["first_vendor_status"],429)
            self.assertEqual(receipt["alternate_outcome"],"stock_deployment_success")
            self.assertEqual(receipt["alternate_deployment"],"model@provider")
            self.assertIsNone(receipt["alternate_vendor_status"])
            self.assertNotIn("private synthetic",str(receipt))
            observe_alternate(orig,data,"openrouter","wrong@provider",route)
            self.assertEqual(audit_receipt(s)["alternate_outcome"],"ambiguous")
        finally:CURRENT.reset(token)

    def test_no_alternative_account_already_attempted(self):
        s=Request(second=True,retry_bound=True,attempted={"groq","openrouter"})
        tok=CURRENT.set(s)
        try:
            self.assertEqual(select_alternative(["groq","openrouter","subscription","direct-openai"],lambda x:x,lambda x:x,lambda x:x),[])
        finally:CURRENT.reset(tok)

class ExactRefusal(unittest.TestCase):
    def test_authenticated_groq_wire_only(self):
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        import sys,copy
        from groq_overflow_retry import exact_overflow
        class RateLimitError(Exception):pass
        class HTTPStatusError(Exception):pass
        modules={"httpx":NS(HTTPStatusError=HTTPStatusError),"litellm":NS(RateLimitError=RateLimitError),
                 "litellm.litellm_core_utils.exception_mapping_utils":NS(provider_origin_status=lambda e:e.origin)}
        class Response:
            status_code=429
            content=b'fixture'
            def __init__(self):
                self.request=NS(url=NS(scheme="https",host="api.groq.com",port=443,path="/openai/v1/chat/completions"))
                self.payload={"error":{"type":"tokens","code":"rate_limit_exceeded","message":"Request too large for model `openai/gpt-oss-20b` in organization `synthetic` on tokens per minute (TPM): Limit 8000, Requested 8564, reduce message."}}
            def json(self):return self.payload
        def error():
            e=RateLimitError();e.status_code=429;e.origin=429;e.llm_provider="groq";e.category="vendor_rate_limit";e.response=Response();original=HTTPStatusError();original.response=e.response;e.__cause__=original;return e
        route="external:groq/openai/gpt-oss-20b"
        with patch.dict(sys.modules,modules):
            self.assertTrue(exact_overflow(error(),route))
            from groq_overflow_retry import decision_receipt, failure,finish,pre,Request
            from owner_quota_receipt import Original
            original=Original("11111111-1111-4111-8111-111111111111","run-0123456789abcdef","ses_fixture","22222222-2222-4222-8222-222222222222","a"*64)
            data={"litellm_call_id":original.call_id,"proxy_server_request":{"headers":{"x-litellm-call-id":original.call_id,"x-uif-run-id":original.run_id,"x-opencode-session-id":original.native_session_id,"x-uif-issue-id":original.issue_id}}}
            for mode in ("exact","remapped","unknown","prior","changed","different_error","different_original"):
                state=Request();token=CURRENT.set(state)
                try:
                    previous=NS(original=Original("33333333-3333-4333-8333-333333333333",original.run_id,original.native_session_id,original.issue_id,original.request_sha256)) if mode=="prior" else None
                    pre(original,data,previous)
                    final=error()
                    if mode=="unknown": failure(original,data,Exception("unknown"),"openrouter","unknown")
                    if mode=="different_error": failure(original,data,error(),"groq",route)
                    failure(original,data,final,"groq",route)
                    terminal=error() if mode in ("remapped","different_original") else final
                    if mode=="remapped":terminal.__cause__=final.__cause__
                    finish(original,{} if mode=="changed" else data,terminal)
                    self.assertEqual(state.armed,mode in ("exact","remapped"))
                finally: CURRENT.reset(token)

            self.assertFalse(exact_overflow(error(),"external:groq/openai/gpt-oss-120b"))
            for change in (
                lambda e:setattr(e,"origin",400),
                lambda e:setattr(e,"__cause__",None),
                lambda e:setattr(e,"llm_provider","openai"),
                lambda e:setattr(e,"category","litellm_rate_limit"),
                lambda e:setattr(e.response.request.url,"host","example.invalid"),
                lambda e:setattr(e.response,"status_code",400),
                lambda e:e.response.payload["error"].update(code="insufficient_quota"),
                lambda e:e.response.payload["error"].update(type="requests"),
                lambda e:e.response.payload["error"].update(message=e.response.payload["error"]["message"].replace("Requested 8564","Requested 8000")),
                lambda e:e.response.payload["error"].update(message="generic throttled")
            ):
                e=error();change(e);self.assertFalse(exact_overflow(e,route))

            state=Request(original=original,last=(error(),route),exact_first_refusal=True,
                          decision="prior_exact_retry")
            receipt=decision_receipt(state)
            self.assertEqual(receipt["reason"],"prior_exact_retry")
            self.assertEqual(set(receipt),{"event","version","call_id","run_id","session_id","reason"})
            self.assertNotIn("synthetic",str(receipt))
            for change in (
                lambda e:setattr(e,"origin",400),
                lambda e:setattr(e.response,"status_code",200),
                lambda e:e.response.payload["error"].update(code="insufficient_quota"),
                lambda e:e.response.payload["error"].update(type="requests"),
            ):
                refused=error();change(refused)
                state.last=(refused,route)
                self.assertIsNone(decision_receipt(state))
            state.last=(error(),route)
            state.exact_first_refusal=False
            self.assertIsNone(decision_receipt(state))
            state.last=(Exception("ordinary error"),route)
            self.assertIsNone(decision_receipt(state))
            state.last=(error(),"external:groq/openai/gpt-oss-120b")
            self.assertIsNone(decision_receipt(state))
