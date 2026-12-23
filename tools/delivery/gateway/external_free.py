"""Metadata-only discovery for optional, owner-bound independent free accounts."""
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
import os
import re
import stat
import kilo_anonymous as kilo
from urllib3.util import Retry
from urllib3.exceptions import InvalidHeader

BASES = {'xkiro': 'https://api.xkiro.com/v1/',
         'requesty': 'https://router.requesty.ai/v1/',
         'groq': 'https://api.groq.com/openai/v1/',
         'zai': 'https://api.z.ai/api/paas/v4/',
         'bazaarlink': 'https://api.bazaarlink.ai/v1/',
         'zro': 'https://zro.moonmath.ai/v1/',
         'septor': 'https://api.septorlabs.com/v1/',
         'gemini': 'https://generativelanguage.googleapis.com/v1beta/',
         'kilo': kilo.BASE}
# Public-only external accounts cannot serve an ordinary exchange until a
# trusted native owner classifies the entire outbound request. No caller
# flag or public repository name establishes that classification. The other
# names remain discovery-only until their exact adapters are qualified.
PUBLIC_EXCHANGE_ONLY = frozenset({'xkiro', 'requesty', 'bazaarlink',
                                  'gemini', 'zro', 'septor', 'kilo'})


def ordinary_scope_available(provider):
    # Current native model action only attests its initial prompt; it does
    # not prove full subsequent prompt/tool/history disclosure. Until that
    # trusted whole-exchange proof exists, these candidates remain dormant.
    return provider not in PUBLIC_EXCHANGE_ONLY


NATIVE_PREFIX = {'groq': 'groq/', 'zai': 'zai/', 'gemini': 'gemini/'}
# These are exact current official capability/price boundaries, not rankings.
# Groq's production table intersected with its Free Plan rate table:
# https://console.groq.com/docs/models and https://console.groq.com/docs/rate-limits
# Preview, enterprise-only and non-chat models are not BAU agent candidates.
# Z.ai official zero-price table and exact model context/capability pages:
# https://docs.z.ai/guides/overview/pricing
# https://docs.z.ai/guides/llm/glm-4.7
# https://docs.z.ai/guides/llm/glm-4.5
# https://docs.z.ai/guides/vlm/glm-4.6v
# Reconcile current vendor terms/owner no-spend account before binding.
DOCUMENTED = {
    'groq': {'openai/gpt-oss-20b': 131072, 'openai/gpt-oss-120b': 131072},
    'zai': {'glm-4.7-flash': 200000, 'glm-4.5-flash': 128000,
            'glm-4.6v-flash': 128000},
}
# Exact successful two-linked-tool identities, separately dormant until
# verified current Free account entitlement and trusted whole exchange.
# https://zro.moonmath.ai/pricing
# https://septorlabs.com/models/command-a-plus-free
# https://septorlabs.com/models/qwen3.8-omni-flash-free
# https://septorlabs.com/models/command-a-free
# https://aistudio.google.com/docs/models/gemini-3.5-flash-lite
# https://aistudio.google.com/docs/models/gemini-3.1-flash-lite
DORMANT_DOCUMENTED = {
    'zro': {'deepseek-v4.1-flash': 262144},
    'septor': {'command-a-plus-free': 128000,
               'qwen3.8-omni-flash-free': 1000000,
               'command-a-free': 256000},
    'gemini': {'gemini-3.5-flash-lite': 1048576,
               'gemini-3.1-flash-lite': 1048576},
}


def current_account_proof_available(provider):
    # A standard key catalogue or an earlier zero-cost inference receipt
    # cannot establish these providers' current no-payment entitlement.
    # No machine-readable proof of the owner account boundary yet exists.
    return provider not in DORMANT_DOCUMENTED and provider != 'kilo'


ROOT = Path('/home/user/.config/uif')
PREFIX = 'external:'
MODEL = re.compile(r'[\w.-]+/[\w.-]+(?::free)?', re.ASCII)


