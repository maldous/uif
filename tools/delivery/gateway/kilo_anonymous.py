"""Dormant anonymous Free Kilo stock transport. No account or key binding.

Official boundary: https://kilo.ai/docs/gateway/authentication and
https://kilo.ai/docs/gateway/usage-and-billing. This module is not a routing
or disclosure grant; only the existing trusted whole-exchange proof can
eventually make a qualified retaining provider eligible.
"""
import json
from decimal import Decimal, InvalidOperation
import httpx
from openai import AsyncOpenAI

BASE = 'https://ai-gateway.kilo.ai/api/v1/'
MODELS = {
    'prime-intellect/intellect-4:free': ('primeintellect', 1048576),
    'recursive/flint-v1.1:free': ('recursive', 262144),
    'scaledown/toolcall:free': ('scaledown', 1000000),
    'liquid/lfm-3-1.7b:free': ('liquid', 262144),
    'particle-ai/particle-1:free': ('particle-ai', 1048576),
}
# OpenAI SDK requires a nonempty api_key at construction. It is not an
# actual secret, never transmitted, and cannot be replaced by owner keys.
_INTERNAL = 'uif-anonymous-sdk-placeholder'
_FIELDS = {'model','messages','stream','stream_options','max_tokens',
           'max_completion_tokens','temperature','top_p','stop',
           'frequency_penalty','presence_penalty','tools','tool_choice',
           'response_format','seed','parallel_tool_calls','reasoning',
           'reasoning_effort','include_reasoning','logprobs','top_logprobs'}
_HEADERS = {'host','accept','accept-encoding','content-type','content-length',
            'connection','user-agent'}
def _zero(value):
    if isinstance(value, bool) or not isinstance(value,(str,int,float)):
        return False
    try:
        return Decimal(str(value)).is_zero()
    except (InvalidOperation,ValueError):
        return False

def catalog_routes(catalog):
    result = {}
    seen = set()
    duplicates = set()
    for row in catalog['data']:
        model = row.get('id')
        if model not in MODELS:
            continue
        if model in seen:
            duplicates.add(model)
        seen.add(model)
        origin, cap = MODELS[model]
        prices = row.get('pricing')
        window = row.get('context_length')
        if (row.get('isFree') is True and row.get('autoRouting') is None
                and row.get('inference_provider_ids') == [origin]
                and isinstance(row.get('supported_parameters'),list)
                and 'tools' in row['supported_parameters']
                and isinstance(prices,dict) and {'prompt','completion'} <= prices.keys()
                and all(_zero(x) for x in prices.values())
                and type(window) is int and window > 0):
            result[model] = min(cap,window)
    return {'external:kilo/'+model:window for model,window in result.items()
            if model not in duplicates}

def exhausted(error):
    body = getattr(error,'body',None)
    # Stock OpenAI SDK may expose the nested error alone. Accept only the
    # exact anonymous promotion code plus vendor no-retry header.
    detail = body.get('error',body) if isinstance(body,dict) else {}
    headers = getattr(getattr(error,'response',None),'headers',{}) or {}
    return (getattr(error,'status_code',None) == 429
            and isinstance(detail,dict)
            and detail.get('code') == 'PROMOTION_MODEL_LIMIT_REACHED'
            and headers.get('x-should-retry') == 'false')

def _unique_object(pairs):
    out = {}
    for key,value in pairs:
        if key in out:
            raise ValueError('duplicate request field')
        out[key] = value
    return out

async def anonymous_wire(request):
    """Final SDK wire hook; must be composed with existing owner proof hook.

    Never send auth, BYOK, org context, cookies or alternate-provider fields.
    Only an exact normal local-tool request on the official HTTPS URL.
    """
    if request.method != 'POST' or str(request.url) != BASE+'chat/completions':
        raise ValueError('Kilo anonymous endpoint mismatch')
    body = json.loads(request.content,object_pairs_hook=_unique_object)
    if (not isinstance(body,dict) or body.get('model') not in MODELS
            or set(body)-_FIELDS or not isinstance(body.get('messages'),list)
            or any(not isinstance(t,dict) or t.get('type')!='function'
                   for t in body.get('tools',[]))):
        raise ValueError('Kilo anonymous exact named local-tool request required')
    if request.headers.get('authorization') != 'Bearer '+_INTERNAL:
        raise ValueError('Kilo anonymous authentication mismatch')
    # Strip SDK placeholder and reject unrecognized caller/vendor headers
    # instead of accepting organization/BYOK/forwarded identity overrides.
    for name in list(request.headers):
        if name in _HEADERS or name.startswith('x-stainless-'):
            continue
        if name == 'authorization':
            del request.headers[name]
            continue
        raise ValueError('Kilo anonymous unexpected request header')

def stock_client(*, transport=None):
    """Construct only for a separately trusted owner-approved exchange.

    This dormant SDK factory is intentionally not registered with the live
    router; current real linked tool quality and whole-exchange proof are
    not yet qualified. No environment credentials or proxy are inherited.
    """
    http = httpx.AsyncClient(transport=transport,trust_env=False,
               follow_redirects=False,event_hooks={'request':[anonymous_wire]})
    return AsyncOpenAI(api_key=_INTERNAL,base_url=BASE,http_client=http,max_retries=0)
