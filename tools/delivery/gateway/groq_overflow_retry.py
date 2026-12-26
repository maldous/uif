"""Single approved request-local Groq Free oversize fallback.

No independent router, provider credentials, body logs, persistence or
ordinary retry-policy change. The existing stock ASGI proxy handles both
attempts, authentication, access, health and deployment selection.
"""
from contextvars import ContextVar
from dataclasses import dataclass, field
import re
import json
import logging
from datetime import datetime, timezone
from owner_quota_receipt import binding

CURRENT = ContextVar("uif_groq_overflow_request", default=None)
# An oversized or non-JSON request still follows normal gateway behavior;
# it simply cannot be replayed by this bounded in-memory proof.
MAX_CAPTURE = 2 * 1024 * 1024
MAX_ERROR = 65536
MODELS = {"external:groq/openai/gpt-oss-20b", "external:groq/openai/gpt-oss-120b"}
DECISIONS = frozenset({"prior_exact_retry", "ambiguous_binding", "no_distinct_free_route",
                       "stock_fit_rejected", "disconnect", "incomplete_or_output", "unknown"})
OVERFLOW = re.compile(
    r'''^Request too large for model [`'"](?P<model>openai/gpt-oss-(?:20|120)b)[`'"]'''
    r"[^\r\n]*?on tokens per minute \(TPM\): Limit (?P<limit>[0-9]+), Requested (?P<requested>[0-9]+)(?:[., ]|$)"
)

def original_http_error(error):
    # Stock sanitizes the mapped exception URL to api.openai.com/v1.
    # Use only the exact original httpx HTTPStatusError retained in its
    # bounded exception chain, never a synthesized or redacted wrapper.
    import httpx
    pending = [error]
    seen = set()
    originals = []
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        if len(seen) >= 8:
            return None
        seen.add(id(item))
        if type(item) is httpx.HTTPStatusError:
            originals.append(item)
        pending.extend(x for x in (item.__cause__,item.__context__) if x is not None)
    if len(originals) != 1:
        return None
    return originals[0]

def exact_overflow(error, deployment):
    """Authenticated original Groq wire refusal, never a caller error string."""
    if deployment not in MODELS:
        return False
    from litellm import RateLimitError
    from litellm.litellm_core_utils.exception_mapping_utils import provider_origin_status
    if not (isinstance(error, RateLimitError) and error.status_code == 429
            and error.llm_provider == "groq" and error.category == "vendor_rate_limit"
            and provider_origin_status(error) == 429):
        return False
    original = original_http_error(error)
    if original is None:
        return False
    response = original.response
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
    ambiguous: bool = False
    free_proofs: dict = field(default_factory=dict)
    prior_retry: bool = False
    disconnect_observer: object = None
    alternate_route: object = None
    alternate_account: str | None = None
    alternate_deployment: str | None = None
    alternate_outcome: str = "unknown"
    alternate_vendor_status: int | None = None
    client_status: int | None = None
    client_complete: bool = False
    decision: str = "unknown"
    exact_first_refusal: bool = False

def set_decision(state, value):
    """Keep only an allowlisted reason. It never changes transport flow."""
    if value in DECISIONS:
        state.decision = value

def exact_binding(original, data):
    return original is not None and binding(data) == (original.call_id, original.run_id,
        original.native_session_id, original.issue_id)

def pre(original, data, previous=None):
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
    if s.original is not None:
        s.ambiguous = True
    s.original = original
    if previous is not None and original is not None and previous.original.call_id != original.call_id:
        s.prior_retry = True
    return None

def verified_free(routes, expires):
    """Private evidence derived solely from an existing authenticated read."""
    s = CURRENT.get()
    if s is not None and not s.second and routes:
        for route in routes:
            s.free_proofs[route] = expires

def currently_free(s, route):
    if route not in s.free_proofs:
        return False
    expiry = s.free_proofs[route]
    return expiry is None or (isinstance(expiry, datetime) and
                              expiry > datetime.now(timezone.utc))

