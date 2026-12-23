"""In-process deterministic ASGI tests, no stock provider or network call."""
import asyncio, unittest
from groq_overflow_retry import CURRENT, Request, OneGroqOversizeFallback, select_alternative

class OverflowASGI(unittest.IsolatedAsyncioTestCase):
    async def scenario(self, *, status=429, armed=True, different=True, fit=True, streaming=False):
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
            calls.append("other")
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b'other',"more_body":streaming})
            if streaming: await send({"type":"http.response.body","body":b'end',"more_body":False})
        wrapped=OneGroqOversizeFallback(app)
        async def receive():return {"type":"http.request","body":body,"more_body":False}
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
        modules={"litellm":NS(RateLimitError=RateLimitError),
                 "litellm.litellm_core_utils.exception_mapping_utils":NS(provider_origin_status=lambda e:e.origin)}
        class Response:
            status_code=429
            content=b'fixture'
            def __init__(self):
                self.request=NS(url=NS(scheme="https",host="api.groq.com",port=443,path="/openai/v1/chat/completions"))
                self.payload={"error":{"type":"tokens","code":"rate_limit_exceeded","message":"Request too large for model `openai/gpt-oss-20b` in organization `synthetic` on tokens per minute (TPM): Limit 8000, Requested 8564, reduce message."}}
            def json(self):return self.payload
        def error():
            e=RateLimitError();e.status_code=429;e.origin=429;e.response=Response();return e
        route="external:groq/openai/gpt-oss-20b"
        with patch.dict(sys.modules,modules):
            self.assertTrue(exact_overflow(error(),route))
            self.assertFalse(exact_overflow(error(),"external:groq/openai/gpt-oss-120b"))
            for change in (
                lambda e:setattr(e,"origin",400),
                lambda e:setattr(e.response.request.url,"host","example.invalid"),
                lambda e:setattr(e.response,"status_code",400),
                lambda e:e.response.payload["error"].update(code="insufficient_quota"),
                lambda e:e.response.payload["error"].update(type="requests"),
                lambda e:e.response.payload["error"].update(message=e.response.payload["error"]["message"].replace("Requested 8564","Requested 8000")),
                lambda e:e.response.payload["error"].update(message="generic throttled")
            ):
                e=error();change(e);self.assertFalse(exact_overflow(e,route))
