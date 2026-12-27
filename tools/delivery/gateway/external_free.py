"""Trusted owner-bound, zero-price OpenAI-compatible provider adapters."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
import json
import os
import re
import stat
from urllib3.util import Retry
from urllib3.exceptions import InvalidHeader

ROOT = Path('/home/user/.config/uif')
PREFIX = 'external:'
IDENTIFIER = re.compile(r'[a-z][a-z0-9-]{0,63}', re.ASCII)
MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/@-]{0,255}', re.ASCII)

@dataclass(frozen=True)
class Adapter:
    identifier: str
    base_url: str
    catalog_path: str
    model_prefix: str
    # These remain absent unless the owner has recorded an exact documented
    # bound for this adapter. Generic discovery never invents a limit.
    qualification_parallelism: int | None = None
    input_token_limit: int | None = None
    # A reviewed narrow source grant may restrict discovery to exact names.
    allowed_models: tuple[str, ...] | None = None

def zero(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return False
    try:
        return Decimal(str(value)).is_zero()
    except (InvalidOperation, ValueError):
        return False

def _safe(path, *, directory=False):
    try:
        value = path.lstat()
        return (path.resolve() == path and value.st_uid == os.geteuid() and (directory or value.st_nlink == 1)
                and stat.S_IMODE(value.st_mode) == (0o700 if directory else 0o400)
                and (stat.S_ISDIR(value.st_mode) if directory else stat.S_ISREG(value.st_mode)))
    except OSError:
        return False

def unique_record(pairs):
    record = {}
    for name, value in pairs:
        if name in record:
            raise ValueError("duplicate descriptor field")
        record[name] = value
    return record


def adapters(root=ROOT):
    """Reload secure data-only records; discovery never enrols a credential."""
    directory = root / 'provider-adapters'
    if not _safe(directory, directory=True):
        return {}
    result = {}
    try: entries = list(directory.iterdir())
    except OSError: return {}
    required = {'schema', 'id', 'base_url', 'catalog_path', 'model_prefix', 'zero_price_only'}
    optional = {'qualification_parallelism', 'input_token_limit', 'allowed_models'}
    for path in entries:
        if path.suffix != '.json' or not _safe(path): continue
        try:
            row = json.loads(path.read_text('utf-8'), object_pairs_hook=unique_record)
            if (not isinstance(row, dict) or not required <= set(row) <= required | optional or row['schema'] != 'uif-provider-adapter/1'
                    or not isinstance(row['id'], str) or path.stem != row['id'] or not IDENTIFIER.fullmatch(row['id'])
                    or not isinstance(row['base_url'], str) or not re.fullmatch(r'https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/(?:[A-Za-z0-9._~-]+/)*', row['base_url'])
                    or (':' in row['base_url'].split('/')[2] and not 1 <= int(row['base_url'].split('/')[2].rsplit(':',1)[1]) <= 65535)
                    or not isinstance(row['catalog_path'], str) or not re.fullmatch(r'[A-Za-z0-9_./-]{1,128}', row['catalog_path'])
                    or any(part in ('', '.', '..') for part in row['catalog_path'].split('/'))
                    or any(part in ('.', '..') for part in row['base_url'].split('/'))
                    or not isinstance(row['model_prefix'], str) or not re.fullmatch(r'[A-Za-z0-9_./-]{0,64}', row['model_prefix'])
                    or row['zero_price_only'] is not True or row['id'] in result
                    or any(name in row and (type(row[name]) is not int or not 1 <= row[name] <= (128 if name == "qualification_parallelism" else 2**31-1))
                           for name in optional - {'allowed_models'})
                    or ('allowed_models' in row and (not isinstance(row['allowed_models'], list) or not row['allowed_models']
                        or any(not isinstance(name, str) or not MODEL.fullmatch(name) for name in row['allowed_models'])
                        or len(set(row['allowed_models'])) != len(row['allowed_models'])))): continue
            result[row['id']] = Adapter(row['id'], row['base_url'], row['catalog_path'], row['model_prefix'],
                                        row.get('qualification_parallelism'), row.get('input_token_limit'),
                                        tuple(row['allowed_models']) if 'allowed_models' in row else None)
        except (OSError, UnicodeError, ValueError, TypeError):
            continue
    return result

class Bases(dict):
    def _current(self): return {name: adapter.base_url for name, adapter in adapters().items()}
    def __iter__(self): return iter(self._current())
    def __getitem__(self, key): return self._current()[key]
    def get(self, key, default=None): return self._current().get(key, default)
    def items(self): return self._current().items()
BASES = Bases()

def load_key(provider, root=ROOT):
    if provider not in adapters(root) or not IDENTIFIER.fullmatch(provider): return ''
    expected = root / f'{provider}-delivery'
    variable = f'UIF_{provider.upper().replace("-", "_")}_KEY_FILE'
    if os.getenv(variable) != str(expected) or not _safe(expected): return ''
    try:
        value = expected.read_text('utf-8').removesuffix('\n')
        return value if 16 <= len(value) <= 4096 and not any(c.isspace() or ord(c) < 32 for c in value) else ''
    except (OSError, UnicodeError): return ''

def known_model(provider, name):
    return _allowed(adapters().get(provider), name)

def _allowed(adapter, name):
    return (adapter is not None and isinstance(name, str) and bool(MODEL.fullmatch(name))
            and (adapter.allowed_models is None or name in adapter.allowed_models))

def native_model(provider, name):
    adapter = adapters().get(provider)
    return adapter.model_prefix + name if _allowed(adapter, name) else ''

def split(route):
    if isinstance(route, str) and route.startswith(PREFIX):
        provider, _, name = route[len(PREFIX):].partition('/')
        if known_model(provider, name): return provider, name
    return None

def retain_qualified(qualified, current=None):
    """Loss prunes prior admission; reappearance never restores it."""
    current = adapters() if current is None else current
    return {route: key for route, key in qualified.items()
            if isinstance(route, str) and route.startswith(PREFIX)
            and route[len(PREFIX):].partition('/')[0] in current}

def identity(params, registry=None):
    if registry is None: registry = adapters()
    model = params.get('model', ''); base = (params.get('api_base') or '').rstrip('/') + '/'
    # Ambiguous descriptors fail closed; never use directory iteration order.
    matches = []
    for provider, adapter in registry.items():
        if base == adapter.base_url and isinstance(model, str) and model.startswith(adapter.model_prefix):
            name = model[len(adapter.model_prefix):]
            if _allowed(adapter, name): matches.append(f'{PREFIX}{provider}/{name}')
    return matches[0] if len(matches) == 1 else None

def managed_endpoint(params, registry):
    base = (params.get('api_base') or '').rstrip('/') + '/'
    return any(base == adapter.base_url for adapter in registry.values())

def catalog_routes(provider, catalog):
    registry = adapters()
    adapter = registry.get(provider)
    if adapter is None or not isinstance(catalog, dict) or not isinstance(catalog.get('data'), list): return {}
    routes, seen = {}, set()
    for row in catalog['data']:
        if not isinstance(row, dict): continue
        name = row.get('id'); capabilities = row.get('capabilities', {}); pricing = row.get('pricing', {}); window = row.get('context_length')
        route = f'{PREFIX}{provider}/{name}' if isinstance(name, str) else None
        if route in seen:
            routes.pop(route, None)
            continue
        seen.add(route)
        if (_allowed(adapter, name) and row.get('active', True) is True and isinstance(capabilities, dict) and capabilities.get('tools') is True
                and row.get('data_used_for_training') is False and isinstance(pricing, dict) and zero(pricing.get('input')) and zero(pricing.get('output'))
                and type(window) is int and window > 0):
            params = dict(model=adapter.model_prefix + name, api_base=adapter.base_url)
            if identity(params, registry) == route: routes[route] = window
    return routes

def cooldown_seconds(provider, error):
    if provider not in adapters() or getattr(error, 'status_code', None) != 429: return None
    try: return max(1, Retry().parse_retry_after((getattr(error, 'response', None).headers or {})['retry-after']))
    except (AttributeError, KeyError, InvalidHeader, TypeError): return None

def local_function_request(kwargs):
    tools = kwargs.get('tools', []); extra = kwargs.get('extra_body')
    return (isinstance(tools, list) and all(isinstance(tool, dict) and tool.get('type') == 'function' for tool in tools)
            and kwargs.get('web_search_options') is None and kwargs.get('compound_custom') is None
            and kwargs.get('service_tier') in (None, 'default', 'auto', 'on_demand') and (extra is None or isinstance(extra, dict))
            and not any(key in (extra or {}) for key in ('tools', 'web_search_options', 'compound_custom', 'service_tier', 'mcp', 'web_search')))
