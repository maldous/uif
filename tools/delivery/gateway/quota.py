"""Narrow the stock router's healthy set using current account metadata."""
from fastapi import HTTPException
from litellm import RateLimitError
import asyncio
from contextvars import ContextVar
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
import sys
import time
import re
import json
import hashlib
from pathlib import Path
from urllib3.util import Retry
from urllib3.exceptions import InvalidHeader
import httpx
from litellm.integrations.custom_logger import CustomLogger
from owner_quota_receipt import OwnerQuotaReceipt, RetryAccountDiversity, CAP
import groq_overflow_retry as overflow
try:
    import external_free as external
except ModuleNotFoundError as error:
    if error.name != 'external_free':
        raise

    class UnavailableExternalRegistry:
        BASES = {}
        DOCUMENTED = {}
        NATIVE_PREFIX = {}
        PREFIX = 'external:'

        @staticmethod
        def split(route):
            return None

        @staticmethod
        def identity(params):
            return None

    external = UnavailableExternalRegistry()


DAILY = "Rate limit exceeded: free-models-per-day-high-balance."
PROBE_TIMEOUT_SECONDS = 10


async def read(client, path):
    response = await client.get(path)
    response.raise_for_status()
    return response.json()


async def endpoints(client, model):
    try:
        data = (await read(client, f'models/{model}/endpoints'))['data']
        if data['id'] != model:
            return set()
        routes = set()
        for row in data['endpoints']:
            try:
                parameters = row['supported_parameters']
                if (isinstance(row['tag'], str) and row['tag'].strip()
                        and type(row['status']) is int and row['status'] == 0
                        and isinstance(parameters, list) and all(isinstance(item, str) for item in parameters)
                        and {'tools', 'max_tokens'} <= set(parameters)
                        and row['pricing']['prompt'] == row['pricing']['completion'] == '0'):
                    routes.add((f'openrouter/{model}', row['tag']))
            except (KeyError, TypeError, ValueError):
                continue
        return routes
    except (httpx.HTTPError, LookupError, ValueError, TypeError, AttributeError):
        return set()


DIRECT_URL = 'https://api.openai.com/v1/'
DIRECT = 'direct:openai/responses/'


def identity(params):
    model = params['model']
    external_route = external.identity(params)
    if external_route is not None:
        return external_route
    if model.startswith('openrouter/'):
        tag, = params['extra_body']['provider']['only']
        return model, tag
    if model.startswith('openai/responses/'):
        base = (params.get('api_base') or '').rstrip('/') + '/'
        if base == DIRECT_URL:
            return 'direct:' + model
        if base != os.getenv('UIF_PLAN_URL'):
            return None
    return model


class VerifiedFreeSet(set):
    def __init__(self, routes, expires):
        super().__init__(routes)
        self.expires = expires

class VerifiedFreeDict(dict):
    def __init__(self, routes, expires):
        super().__init__(routes)
        self.expires = expires

async def openrouter(client):
    account, catalog = await asyncio.gather(read(client, 'key'), read(client, 'models/user'))
    key = account['data']
    expiry = key['expires_at']
    if expiry is not None and datetime.fromisoformat(expiry) <= datetime.now(timezone.utc):
        return set()
    if key['limit'] != 0 or key['include_byok_in_limit'] is not True:
        return set()
    remaining = key['free_model_daily_requests']['remaining']
    if type(remaining) is not int or remaining < 0:
        return set()
    if remaining == 0:
        return None  # Verified account exhaustion, distinct from a failed lookup.
    deferred = set(os.environ['UIF_OPENROUTER_DEFERRED'].split())
    models = set()
    for row in catalog['data']:
        try:
            name = row['id']
            parameters = row.get('supported_parameters')
            if (isinstance(parameters, list) and all(isinstance(item, str) for item in parameters)
                    and re.fullmatch(r'[\w.-]+/[\w.-]+:free', name)
                    and name.removesuffix(':free') not in deferred
                    and row.get('canonical_slug') not in deferred
                    and {'tools', 'max_tokens'} <= set(parameters)
                    and row['pricing']['prompt'] == row['pricing']['completion'] == '0'):
                models.add(name)
        except (KeyError, TypeError, ValueError):
            continue
    available = set().union(*await asyncio.gather(*(endpoints(client, m) for m in models)))
    return VerifiedFreeSet(available, datetime.fromisoformat(expiry) if expiry is not None else None)


def is_cloudflare(route):
    return isinstance(route, str) and route.startswith("cloudflare/@cf/")


async def direct_cooling():
    from litellm.proxy.proxy_server import llm_router
    if llm_router is None:
        return False
    return bool(await llm_router.health().cooldowns.async_get_active_cooldowns([DIRECT], None))


async def subscription(client):
    return await responses(client, False)


async def direct(client):
    return await responses(client, True)