def load_key(provider, root=ROOT):
    """An explicit trusted daemon binding, never auto-enroll a file on disk."""
    # Anonymous Kilo cannot inherit any owner key, even if configured.
    if provider == 'kilo':
        return ''
    expected = root / f'{provider}-delivery'
    if provider not in BASES or os.getenv(f'UIF_{provider.upper()}_KEY_FILE') != str(expected):
        return ''
    try:
        info = root.lstat()
        if (root.resolve() != root or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
            return ''
        fd = os.open(expected, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as key:
            info = os.fstat(key.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o400 or info.st_nlink != 1
                    or not 16 <= info.st_size <= 4097):
                return ''
            value = key.read(4098).decode('utf8').removesuffix('\n')
            if 16 <= len(value) <= 4096 and not any(c.isspace() or ord(c)<32 for c in value):
                return value
    except (OSError, ValueError):
        pass
    return ''


def known_model(provider, name):
    if provider == 'kilo':
        return name in kilo.MODELS
    if provider in DOCUMENTED:
        return name in DOCUMENTED[provider]
    if provider in DORMANT_DOCUMENTED:
        return name in DORMANT_DOCUMENTED[provider]
    if provider == 'bazaarlink':
        return bool(MODEL.fullmatch(name) and name.endswith(':free')
                    and not name.startswith(('auto/', 'policy/')))
    return provider in BASES and bool(MODEL.fullmatch(name))


def native_model(provider, name):
    return NATIVE_PREFIX.get(provider, 'openai/') + name


def split(route):
    if isinstance(route, str) and route.startswith(PREFIX):
        provider, _, name = route[len(PREFIX):].partition('/')
        if known_model(provider, name):
            return provider, name
    return None


def identity(params):
    model = params.get('model', '')
    base = (params.get('api_base') or '').rstrip('/') + '/'
    for provider, url in BASES.items():
        prefix = NATIVE_PREFIX.get(provider, 'openai/')
        if base == url and model.startswith(prefix) and known_model(provider, model[len(prefix):]):
            return f'{PREFIX}{provider}/{model[len(prefix):]}'
    return None


def zero(value):
    # Provider price/usage fields are fixed point JSON numerics or strings.
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return False
    try:
        return Decimal(str(value)).is_zero()
    except (InvalidOperation, ValueError):
        return False


def xkiro_entitlement(data):
    # PAYG without a paid plan or spendable wallet. Existing owner account
    # approval establishes no payment/extra-wallet activation.
    if (data['object'] != 'usage' or data['plan'] is not None
            or data['subscription'] is not None or not isinstance(data['user'], dict)
            or data['windows'] != []):
        return False
    wallet = data['wallet']
    if wallet is not None and not all(zero(wallet[k]) for k in
            ('balance_usd', 'held_usd', 'available_usd', 'available_premium_usd')):
        return False
    free = data['free_tokens']
    cap, remaining = free['limit_per_day'], free['remaining']
    if type(cap) is not int or type(remaining) is not int or not 0 <= remaining <= cap or cap <= 0:
        return False
    return remaining > 0 if remaining else None


def bazaarlink_entitlement(key, credits):
    # Standard inference key only. Actual no-payment/no-BYOK, key-side
    # fallback OFF and owner scope are separately verified before binding.
    # Key info & credit balance are documented read-only current endpoints.
    k = key['data']
    if (k['usage_scope'] != 'key' or k['is_free_tier'] is not True
            or k['is_management_key'] is not False or k['is_provisioning_key'] is not False
            or k['limit'] is not None or not zero(k['limit_remaining'])
            or not zero(credits['data']['total_credits'])):
        return False
    expires = k['expires_at']
    if expires is not None:
        expiry = datetime.fromisoformat(expires)
        if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
            return False
    return True


def bazaarlink_receipt(model, response_id, receipt):
    # Exact vendor-issued response ID and billed usage readback, not a
    # stock model-cost estimate. :free can resolve to its same base model.
    data = receipt['data']
    return (data['id'] == response_id and
            data['model'] in (model, model.removesuffix(':free')) and
            type(data['status']) is int and data['status'] == 200 and
            isinstance(data['provider'], str) and bool(data['provider'])
            and data['provider'].lower() != 'bazaarlink'
            and zero(data['usage']['cost']))


def catalog_routes(provider, catalog):
    routes = {}
    if provider == 'kilo':
        return kilo.catalog_routes(catalog)
    if provider == 'gemini':
        # Native models.list catalogue, not an OpenAI alias; exactly
        # generateContent plus positive inputTokenLimit, no paid inference.
        for row in catalog['models']:
            raw = row.get('name')
            if not isinstance(raw, str) or not raw.startswith('models/'):
                continue
            name = raw.removeprefix('models/')
            if not known_model(provider, name) or 'generateContent' not in row.get('supportedGenerationMethods', []):
                continue
            window = row.get('inputTokenLimit')
            if type(window) is int and window > 0:
                routes[f'{PREFIX}{provider}/{name}'] = min(window, DORMANT_DOCUMENTED[provider][name])
        return routes
    for row in catalog['data']:
        name = row['id']
        if not known_model(provider, name) or name.startswith(('policy/', 'auto/')):
            continue
        if provider == 'xkiro':
            eligible = (row.get('modality') == 'chat' and row.get('access_tier') == 'free'
                        and row.get('capabilities', {}).get('tools') is True
                        and zero(row['pricing']['input']) and zero(row['pricing']['output']))
            window = row.get('context_length')
        elif provider == 'bazaarlink':
            # Live free variant and zero customer price; named exact model
            # tool support is established by the existing linked tool test.
            architecture = row['architecture']
            eligible = (architecture['output_modalities'] == ['text']
                        and isinstance(architecture['input_modalities'], list)
                        and 'text' in architecture['input_modalities']
                        and zero(row['pricing']['prompt'])
                        and zero(row['pricing']['completion']))
            window = row.get('context_length')
        elif provider in DOCUMENTED or provider in DORMANT_DOCUMENTED:
            # Authenticated current model catalogue is availability, not
            # proof of a Free account or absence of payment. The owner
            # installs the exact daemon binding only after that proof.
            # Groq documents active and context_window as optional model
            # metadata; Z.ai's listing may provide only exact IDs.
            eligible = row.get('active', True) is True
            window = (DOCUMENTED if provider in DOCUMENTED else DORMANT_DOCUMENTED)[provider][name]
            catalog_window = row.get('context_window')
            if catalog_window is not None:
                if type(catalog_window) is not int or catalog_window <= 0:
                    continue
                window = min(window, catalog_window)
        else:
            # Current owner-authorized public-source policy excludes training
            # models; explicit no-paid account/approved-models console proof
            # is required before the existing service binding is installed.
            eligible = (row.get('supports_tool_calling') is True
                        and row.get('data_used_for_training') is False
                        and zero(row.get('input_price')) and zero(row.get('output_price'))
                        and all(zero(tier.get('input_price')) and zero(tier.get('output_price'))
                                for tier in row.get('pricing', [])))
            window = row.get('context_window')
        if eligible and type(window) is int and window > 0:
            routes[f'{PREFIX}{provider}/{name}'] = window
    return routes


def cooldown_seconds(provider, error):
    """Account hold only for actual vendor 429; no custody/unsent assertion."""
    if getattr(error, 'status_code', None) != 429:
        return None
    body = getattr(error, 'body', None)
    detail = body.get('error', body) if isinstance(body, dict) else {}
    if provider == 'kilo':
        if not kilo.exhausted(error):
            return None
        headers = getattr(getattr(error, 'response', None), 'headers', {}) or {}
        try:
            return max(1, Retry().parse_retry_after(headers['retry-after']))
        except (KeyError, InvalidHeader, TypeError):
            return 60
    if provider == 'xkiro':
        if not isinstance(detail, dict) or detail.get('code') != 'free_token_quota_exceeded':
            return None
        now = datetime.now(timezone.utc)
        reset = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        return max(1, (reset-now).total_seconds())
    # Groq publishes per-model rate tables; Z.ai's 429 alone does not
    # establish a shared account hold. Keep the native deployment cooldown,
    # never exclude healthy sibling models on a message or guess.
    if provider == 'bazaarlink':
        # Documented user-wide rate headers + numeric limiter code; generic
        # 429 (including host_busy) does not prove shared account exhaustion.
        headers = getattr(getattr(error, 'response', None), 'headers', {}) or {}
        if not (isinstance(detail, dict) and type(detail.get('code')) is int
                and detail['code'] == 429 and headers.get('x-ratelimit-remaining') == '0'):
            return None
    elif provider != 'requesty':
        return None
    # Requesty's documented free RPM/RPD limit is shared across the account;
    # use server Retry-After or the incumbent conservative router interval.
    headers = getattr(getattr(error, 'response', None), 'headers', {})
    try:
        return max(1, Retry().parse_retry_after(headers['retry-after']))
    except (KeyError, InvalidHeader, TypeError):
        return 60


def exact_stream_attribution(chunks, name):
    # Generic OpenAI-compatible stock chunk.model is normalized to the
    # caller's request. Native provider_response_model preserves the actual
    # served model (also Gemini modelVersion). Never accept missing evidence.
    observed = {getattr(part, 'hidden_params', {}).get('provider_response_model')
                for part in chunks}
    observed.discard(None)
    return observed == {name}


def dormant_named_request(provider, kwargs):
    model = kwargs.get('model', '')
    prefix = NATIVE_PREFIX.get(provider, 'openai/')
    name = model.removeprefix(prefix) if isinstance(model, str) else ''
    if provider not in DORMANT_DOCUMENTED or not known_model(provider, name):
        return False
    # No vendor-hosted tools, alternate model/provider, cached-content or
    # billable routing features. This is qualification of local tools only.
    if not local_function_request(kwargs):
        return False
    prohibited = {'models', 'provider', 'plugins', 'route', 'preset', 'transforms',
                  'byok', 'cached_content', 'cache_control', 'google_search',
                  'google_search_retrieval', 'code_execution', 'file_search',
                  'url_context', 'computer_use', 'mcp'}
    if any(kwargs.get(key) is not None for key in prohibited):
        return False
    extra = kwargs.get('extra_body') or {}
    return isinstance(extra, dict) and not any(k in extra for k in prohibited | {'model'})


def bazaarlink_request(kwargs):
    if not local_function_request(kwargs):
        return False
    # Forbid provider routing chains, alternative model arrays, online/web
    # plugins and BYOK overrides; exact :free model plus header is the scope.
    prohibited = {'models', 'provider', 'plugins', 'route', 'preset', 'transforms',
                  'byok', 'web_search', 'web_search_options', 'mcp'}
    if any(kwargs.get(key) is not None for key in prohibited):
        return False
    extra = kwargs.get('extra_body') or {}
    return isinstance(extra, dict) and not any(k in extra for k in prohibited | {'model'})


def bazaarlink_headers(headers):
    # Case-insensitive replacement prevents a caller-supplied true variant.
    return {**{k: v for k,v in (headers or {}).items() if k.lower() != 'x-free-fallback'},
            'X-Free-Fallback': 'false'}


def local_function_request(kwargs):
    """New direct free candidates do not authorize paid/hosted tool calls."""
    tools = kwargs.get('tools', [])
    if tools is None:
        tools = []
    if not isinstance(tools, list) or any(not isinstance(t, dict) or
            t.get('type') != 'function' for t in tools):
        return False
    if kwargs.get('web_search_options') is not None or kwargs.get('compound_custom') is not None:
        return False
    if kwargs.get('service_tier') not in (None, 'default', 'auto', 'on_demand'):
        return False
    # No provider-specific request override may enable a paid hosted tool.
    extra = kwargs.get('extra_body')
    if extra is not None:
        if not isinstance(extra, dict):
            return False
        if any(key in extra for key in ('tools', 'web_search_options', 'compound_custom',
                                        'service_tier', 'mcp', 'web_search')):
            return False
    return True
