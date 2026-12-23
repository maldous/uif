"""Single approved request-local Groq Free oversize fallback.

No independent router, provider credentials, body logs, persistence or
ordinary retry-policy change. The existing stock ASGI proxy handles both
attempts, authentication, access, health and deployment selection.
"""
from contextvars import ContextVar
from dataclasses import dataclass, field
import re
from owner_quota_receipt import binding

CURRENT = ContextVar("uif_groq_overflow_request", default=None)
# An oversized or non-JSON request still follows normal gateway behavior;
# it simply cannot be replayed by this bounded in-memory proof.
MAX_CAPTURE = 2 * 1024 * 1024
MAX_ERROR = 65536
MODELS = {"external:groq/openai/gpt-oss-20b", "external:groq/openai/gpt-oss-120b"}
OVERFLOW = re.compile(
    r'''^Request too large for model [`'"](?P<model>openai/gpt-oss-(?:20|120)b)[`'"]'''
    r"[^\r\n]*?on tokens per minute \(TPM\): Limit (?P<limit>[0-9]+), Requested (?P<requested>[0-9]+)(?:[., ]|$)"
)

def exact_overflow(error, deployment):
    """Authenticated original Groq wire refusal, never a caller error string."""
    if deployment not in MODELS:
        return False
    from litellm import RateLimitError
    from litellm.litellm_core_utils.exception_mapping_utils import provider_origin_status
    if not (isinstance(error, RateLimitError) and error.status_code == 429
            and provider_origin_status(error) == 429):
        return False
    response = getattr(error, "response", None)
    try:
        url = response.request.url
        if (response.status_code != 429 or url.scheme != "https"
                or url.host != "api.groq.com" or url.port not in (None,443)
                or url.path not in ("/openai/v1/chat/completions", "/openai/v1/responses")
                or len(response.content) > MAX_ERROR):
            return False
        body = response.json()
        detail = body.get("error") if type(body) is dict else None
        if type(detail) is not dict or detail.get("type") != "tokens" or detail.get("code") != "rate_limit_exceeded":
            return False
        message = detail.get("message")
        match = OVERFLOW.match(message) if type(message) is str else None
        return bool(match and deployment == "external:groq/"+match["model"]
                    and int(match["limit"]) == 8000 and int(match["requested"]) > int(match["limit"]))
    except (AttributeError, ValueError, TypeError, RuntimeError):
        return False

@dataclass
class Request:
    original: object = None
    eligible: frozenset = frozenset()
    eligible_accounts: frozenset = frozenset()
    attempted: set = field(default_factory=set)
    last: object = None
    armed: bool = False
    second: bool = False
    alternate_selected: bool = False
    retry_bound: bool = False
    selected_routes: set = field(default_factory=set)
    second_provider_started: bool = False

def exact_binding(original, data):
    return original is not None and binding(data) == (original.call_id, original.run_id,
        original.native_session_id, original.issue_id)

def pre(original, data):
    s = CURRENT.get()
    if s is None:
        return None
    if s.second:
        # Router-private retry controls only; original wire body is unchanged.
        if s.original != original or not exact_binding(original,data):
            raise ValueError("exact approved Groq retry binding unavailable")
        s.retry_bound = True
        data["num_retries"] = 0
        data["max_fallbacks"] = 0
        return s.eligible
    s.original = original
    return None

def available(eligible,account_for):
    s = CURRENT.get()
    if s is not None and not s.second:
        s.eligible = frozenset(eligible)
        s.eligible_accounts = frozenset(account for route in eligible if (account:=account_for(route)) not in (None,"groq","direct-openai","subscription"))

def failure(original,data,error,account,deployment):
    s = CURRENT.get()
    if s is None:
        return
    if account:
        s.attempted.add(account)
    if s.second:
        s.second_provider_started = True
        return
    s.last = (error, deployment) if (exact_binding(original,data)
        and s.original == original and account == "groq"
        and exact_overflow(error,deployment)) else None