async def responses(client, api):
    from litellm import get_model_info
    routes = {}
    for row in (await read(client, 'models'))['data']:
        if not isinstance(row, dict) or not isinstance((name := row.get('id')), str):
            continue
        if not re.fullmatch(r'[a-zA-Z0-9._-]+', name):
            continue
        # Subscription credits cover ordinary Responses, not Codex API traffic.
        if api and 'codex' in name.lower():
            continue
        try:
            info = get_model_info('openai/' + name)
        except Exception:
            continue
        if not isinstance(info, dict):
            continue
        window = info.get('max_input_tokens')
        if info.get('supports_function_calling') is True and type(window) is int and window > 0:
            if api:
                # GPT Audio requires audio input or output even on Chat Completions.
                if name.startswith('gpt-audio') and info.get('supports_audio_output'):
                    continue
                endpoints = info.get('supported_endpoints')
                if endpoints is not None and (not isinstance(endpoints, list)
                                              or not all(isinstance(value, str) for value in endpoints)):
                    continue
                # Some tool-capable text models have no endpoint metadata.
                # Require the actual Responses tool exchange, avoiding hosted search.
                if endpoints and '/v1/responses' not in endpoints:
                    continue
                if not endpoints and (info.get('mode') != 'chat' or info.get('supports_web_search')):
                    continue
            routes[(DIRECT if api else 'openai/responses/') + name] = window
    return routes


def workers_exhausted():
    # This gateway serves one Workers Free account. Its allowance resets at 00:00 UTC.
    return Path(__file__).with_name('.workers-free-exhausted')


def daily_limit(error):
    text = str(error)
    return (re.search(r'"code"\s*:\s*3036\b', text) or
            (re.search(r'"code"\s*:\s*4006\b', text) and 'daily free allocation' in text.lower()))


def workers_held():
    try:
        observed = workers_exhausted().stat().st_mtime
        return datetime.fromtimestamp(observed, timezone.utc).date() == datetime.now(timezone.utc).date()
    except FileNotFoundError:
        return False


async def cloudflare(client):
    if workers_held():
        return None
    try:
        token = await read(client, 'tokens/verify')
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 401:
            return set()
        raise
    grant = token['result']
    if not (token['success'] and grant['status'] == 'active'
            and datetime.fromisoformat(grant['expires_on']) > datetime.now(timezone.utc)):
        return set()
    catalog = await read(client, 'ai/models/search?per_page=100&task=Text%20Generation')
    if not catalog['success']:
        raise ValueError('Workers AI catalog unavailable')
    routes = {}
    for row in catalog['result']:
        props = {p['property_id']: p['value'] for p in row.get('properties') or []}
        if (props.get('function_calling') == 'true'
                and props.get('require_workers_paid') in (None, 'false')
                and re.fullmatch(r'@cf/[\w.-]+/[\w.-]+', row['name'])
                and str(props.get('context_window', '')).isdigit()):
            routes['cloudflare/' + row['name']] = int(props['context_window'])
    return VerifiedFreeDict(routes, datetime.fromisoformat(grant['expires_on']))


def registered_routes(*, require_window=False):
    from litellm.proxy.proxy_server import llm_router
    if llm_router is None:
        return set()
    registry = llm_router.registry()
    routes = set()
    for row in registry.deployments('uif-tools', source='named') or ():
        if require_window:
            # A best-effort refresh may leave a qualified deployment without a limit.
            # Let the native refresh recover it without repeating the tool call.
            try:
                limit = registry.router_model_info(row, 'uif-tools').get('max_input_tokens')
            except Exception:
                continue
            if type(limit) is not int or limit <= 0:
                continue
        routes.add(identity(row['litellm_params']))
    return routes


class XKiroQualificationPacer:
    """Only synthetic qualification; ordinary model dispatch stays native.

    The official Free/no-plan group limits are GLM=1 and Qwen:free=2;
    account RPM is not a published number. Stagger synthetic starts to
    avoid a cold catalogue burst; do not pace or restrict ordinary requests.
    https://docs.xkiro.com/api/concurrency-limits/
    https://docs.xkiro.com/api/rate-limits/
    """
    def __init__(self, spacing=10):
        self.spacing = spacing
        self.lock = asyncio.Lock()
        self.groups = {'glm': asyncio.Semaphore(1), 'qwen': asyncio.Semaphore(2)}
        self.next_start = 0.0
        self.retry_until = 0.0

    def refused(self, error):
        if getattr(error, 'status_code', None) not in (401, 402, 403, 429):
            return
        headers = getattr(getattr(error, 'response', None), 'headers', {}) or {}
        try:
            delay = max(1, Retry().parse_retry_after(headers['retry-after']))
        except (KeyError, InvalidHeader, TypeError):
            delay = 60
        # Pause only optional synthetic qualification. The existing native
        # error classifier decides whether the actual account is exhausted.
        self.retry_until = max(self.retry_until, time.monotonic() + delay)

    @asynccontextmanager
    async def slot(self, model):
        group = ('glm' if model.startswith('z-ai/') else
                 'qwen' if model.startswith('qwen/') and model.endswith(':free') else None)
        sem = self.groups.get(group)
        if sem is not None:
            await sem.acquire()
        try:
            async with self.lock:
                if self.retry_until > time.monotonic():
                    allowed = False
                else:
                    await asyncio.sleep(max(0, self.next_start-time.monotonic()))
                    allowed = self.retry_until <= time.monotonic()
                    if allowed:
                        self.next_start = time.monotonic() + self.spacing
            try:
                yield allowed
            except Exception as error:
                self.refused(error)
                raise
        finally:
            if sem is not None:
                sem.release()


