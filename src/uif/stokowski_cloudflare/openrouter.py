"""Seal the first leg of the fixed OpenRouter route in the native client."""

from ..effect_authority import Operation
from ..handoff_store import digest, require, wire


def prepare_openrouter_call(claim, *, route, original_id, deadline, max_output_tokens, messages, tools):
    """Produce the exact wire envelope the Worker independently prepares and validates."""
    require(type(route) is dict and set(route) == {
        'provider', 'model', 'upstream', 'account', 'credentialEpoch',
    } and route['provider'] == 'openrouter'
        and route['model'] == 'baidu/ernie-5.5-flash-preview:free'
        and route['upstream'] == 'baidu', 'authority_openrouter_route')
    require(type(messages) is list and type(tools) is list and len(tools) <= 8
            and all(type(tool) is dict and set(tool) == {'name', 'description'} for tool in tools)
            and type(deadline) is int and 0 < deadline <= claim.lease.expires_at
            and type(max_output_tokens) is int and 0 < max_output_tokens <= 4096,
            'authority_openrouter_call_shape')
    catalog = [{
        'type': 'function', 'function': {**tool, 'parameters': {
            'type': 'object', 'properties': {'input': {'type': 'string'}},
            'required': ['input'], 'additionalProperties': False,
        }},
    } for tool in tools]
    payload = wire({
        'model': route['model'], 'messages': messages, 'stream': False, 'max_tokens': max_output_tokens,
        'provider': {'only': [route['upstream']], 'allow_fallbacks': False, 'require_parameters': True,
                     'max_price': {'prompt': 0, 'completion': 0, 'request': 0}},
        **({'tools': catalog} if catalog else {}),
    })
    require(len(payload) <= 32768, 'authority_openrouter_payload_size')
    envelope = {'route': route, 'attempt': claim.attempt_id, 'originalId': original_id,
                'deadline': deadline, 'maxOutputTokens': max_output_tokens,
                'messages': messages, 'tools': tools}
    binding = {'schema': 'uif.prepared-chat-tool-exchange/1', 'leg': 'call', 'originalId': original_id,
               'route': route, 'attempt': claim.attempt_id, 'deadline': deadline,
               'url': 'https://openrouter.ai/api/v1/chat/completions', 'method': 'POST',
               'payload': payload.decode('ascii'), 'preceding': None}
    return Operation(claim.lease.fence, original_id, digest(binding)), envelope