def finish(original,data,error):
    s = CURRENT.get()
    if s is None or s.second:
        return
    s.armed = bool(s.last and s.original == original and exact_binding(original,data)
        and s.last[0] is error and exact_overflow(error,s.last[1]))

def select_alternative(rows, account_for, route_for, stock_fit):
    """Only the same stock current healthy+eligible fit set can qualify."""
    s = CURRENT.get()
    if s is None or not s.second:
        return None
    if not s.retry_bound or s.alternate_selected or s.second_provider_started:
        return []
    free = [r for r in rows if (account := account_for(r)) not in
            (None,"groq","direct-openai","subscription") and account not in s.attempted]
    if not free:
        return []
    try:
        fit = list(stock_fit(free))
    except Exception:
        return []
    if not fit or any(row not in free for row in fit):
        return []
    s.selected_routes = {route_for(row) for row in fit}
    s.alternate_selected = bool(s.selected_routes)
    return fit if s.alternate_selected else []

class OneGroqOversizeFallback:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope.get("type") != "http" or scope.get("method") != "POST"
                or scope.get("path") not in ("/v1/chat/completions","/v1/responses","/chat/completions","/responses")):
            return await self.app(scope,receive,send)
        state = Request()
        token = CURRENT.set(state)
        captured = bytearray()
        capture_ok = True
        complete = False
        original_scope = dict(scope)
        original_scope["headers"] = list(scope.get("headers",()))
        if isinstance(scope.get("state"),dict): original_scope["state"] = dict(scope["state"])
        deferred = []
        deferred_bytes = 0
        holding = False
        output_committed = False
        async def capture_receive():
            nonlocal capture_ok, complete
            msg = await receive()
            if msg.get("type") == "http.request":
                part = msg.get("body",b"")
                if capture_ok and len(captured)+len(part) <= MAX_CAPTURE:
                    captured.extend(part)
                else:
                    capture_ok = False
                    captured.clear()
                if not msg.get("more_body",False):
                    complete = True
            elif msg.get("type") == "http.disconnect":
                capture_ok = False
            return msg
        async def first_send(msg):
            nonlocal holding,output_committed,deferred_bytes
            if msg["type"]=="http.response.start":
                holding = msg.get("status")==429 and state.armed and capture_ok and complete
            if holding:
                deferred.append(msg)
                deferred_bytes+=len(msg.get("body",b""))
                if deferred_bytes>MAX_ERROR or msg.get("type") not in ("http.response.start","http.response.body"):
                    holding=False
                    for event in deferred:
                        await send(event)
                    deferred.clear()
                    output_committed=True
                return
            output_committed=True
            await send(msg)
        try:
            try:
                await self.app(scope,capture_receive,first_send)
            except Exception:
                for event in deferred: await send(event)
                raise
            if not (holding and not output_committed and state.armed and capture_ok and complete
                    and (state.eligible_accounts-state.attempted)
                    and deferred and deferred[-1].get("type")=="http.response.body"
                    and not deferred[-1].get("more_body",False)):
                if deferred:
                    for event in deferred: await send(event)
                return
            # The first stock call fully completed its verified HTTP429, no
            # downstream output. Second pass reauthenticates the same exact
            # request through stock app; no alternative is called until
            # stock filter proves a distinct currently eligible Free route.
            state.second=True
            sent_body=False
            passed=False
            async def replay_receive():
                nonlocal sent_body
                if not sent_body:
                    sent_body=True
                    return {"type":"http.request","body":bytes(captured),"more_body":False}
                return await receive()
            async def second_send(msg):
                nonlocal passed
                if msg["type"]=="http.response.start":
                    passed=200<=msg.get("status",0)<300 and state.alternate_selected
                if passed: await send(msg)
            try:
                await self.app(original_scope,replay_receive,second_send)
            except Exception:
                if passed: raise
            if not passed:
                for event in deferred: await send(event)
        finally:
            captured.clear()
            CURRENT.reset(token)