def reserve_invocation(route, account=None):
    s = CURRENT.get()
    if s is None or not s.second:
        return True
    if (not s.retry_bound or not s.alternate_selected or s.second_provider_started
            or route not in s.selected_routes or not currently_free(s,route)
            or (s.disconnect_observer is not None and s.disconnect_observer.done())):
        return False
    # Reserve before the first possible physical provider call. A stock hook
    # re-entry, including a bridge, must not authorize a second invocation.
    s.second_provider_started = True
    s.alternate_route = route
    s.alternate_account = account
    return True

def available(eligible,account_for):
    s = CURRENT.get()
    if s is not None and not s.second:
        s.eligible = frozenset(eligible)
        s.eligible_accounts = frozenset(account for route in eligible if currently_free(s,route) and (account:=account_for(route)) not in (None,"groq","direct-openai","subscription"))

def observe_alternate(original,data,account,deployment,route,*,error=None):
    s = CURRENT.get()
    if (s is None or not s.second or not s.second_provider_started
            or s.original != original or not exact_binding(original,data)
            or account != s.alternate_account or route != s.alternate_route
            or not isinstance(deployment,str)
            or not re.fullmatch(r"[A-Za-z0-9_.:/@-]{1,256}",deployment)):
        return
    outcome = "stock_deployment_success" if error is None else "stock_deployment_failure"
    status = None
    if error is not None:
        from litellm.litellm_core_utils.exception_mapping_utils import provider_origin_status
        origin = provider_origin_status(error)
        if type(origin) is int and 400 <= origin < 600 and getattr(getattr(error,"response",None),"status_code",None)==origin:
            status = origin
    if (s.alternate_outcome not in ("unknown",outcome) or
            (s.alternate_deployment is not None and (s.alternate_deployment != deployment or
             s.alternate_vendor_status != status))):
        s.alternate_outcome = "ambiguous"
        s.alternate_vendor_status = None
        return
    s.alternate_deployment = deployment
    s.alternate_outcome = outcome
    s.alternate_vendor_status = status

def audit_receipt(s):
    if (not s.second_provider_started or not s.armed or s.original is None
            or not s.last or s.last[1] not in MODELS
            or s.alternate_account not in ("openrouter","workers")):
        return None
    # No caller strings beyond existing canonical native/call identity and
    # the exact original transport digest. No prompt, output, key, error body.
    return {"event":"uif_groq_overflow_alternate","version":1,
            "call_id":s.original.call_id,"run_id":s.original.run_id,
            "session_id":s.original.native_session_id,"issue_id":s.original.issue_id,
            "request_sha256":s.original.request_sha256,
            "first_account":"groq","first_deployment":s.last[1],"first_vendor_status":429,
            "alternate_account":s.alternate_account,"alternate_deployment":s.alternate_deployment,
            "alternate_invocation_reserved":True,"alternate_outcome":s.alternate_outcome,
            "alternate_vendor_status":s.alternate_vendor_status,
            "client_status":s.client_status,"client_complete":s.client_complete}

def decision_receipt(s):
    """Bounded evidence for an exact authenticated Groq refusal only."""
    if (s.original is None or not s.exact_first_refusal or s.second_provider_started
            or not s.last or s.last[1] not in MODELS
            or not exact_overflow(s.last[0], s.last[1])):
        return None
    return {"event":"uif_groq_overflow_decision","version":1,
            "call_id":s.original.call_id,"run_id":s.original.run_id,
            "session_id":s.original.native_session_id,
            "reason":s.decision if s.decision in DECISIONS else "unknown"}

def failure(original,data,error,account,deployment,route=None):
    s = CURRENT.get()
    if s is None:
        return
    if account:
        s.attempted.add(account)
    if s.second:
        observe_alternate(original,data,account,deployment,route,error=error)
        return
    exact = (exact_binding(original,data) and s.original == original
             and account == "groq" and exact_overflow(error,deployment))
    if not exact or (s.last is not None and s.last != (error,deployment)):
        s.ambiguous = True
    s.last = (error,deployment) if exact else None
    s.exact_first_refusal = exact