class SharedAllowance(CustomLogger):
    def __init__(self):
        super().__init__()
        # A missing local binding disables just this account.
        self.plan_key = ''
        if os.getenv('UIF_PLAN_LOCAL_KEY_FILE'):
            try:
                self.plan_key = Path(os.environ['UIF_PLAN_LOCAL_KEY_FILE']).read_text().strip()
            except OSError:
                pass
        self.api_key = ''
        if os.getenv('UIF_RESPONSES_KEY_FILE'):
            try:
                self.api_key = Path(os.environ['UIF_RESPONSES_KEY_FILE']).read_text().strip()
            except OSError:
                pass
        self.pending = {}
        self.external_keys = {}
        self.external_binding_epochs = {}
        self.external_qualified = {}
        self.refresh_external_keys()
        self.external_holds = {}
        self.xkiro_qualification = XKiroQualificationPacer()
        self.windows = {}
        self.selection = ContextVar('uif_selection', default=None)
        self.checking = {}
        self.retry = {}
        self.backoff = {}
        self.owner_quota_receipt = OwnerQuotaReceipt(Path(__file__).resolve().parent)
        self.retry_diversity = RetryAccountDiversity(Path(__file__).resolve().parent)

    def refresh_external_keys(self):
        """Read the bounded owner-bound free bindings for this selection only.

        A daemon can lose or gain a separately owned free-account binding without
        restarting the shared router.  Do not let a stale startup snapshot make a
        paid subscription look like a prerequisite, and never reuse an
        in-flight lookup for a removed or replaced binding.
        """
        previous = self.external_keys
        keys = {provider: key for provider in external.BASES
                if (key := external.load_key(provider))}
        changed = {provider for provider in set(previous) | set(keys)
                   if previous.get(provider) != keys.get(provider)}
        invalidated = {provider for provider in previous
                       if previous.get(provider) != keys.get(provider)}
        for provider in changed:
            self.external_binding_epochs[provider] = self.external_binding_epochs.get(provider, 0) + 1
        for route in tuple(self.external_qualified):
            # A removed module may no longer be recognized by split().
            if any(route.startswith(external.PREFIX + provider + '/') for provider in invalidated):
                self.external_qualified.pop(route, None)
        current = {(provider, self.external_key_id(key)) for provider, key in keys.items()}
        for task_key in tuple(self.pending):
            if (isinstance(task_key, tuple) and len(task_key) == 2
                    and task_key[0] in invalidated and task_key not in current):
                self.pending.pop(task_key, None)
        self.external_keys = keys
        return keys

    def external_binding_current(self, provider, key, epoch):
        return (self.external_keys.get(provider) == key
                and self.external_binding_epochs.get(provider, 0) == epoch)

    @staticmethod
    def external_key_id(key):
        """Scope task state without retaining raw credential bytes as a key."""
        return hashlib.sha256(key.encode('utf-8')).digest()

    def external_binding_ready(self, route):
        ext = external.split(route)
        if not ext:
            return not (isinstance(route, str) and route.startswith(external.PREFIX))
        provider, _ = ext
        key = self.external_keys.get(provider)
        return bool(key and self.external_qualified.get(route) == self.external_key_id(key))

    async def qualify(self, router, route):
        """Only a public tool example goes to a previously unseen free endpoint."""
        from litellm.router_api import ChangeSet
        from litellm.types.router import Deployment, LiteLLM_Params
        workers = is_cloudflare(route)
        plan = isinstance(route, str) and route.startswith('openai/responses/')
        api = isinstance(route, str) and route.startswith(DIRECT)
        ext = external.split(route)
        external_key_id = None
        binding_epoch = None
        if ext:
            tag, name = ext
            model = external.native_model(tag, name)
        elif api:
            model, tag = route.removeprefix('direct:'), 'direct-api'
        elif workers or plan:
            model, tag = route, 'workers-ai' if workers else 'subscription'
        else:
            model, tag = route
        name = model.removeprefix('openrouter/') if not ext else ext[1]
        provider = dict(only=[tag], allow_fallbacks=False, require_parameters=True,
                        max_price=dict(prompt=0, completion=0, request=0, image=0))
        headers = {}
        admitted = False
        status = None
        try:
            if workers or plan or api or ext:
                # Use the same stock client and actual streamed tool continuation as the worker.
                from litellm import acompletion, stream_chunk_builder
                test = json.loads(Path(__file__).with_name('tool.json').read_text())
                if ext:
                    if not self.external_keys.get(tag) or self.external_held(route):
                        return
                    key = self.external_keys[tag]
                    external_key_id = self.external_key_id(key)
                    binding_epoch = self.external_binding_epochs.get(tag, 0)
                    binding = dict(api_base=external.BASES[tag], api_key=key)
                    if tag == 'bazaarlink':
                        binding['extra_headers'] = external.bazaarlink_headers({})
                elif api:
                    if not self.api_key:
                        return
                    binding = dict(api_base=DIRECT_URL, api_key=self.api_key, store=False)
                elif plan:
                    binding = dict(api_base=os.environ['UIF_PLAN_URL'], api_key=self.plan_key, store=False)
                else:
                    binding = dict(api_key=os.environ['CLOUDFLARE_API_KEY'])
                test.update(binding)
                test['model'] = model
                test['stream'] = True
                test['num_retries'] = 0
                if ext and (tag in ('requesty', 'bazaarlink') or tag in external.DOCUMENTED):
                    test['stream_options'] = {'include_usage': True}
                for color in ('blue', 'red'):
                    if ext and not self.external_binding_current(tag, key, binding_epoch):
                        return
                    if (workers and workers_held()) or (api and await direct_cooling()) or (ext and self.external_held(route)):
                        return
                    if ext and tag == 'xkiro':
                        async with self.xkiro_qualification.slot(name) as allowed:
                            # Recheck the owner allowance after waiting for
                            # a group place, not only at initial election.
                            if not allowed or self.external_held(route) or not self.external_binding_current(tag, key, binding_epoch):
                                return
                            stream = await acompletion(**test)
                            chunks = [part async for part in stream]
                    else:
                        stream = await acompletion(**test)
                        chunks = [part async for part in stream]
                    if ext and (tag == 'requesty' or tag in external.DOCUMENTED):
                        usage = [part.usage for part in chunks if getattr(part, 'usage', None) is not None]
                        if tag == 'requesty':
                            if not usage or not external.zero(getattr(usage[-1], 'cost', None)):
                                return
                        elif tag == 'zai' and any(getattr(part, 'cost', None) is not None
                                                and not external.zero(part.cost) for part in usage):
                            # Z.ai stock map has zero price for these models.
                            # Groq's stock standard pricing is a nominal estimate,
                            # not an actual billed charge on a Free account.
                            # Never use either as owner-account entitlement.
                            return
                    reply = stream_chunk_builder(chunks=chunks)
                    choice = reply.choices[0]
                    observed_model = reply.model
                    if ext and tag == 'bazaarlink':
                        # Exact named free variant or its same canonical base;
                        # actual cost/host must be confirmed by vendor readback.
                        if observed_model not in (name, name.removesuffix(':free')) or not reply.id:
                            return
                        if not await self.bazaarlink_zero_receipt(name, reply.id):
                            return
                        observed_model = name
                    call, = choice.message.tool_calls
                    if (not call.id or observed_model not in (model, name if ext else model.removeprefix('cloudflare/').removeprefix('openai/responses/'))
                            or choice.finish_reason != 'tool_calls' or call.function.name != 'record_color'
                            or json.loads(call.function.arguments) != {'color': color}):
                        return
                    test['messages'].extend([
                        dict(role='assistant', content='', tool_calls=[call.model_dump()]),
                        dict(role='tool', tool_call_id=call.id, content='Done'),
                        dict(role='user', content='Now call record_color once with red.')])
                if (workers and workers_held()) or (api and await direct_cooling()) or (ext and self.external_held(route)):
                    return
                # Do not let a new binding inherit a deployment qualified by a
                # replaced credential while this probe was in flight.
                if ext and not self.external_binding_current(tag, key, binding_epoch):
                    return
                params = LiteLLM_Params(model=model, **binding)
                info = {'id': route, 'supports_function_calling': True,
                        'max_input_tokens': self.windows[route]}
                if ext and tag == 'groq':
                    # The authenticated refusal proves an 8K TPM ceiling, while
                    # stock exposes an input-fit contract here. It does not
                    # expose a verified combined input-plus-completion estimate,
                    # so preserve stock selection rather than inventing one.
                    # LiteLLM precall._fit compares only the counted input with
                    # this window. Vendor output reservation and cache credit
                    # are unknown. See test_stock_input_fit_excludes_output.
                    info['uif_catalog_context_window'] = self.windows[route]
                    info['max_input_tokens'] = min(self.windows[route], 8000)
                deployment = Deployment(model_name='uif-tools', litellm_params=params,
                                        model_info=info)
                result = {}
            else:
                key = os.environ['OPENROUTER_API_KEY']
                test = json.loads(Path(__file__).with_name('tool.json').read_text())
                async with httpx.AsyncClient(trust_env=False) as client:
                    response = await client.post('https://openrouter.ai/api/v1/chat/completions',
                        headers={'Authorization': 'Bearer ' + key},
                        json=dict(test, model=name, provider=provider))
                headers = response.headers
                status = response.status_code
                response.raise_for_status()
                result = response.json()
                choice = result['choices'][0]
                call, = choice['message']['tool_calls']
                if not (result['model'] == name and result['usage']['cost'] == 0
                        and result['usage']['is_byok'] is False and choice['finish_reason'] == 'tool_calls'
                        and call['function']['name'] == 'record_color'
                        and json.loads(call['function']['arguments']) == {'color': 'blue'}):
                    print('UIF tool check mismatch', name, tag, file=sys.stderr, flush=True)
                    return
                params = LiteLLM_Params(model=model, api_key=key, extra_body={'provider': provider})
                deployment = Deployment(model_name='uif-tools', litellm_params=params,
                    model_info={'id': f'{name}@{tag}', 'supports_function_calling': True})
            await router.aapply(ChangeSet(upsert=[deployment], refresh_model_info=not (workers or plan or api or ext)))
            if ext and not self.external_binding_current(tag, key, binding_epoch):
                return
            admitted = True
            if ext:
                self.external_qualified[route] = external_key_id
            self.backoff.pop(route, None)
            print('UIF tool check passed', name, tag, result.get('id'), file=sys.stderr, flush=True)
        except Exception as error:
            self.direct_quota(route, error)
            self.external_quota(route, error)
            if workers and daily_limit(error):
                workers_exhausted().touch(mode=0o600)
            status = getattr(error, 'status_code', status)
            headers = getattr(getattr(error, 'response', None), 'headers', headers)
            print('UIF tool check unavailable', name, tag, status, file=sys.stderr, flush=True)
        finally:
            if not admitted:
                try:
                    delay = Retry().parse_retry_after(headers['retry-after'])
                except (KeyError, InvalidHeader):
                    delay = None
                # Use the server's retry interval or back off on subsequent demand.
                if delay is None:
                    delay = self.backoff.get(route, router.retry_after)
                    self.backoff[route] = min(delay * 2, Retry.DEFAULT_BACKOFF_MAX)
                self.retry[route] = time.monotonic() + delay

    def ready_routes(self, *, require_window=True):
        # Native upsert publishes the ID before its asynchronous catalog read finishes.
        pending = {r for r, task in self.checking.items() if not task.done()}
        return registered_routes(require_window=require_window) - pending

    async def discover(self, available):
        from litellm.proxy.proxy_server import llm_router
        if llm_router is None:
            return
        registered = {route for route in self.ready_routes(require_window=False)
                      if self.external_binding_ready(route)}
        tasks = []
        for route in available - registered:
            if self.retry.get(route, 0) > time.monotonic():
                continue
            if route not in self.checking or self.checking[route].done():
                self.checking[route] = asyncio.create_task(self.qualify(llm_router, route))
            tasks.append(self.checking[route])
        if not tasks:
            return
        # Registration alone does not establish usability during a native cooldown.
        # Return as soon as any healthy route is ready; remaining independent
        # qualifications continue in background, not in this request's path.
        pending = set(tasks)
        while pending:
            rows = llm_router.registry().deployments('uif-tools', source='named') or ()
            ready = {route for route in available & self.ready_routes()
                     if self.external_binding_ready(route)}
            ids = [row['model_info']['id'] for row in rows
                   if identity(row['litellm_params']) in ready and not row['model_info'].get('blocked')]
            cooling = await llm_router.health().cooldowns.async_get_active_cooldowns(ids, None)
            if set(ids).difference(key for key, _ in cooling):
                return
            _, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)

    async def async_pre_call_deployment_hook(self, kwargs, call_type):
        retry = overflow.CURRENT.get()
        if retry is not None and retry.second:
            try:
                route = identity(kwargs)
            except (KeyError, TypeError, ValueError):
                route = None
            if (route not in self.ready_routes() or self.external_held(route)
                    or (is_cloudflare(route) and workers_held()) or not overflow.reserve_invocation(route,self.route_account(route))):
                raise HTTPException(429, "Exact approved Groq alternative unavailable.")
        # Workers AI chat requires string content, even for assistant tool calls.
        # Native Responses enters this hook before LiteLLM translates it.
        # Its bridged chat call re-enters with messages for the same normalization.
        model = str(kwargs.get('model'))
        base = (kwargs.get('api_base') or '').rstrip('/') + '/'
        provider = kwargs.get('custom_llm_provider')
        if base == external.BASES.get('bazaarlink'):
            if (not any(external.known_model('bazaarlink', name)
                        for name in (model, model.removeprefix('openai/')))
                    or not external.bazaarlink_request(kwargs)):
                raise HTTPException(400, 'Selected free provider supports named local function tools only.')
            return {**kwargs, 'extra_headers': external.bazaarlink_headers(kwargs.get('extra_headers')),
                    'headers': external.bazaarlink_headers(kwargs.get('headers'))}
        direct_free = next((tag for tag in external.DOCUMENTED if base == external.BASES.get(tag)
                            and (model.startswith(external.NATIVE_PREFIX[tag])
                                 or provider == tag)), None)
        if direct_free:
            if not external.local_function_request(kwargs):
                raise HTTPException(400, 'Selected free provider supports local function tools only.')
            # Neutral caller auto/default requests are standard service, never
            # the provider's auto-upgrade path. Groq's native chat and
            # Responses wire have different names for their standard tier.
            if direct_free == 'groq':
                result = {**kwargs, 'service_tier': 'default' if call_type in
                          ('aresponses', 'responses') else 'on_demand'}
                # Groq chat rejects OpenRouter's response-only reasoning_details
                # in prior assistant messages. Keep visible content, tool IDs
                # and all other providers' original request history unchanged.
                if isinstance(kwargs.get('messages'), list):
                    result['messages'] = [
                        {k: v for k, v in message.items() if k != 'reasoning_details'}
                        if isinstance(message, dict) and message.get('role') == 'assistant'
                        else message for message in kwargs['messages']]
                return result
            if 'service_tier' in kwargs:
                return {k: v for k, v in kwargs.items() if k != 'service_tier'}
            return
        workers = model.startswith('cloudflare/@cf/') or (
            kwargs.get('custom_llm_provider') == 'cloudflare' and model.startswith('@cf/'))
        if not workers or 'messages' not in kwargs:
            return
        from litellm.litellm_core_utils.prompt_templates.common_utils import (
            handle_messages_with_text_only_content_lists_as_str as text_messages,
        )
        # Mistral-style private reasoning chunks can occur in shared history.
        # Workers' OpenAI-compatible chat rejects this foreign content variant.
        # Keep visible text and tool-call identity; don't promote private thought
        # into visible text or alter the original request for other providers.
        messages = []
        for message in kwargs['messages']:
            content = message.get('content')
            if (message.get('role') == 'assistant' and isinstance(content, list)
                    and any(isinstance(part, dict) and part.get('type') == 'thinking'
                            for part in content)
                    and all(isinstance(part, dict) and (
                        part.get('type') == 'thinking' or
                        (part.get('type') == 'text' and isinstance(part.get('text'), str)))
                            for part in content)):
                message = dict(message, content='\n'.join(
                    part['text'] for part in content if part.get('type') == 'text'))
            messages.append(message)
        messages = text_messages(messages)
        return {**kwargs, 'messages': [
            dict(m, content='') if m.get('role') == 'assistant' and m.get('tool_calls')
            and m.get('content') is None else m for m in messages
        ]}

    @staticmethod
    def route_account(route):
        if isinstance(route, tuple):
            return 'openrouter'
        if not isinstance(route, str):
            return None
        if route.startswith(DIRECT):
            return 'direct-openai'
        if route.startswith('openai/responses/'):
            return 'subscription'
        if is_cloudflare(route):
            return 'workers'
        ext = external.split(route)
        return ext[0] if ext else None

    def direct_quota(self, route, error):
        # LiteLLM cools individual deployments. A billing rejection covers this key.
        if not (isinstance(route, str) and route.startswith(DIRECT)
                and getattr(error, 'status_code', None) == 429):
            return
        codes = {'insufficient_quota', 'credit_balance_exhausted',
                 'organization_usage_limit_exceeded', 'organization_spend_limit_exceeded',
                 'project_spend_limit_exceeded', 'api_key_spend_limit_exceeded'}
        def code(body):
            detail = body.get('error', body) if isinstance(body, dict) else None
            value = detail.get('code') if isinstance(detail, dict) else None
            return value if isinstance(value, str) else None
        from litellm.proxy.proxy_server import llm_router
        if code(getattr(error, 'body', None)) not in codes:
            # Stock LiteLLM may preserve the original provider response while
            # losing its mapped exception body. Only an authenticated exact
            # direct endpoint's structured response can restore that code.
            if llm_router is None or not RetryAccountDiversity.vendor_429(error):
                return
            exact = any(row['model_info']['id'] == route == identity(row['litellm_params'])
                        for row in llm_router.registry().deployments('uif-tools', source='named') or ())
            response = getattr(error, 'response', None)
            try:
                url = response.request.url
                if (not exact or url.scheme != 'https' or url.host != 'api.openai.com'
                        or url.port not in (None, 443) or url.path not in ('/v1/responses', '/v1/chat/completions')
                        or len(response.content) > 65536 or code(response.json()) not in codes):
                    return
            except (AttributeError, ValueError, RuntimeError):
                return
        from litellm.router_rust.core import retry_after_seconds
        if llm_router is None:
            return
        cache = llm_router.health().cooldowns
        ttl = retry_after_seconds(error)
        # Late responses must not shorten a provider reset already in force.
        keys = [DIRECT]  # Also covers aliases discovered during this cooldown.
        for row in llm_router.registry().deployments('uif-tools', source='named') or ():
            key = row['model_info']['id']
            if key.startswith(DIRECT) and identity(row['litellm_params']) == key:
                keys.append(key)
        deadline = time.time() + (cache.default_cooldown_time if ttl is None else ttl)
        active = dict(cache.get_active_cooldowns(keys, None))
        for key in keys:
            old = active.get(key)
            if old and old['timestamp'] + old['cooldown_time'] >= deadline:
                continue
            cache.add_deployment_to_cooldown(key, error, 429, ttl)

    async def bazaarlink_zero_receipt(self, model, response_id):
        if not isinstance(response_id, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,200}', response_id):
            return False
        base = external.BASES.get('bazaarlink')
        key = self.external_keys.get('bazaarlink')
        if not base or not key:
            return False
        async with httpx.AsyncClient(base_url=base, trust_env=False,
                    headers={'Authorization': 'Bearer ' + key}) as client:
            for attempt in range(3):
                response = await client.get('generation', params={'id': response_id})
                if response.status_code == 404 and attempt < 2:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                response.raise_for_status()
                return external.bazaarlink_receipt(model, response_id, response.json())
        return False

    def external_held(self, route):
        ext = external.split(route)
        return bool(ext and self.external_holds.get(ext[0], 0) > time.monotonic())

    def external_quota(self, route, error):
        ext = external.split(route)
        if not ext:
            return
        delay = external.cooldown_seconds(ext[0], error)
        if delay is not None:
            self.external_holds[ext[0]] = max(self.external_holds.get(ext[0], 0),
                                               time.monotonic() + delay)

    async def external_eligible(self, provider, key=None):
        key = key if key is not None else self.external_keys.get(provider)
        base = external.BASES.get(provider)
        if not key or not base:
            return False
        if self.external_holds.get(provider, 0) > time.monotonic():
            return None
        try:
            async with httpx.AsyncClient(base_url=base, trust_env=False,
                    headers={'Authorization': 'Bearer ' + key}) as client:
                if provider == 'xkiro':
                    eligible = external.xkiro_entitlement(await read(client, 'usage'))
                    if eligible is not True:
                        return eligible
                elif provider == 'bazaarlink':
                    key, credits = await asyncio.gather(read(client, 'key'), read(client, 'credits'))
                    if not external.bazaarlink_entitlement(key, credits):
                        return False
                return external.catalog_routes(provider, await read(client, 'models'))
        except (httpx.HTTPError, LookupError, ValueError, TypeError, AttributeError):
            return False

    async def external_current(self, provider, key):
        task_key = (provider, self.external_key_id(key))
        task = self.pending.get(task_key)
        if task is None or task.done():
            task = asyncio.create_task(asyncio.wait_for(
                self.external_eligible(provider, key), timeout=PROBE_TIMEOUT_SECONDS))
            self.pending[task_key] = task
        # Caller cancellation must not cancel another selection sharing this probe.
        return await asyncio.shield(task)

    async def async_post_call_failure_deployment_hook(self, request_data, exception, call_type, fallback_depth=None):
        info = request_data.get('model_info') or {}
        self.direct_quota(info.get('id'), exception)
        # Match exact deployed native subscription identity, not a provider
        # message or caller-supplied model_info. The owner router registry
        # supplies the admitted deployment and authenticated plan endpoint.
        from litellm.proxy.proxy_server import llm_router
        exact_subscription = False
        account = None
        deployment = None
        admitted_route = None
        if llm_router is not None and isinstance(info.get('id'), str):
            for row in llm_router.registry().deployments('uif-tools', source='named') or ():
                params = row['litellm_params']
                key = row['model_info']['id']
                if key == info['id']:
                    admitted_route = identity(params)
                    account = self.route_account(admitted_route)
                    deployment = key
                if key == info['id'] and key == identity(params) and external.split(key):
                    self.external_quota(key, exception)
                if key == info['id'] and key == identity(params) and key.startswith('openai/responses/'):
                    base = (params.get('api_base') or '').rstrip('/') + '/'
                    exact_subscription = bool(self.plan_key and base == os.getenv('UIF_PLAN_URL'))
                    break
        state = self.owner_quota_receipt.state.get()
        self.retry_diversity.deployment(state.original if state else None, request_data, exception, account, deployment)
        overflow.failure(state.original if state else None,request_data,exception,account,deployment,admitted_route)
        self.owner_quota_receipt.deployment(request_data, exception, exact_subscription=exact_subscription)

    async def async_post_call_success_deployment_hook(self, request_data, response, call_type):
        # Observation only: no response mutation or content inspection.
        retry = overflow.CURRENT.get()
        if retry is None or not retry.second:
            return
        from litellm.proxy.proxy_server import llm_router
        info = request_data.get('model_info') or {}
        state = self.owner_quota_receipt.state.get()
        if llm_router is None or not isinstance(info.get('id'),str):
            return
        for row in llm_router.registry().deployments('uif-tools',source='named') or ():
            if row['model_info']['id'] == info['id']:
                route = identity(row['litellm_params'])
                overflow.observe_alternate(state.original if state else None,request_data,
                    self.route_account(route),info['id'],route)
                return

    async def async_post_call_failure_hook(self, request_data, original_exception, **kwargs):
        error = original_exception
        state = self.owner_quota_receipt.state.get()
        self.retry_diversity.finish(state.original if state else None, request_data, error)
        overflow.finish(state.original if state else None,request_data,error)
        if self.owner_quota_receipt.finish(request_data, error):
            # Preserve the exact hard account limit for this caller. The
            # existing router selection excludes the held account for the
            # next fresh request; do not silently retry the original.
            return HTTPException(error.status_code, CAP, headers={"x-should-retry":"false"})
        available = {route for route in self.selection.get() or ()
                     if not (is_cloudflare(route) and workers_held())}
        if (isinstance(error, RateLimitError) and error.llm_provider == 'cloudflare'
                and error.status_code == 429 and daily_limit(error)):
            workers_exhausted().touch(mode=0o600)
            if all(is_cloudflare(route) for route in available):
                return HTTPException(429, "Workers AI daily usage limit reached.",
                                     headers={"x-should-retry": "false"})
        if (all(isinstance(route, tuple) for route in available)
                and isinstance(error, RateLimitError) and error.llm_provider == "openrouter"
                and error.status_code == 429 and DAILY in str(error)):
            return HTTPException(429, "Shared daily usage limit reached. " + DAILY,
                                 headers={"x-should-retry": "false"})


    async def eligible(self, check, url, key):
        try:
            async with httpx.AsyncClient(base_url=url, trust_env=False,
                    headers={'Authorization': 'Bearer ' + (self.plan_key if check is subscription else self.api_key if check is direct else os.environ[key])}) as client:
                return await check(client)
        except (httpx.HTTPError, LookupError, ValueError, TypeError, AttributeError):
            return False  # Unknown availability, distinct from a verified empty catalog.

    async def current(self, check, url, key):
        # Concurrent selections share only the in-flight account read.
        task = self.pending.get(check)
        if task is None or task.done():
            task = asyncio.create_task(asyncio.wait_for(
                self.eligible(check, url, key), timeout=PROBE_TIMEOUT_SECONDS))
            self.pending[check] = task
        return await asyncio.shield(task)

    async def availability(self):
        external_keys = self.refresh_external_keys()
        epochs = self.external_binding_epochs.copy()
        probes = []
        if os.getenv('OPENROUTER_API_KEY'):
            probes.append(self.current(openrouter, 'https://openrouter.ai/api/v1/', 'OPENROUTER_API_KEY'))
        account = os.getenv('CLOUDFLARE_ACCOUNT_ID')
        if account and os.getenv('CLOUDFLARE_API_KEY'):
            probes.append(self.current(cloudflare,
                f'https://api.cloudflare.com/client/v4/accounts/{account}/', 'CLOUDFLARE_API_KEY'))
        url = os.getenv('UIF_PLAN_URL', '')
        if re.fullmatch(r'http://127[.]0[.]0[.]1:[0-9]+/v1/', url) and self.plan_key:
            probes.append(self.current(subscription, url, None))
        if self.api_key and not await direct_cooling():
            probes.append(self.current(direct, DIRECT_URL, None))
        existing_probe_count = len(probes)
        # The fixed provider map bounds the work.  A failing optional account
        # excludes only itself; it cannot turn an independently verified free
        # route into an unavailable one.
        probes.extend(self.external_current(provider, key) for provider, key in external_keys.items())
        results = await asyncio.gather(*probes, return_exceptions=True)
        # Recheck even when there was no concurrent caller during discovery.
        self.refresh_external_keys()
        # A concurrent selection may have observed a newer owner binding.
        # A late response for the old account cannot authorize the new one.
        for index, (provider, key) in enumerate(external_keys.items(), existing_probe_count):
            if not self.external_binding_current(provider, key, epochs[provider]):
                results[index] = False
        results = [result if result is None or isinstance(result, (dict, set)) else False
                   for result in results]
        for result in results:
            if isinstance(result, dict):
                self.windows.update(result)
            if isinstance(result,(VerifiedFreeSet,VerifiedFreeDict)):
                overflow.verified_free(result,result.expires)
        available = set().union(*(result for result in results if result))
        if available:
            await self.discover(available)
        eligible = {route for route in available & self.ready_routes()
                    if not self.external_held(route) and self.external_binding_ready(route)}
        if workers_held():
            eligible = {route for route in eligible if not is_cloudflare(route)}
        # Missing metadata and qualification backoff are not quota receipts.
        if results and all(result is None for result in results):
            detail = (DAILY if os.getenv('OPENROUTER_API_KEY') and results[0] is None else
                      'Workers AI' if existing_probe_count else 'External free account')
            raise HTTPException(429, "Shared daily usage limit reached. " + detail,
                                headers={"x-should-retry": "false"})
        return eligible

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        if data.get('model') == 'uif-tools':
            self.owner_quota_receipt.pre(data)
            self.retry_diversity.pre()
            state = self.owner_quota_receipt.state.get()
            original = state.original if state else None
            previous = self.retry_diversity.pending.get(self.retry_diversity.key(original)) if original else None
            repeated = overflow.pre(original,data,previous)
            eligible = await self.availability() if repeated is None else repeated
            self.selection.set(eligible)
            overflow.available(eligible,self.route_account)

    async def async_filter_deployments(self, model, healthy_deployments, **kwargs):
        eligible = self.selection.get()
        if eligible is None:
            eligible = await self.availability()
        if workers_held():
            eligible = {route for route in eligible if not is_cloudflare(route)}
        if self.api_key and await direct_cooling():
            eligible = {r for r in eligible if not (isinstance(r, str) and r.startswith(DIRECT))}
        # Metadata and dispatch are separated by awaits in the stock router.
        # Re-read only explicitly bound accounts before returning candidates.
        self.refresh_external_keys()
        rows = [d for d in healthy_deployments
                if (route := identity(d['litellm_params'])) in eligible
                and self.external_binding_ready(route) and not self.external_held(route)]
        retry = overflow.CURRENT.get()
        if retry is not None and retry.second:
            current_ready = self.ready_routes()
            rows = [r for r in rows if identity(r['litellm_params']) in current_ready]
            from litellm.proxy.proxy_server import llm_router
            from litellm.router_rust.steps.callbacks import _PICK_SCOPE
            scope = _PICK_SCOPE.get()
            request = kwargs.get('request_kwargs')
            def fit(rows):
                if llm_router is None or scope is None or not isinstance(request,dict):
                    return []
                return llm_router._pre_call_checks(model=model, healthy_deployments=rows,
                    messages=kwargs.get('messages'), input=scope.input, request_kwargs=request)
            return overflow.select_alternative(rows,lambda row:self.route_account(identity(row['litellm_params'])),
                lambda row:identity(row['litellm_params']),fit) or []
        state = self.owner_quota_receipt.state.get()
        account = self.retry_diversity.rejected_account(state.original if state else None)
        if not account:
            return rows
        alternatives = [d for d in rows if (other := self.route_account(identity(d['litellm_params'])))
                        and other != account]
        if not alternatives:
            return rows
        # Confirm the same existing stock fit check, not a second policy.
        # For Responses the stock callback carries separated input in its
        # request-local pick scope. If that exact input isn't available, retain
        # ordinary routing; never deny the sole fit route based on guesswork.
        from litellm.proxy.proxy_server import llm_router
        from litellm.router_rust.steps.callbacks import _PICK_SCOPE
        scope = _PICK_SCOPE.get()
        request = kwargs.get('request_kwargs')
        if llm_router is None or scope is None or not isinstance(request, dict):
            return rows
        try:
            fit = llm_router._pre_call_checks(model=model, healthy_deployments=alternatives,
                        messages=kwargs.get('messages'), input=scope.input, request_kwargs=request)
        except Exception:
            return rows
        return list(fit) if fit else rows


allowance = SharedAllowance()
