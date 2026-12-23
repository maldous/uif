"""Metadata-only discovery for optional, owner-bound independent free accounts."""
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
import os
import re
import stat
from urllib3.util import Retry
from urllib3.exceptions import InvalidHeader

BASES = {'xkiro': 'https://api.xkiro.com/v1/',
         'requesty': 'https://router.requesty.ai/v1/'}
ROOT = Path('/home/user/.config/uif')
PREFIX = 'external:'
MODEL = re.compile(r'[\w.-]+/[\w.-]+(?::free)?', re.ASCII)


def load_key(provider, root=ROOT):
    """An explicit trusted daemon binding, never auto-enroll a file on disk."""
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


def split(route):
    if isinstance(route, str) and route.startswith(PREFIX):
        provider, _, name = route[len(PREFIX):].partition('/')
        if provider in BASES and MODEL.fullmatch(name):
            return provider, name
    return None


def identity(params):
    model = params.get('model', '')
    base = (params.get('api_base') or '').rstrip('/') + '/'
    for provider, url in BASES.items():
        if base == url and model.startswith('openai/') and MODEL.fullmatch(model[7:]):
            return f'{PREFIX}{provider}/{model[7:]}'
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


def catalog_routes(provider, catalog):
    routes = {}
    for row in catalog['data']:
        name = row['id']
        if not MODEL.fullmatch(name) or name.startswith(('policy/', 'auto/')):
            continue
        if provider == 'xkiro':
            eligible = (row.get('modality') == 'chat' and row.get('access_tier') == 'free'
                        and row.get('capabilities', {}).get('tools') is True
                        and zero(row['pricing']['input']) and zero(row['pricing']['output']))
            window = row.get('context_length')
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
    if provider == 'xkiro':
        if not isinstance(detail, dict) or detail.get('code') != 'free_token_quota_exceeded':
            return None
        now = datetime.now(timezone.utc)
        reset = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        return max(1, (reset-now).total_seconds())
    # Requesty's documented free RPM/RPD limit is shared across the account;
    # use server Retry-After or the incumbent conservative router interval.
    headers = getattr(getattr(error, 'response', None), 'headers', {})
    try:
        return max(1, Retry().parse_retry_after(headers['retry-after']))
    except (KeyError, InvalidHeader, TypeError):
        return 60