def finish(original,data,error):
    s = CURRENT.get()
    if s is None or s.second:
        return
    s.armed = bool(not s.ambiguous and not s.prior_retry and s.last and s.original == original and exact_binding(original,data)
        and original_http_error(s.last[0]) is original_http_error(error)
        and exact_overflow(error,s.last[1]))
    if not s.armed:
        set_decision(s, "prior_exact_retry" if s.prior_retry else
                     "ambiguous_binding" if s.ambiguous or s.last is not None else "unknown")

def select_alternative(rows, account_for, route_for, stock_fit):
    """Only the same stock current healthy+eligible fit set can qualify."""
    s = CURRENT.get()
    if s is None or not s.second:
        return None
    if not s.retry_bound or s.alternate_selected or s.second_provider_started:
        return []
    free = [r for r in rows if (account := account_for(r)) not in
            (None,"groq","direct-openai","subscription") and account not in s.attempted and currently_free(s,route_for(r))]
    if not free:
        set_decision(s, "no_distinct_free_route")
        return []
    try:
        fit = list(stock_fit(free))
    except Exception:
        set_decision(s, "stock_fit_rejected")
        return []
    if not fit or any(row not in free for row in fit):
        set_decision(s, "stock_fit_rejected")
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
                set_decision(state, "disconnect")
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
                if state.armed and state.decision == "unknown":
                    if (not holding or output_committed or not capture_ok or not complete
                            or not deferred or deferred[-1].get("type") != "http.response.body"
                            or deferred[-1].get("more_body", False)):
                        set_decision(state, "incomplete_or_output")
                    elif not (state.eligible_accounts - state.attempted):
                        set_decision(state, "no_distinct_free_route")
                if deferred:
                    for event in deferred: await send(event)
                return
            # The first stock call fully completed its verified HTTP429, no
            # downstream output. Second pass reauthenticates the same exact
            # request through stock app; no alternative is called until
            # stock filter proves a distinct currently eligible Free route.
            # Check for an already available disconnect without waiting for
            # future client data. A cancellation/exception never starts retry.
            import asyncio
            next_event = asyncio.create_task(receive())
            state.disconnect_observer = next_event
            await asyncio.sleep(0)
            if next_event.done():
                try:
                    event = next_event.result()
                except Exception:
                    event = {"type":"http.disconnect"}
                if event.get("type") == "http.disconnect":
                    set_decision(state, "disconnect")
                    return
                # Unexpected additional ingress means exact replay isn't proven.
                for msg in deferred: await send(msg)
                return
            state.second=True
            sent_body=False
            passed=False
            async def replay_receive():
                nonlocal sent_body
                if not sent_body:
                    sent_body=True
                    return {"type":"http.request","body":bytes(captured),"more_body":False}
                return await next_event
            async def second_send(msg):
                nonlocal passed
                if msg["type"]=="http.response.start":
                    passed=200<=msg.get("status",0)<300 and state.alternate_selected and state.second_provider_started
                if passed:
                    await send(msg)
                    if msg["type"]=="http.response.start":
                        state.client_status=msg.get("status")
                    elif msg["type"]=="http.response.body" and not msg.get("more_body",False):
                        state.client_complete=True
            try:
                await self.app(original_scope,replay_receive,second_send)
            except Exception:
                if passed: raise
            finally:
                if not next_event.done():
                    next_event.cancel()
                try:
                    await next_event
                except (asyncio.CancelledError,Exception):
                    pass
            if not passed:
                for event in deferred:
                    await send(event)
                    if event["type"]=="http.response.start":
                        state.client_status=event.get("status")
                    elif event["type"]=="http.response.body" and not event.get("more_body",False):
                        state.client_complete=True
        finally:
            if state.disconnect_observer is not None and not state.disconnect_observer.done():
                state.disconnect_observer.cancel()
            captured.clear()
            try:
                record=audit_receipt(state) or decision_receipt(state)
                if record is not None:
                    logging.getLogger("uvicorn.error").info("%s",json.dumps(record,sort_keys=True,separators=(",",":")))
            except Exception:
                pass  # Observation must never change stock transport semantics.
            finally:
                CURRENT.reset(token)
