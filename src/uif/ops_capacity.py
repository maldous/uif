"""Read-only projection of account-scoped, independently observed capacity."""

import re
from datetime import datetime
from math import isfinite

PROVIDERS = (
    "Codex/ChatGPT",
    "OpenAI API",
    "OpenRouter",
    "Grok/xAI",
    "Itervox",
    "UIF OpenAPI",
)
FACTS = (
    "configured",
    "authenticated",
    "reachable",
    "supported",
    "eligible",
    "available",
)
STATES = frozenset(
    (
        *FACTS,
        "throttled",
        "exhausted",
        "disabled",
        "unknown",
        "unauthenticated",
        "unreachable",
        "unsupported",
        "ineligible",
    )
)
_COUNTS = (
    "context_window",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "requests_used",
    "requests_remaining",
    "requests_limit",
    "tokens_used",
    "tokens_remaining",
    "tokens_limit",
)
_NUMBER = ("latency_ms", "error_rate", "cost")
_TIMES = ("observed_at", "last_verified_at", "reset_at", "retry_at")
_METERS = ("requests", "tokens", "percent")
_DECLARED_FACTS = {"configured", "supported"}
_ACCOUNT_LABEL = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


def _label(value):
    if isinstance(value, str) and 0 < len(value) <= 160 and value.isprintable():
        return value
    return None


def _time(value):
    if _label(value):
        try:
            if datetime.fromisoformat(value).utcoffset() is not None:
                return value
        except ValueError:
            pass
    return None


def _count(value):
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


def _measurement(field, value):
    if type(value) not in (int, float) or value < 0 or value > 2**53 - 1:
        return None
    if not isfinite(value) or (field == "error_rate" and value > 1):
        return None
    return value


def _labels(value):
    if type(value) not in (list, tuple):
        return None
    return list(dict.fromkeys(item for item in map(_label, value[:64]) if item))


def _quotas(rows, observed_at):
    if type(rows) not in (list, tuple):
        return None
    result = []
    for row in rows[:32]:
        if not isinstance(row, dict) or row.get("unit") not in _METERS:
            continue
        measured_at = _time(row["observed_at"]) if "observed_at" in row else observed_at
        result.append(
            {
                "unit": row["unit"],
                "window": _label(row.get("window")),
                "limit": _count(row.get("limit")),
                "used": _count(row.get("used")) if measured_at else None,
                "remaining": _count(row.get("remaining")) if measured_at else None,
                "observed_at": measured_at,
                "reset_at": _time(row.get("reset_at")) if measured_at else None,
            }
        )
    return result


def _project(name, source):
    alias = source.get("account_label")
    row = {
        "name": name,
        "account_label": alias
        if isinstance(alias, str) and _ACCOUNT_LABEL.fullmatch(alias)
        else None,
        "model": _label(source.get("model")),
    }
    row.update((field, _time(source.get(field))) for field in _TIMES)
    observed_at = row["observed_at"]
    state = source.get("state")
    row["state"] = (
        state
        if isinstance(state, str)
        and state in STATES
        and (observed_at or state == "configured")
        else "unknown"
    )
    row.update(
        (
            field,
            source[field]
            if type(source.get(field)) is bool
            and (observed_at or field in _DECLARED_FACTS)
            else None,
        )
        for field in FACTS
    )
    row.update(
        (
            field,
            _count(source.get(field))
            if observed_at or field == "context_window"
            else None,
        )
        for field in _COUNTS
    )
    row.update(
        (field, _measurement(field, source.get(field)) if observed_at else None)
        for field in _NUMBER
    )
    if observed_at and name == "Codex/ChatGPT" and type(source.get("ordinary_usage_allowed")) is bool:
        row["ordinary_usage_allowed"] = source["ordinary_usage_allowed"]
    row["currency"] = _label(source.get("currency"))
    row["capabilities"] = _labels(source.get("capabilities"))
    row["reasoning_levels"] = _labels(source.get("reasoning_levels"))
    row["reasoning_level"] = _label(source.get("reasoning_level"))
    row["quotas"] = _quotas(source.get("quotas"), observed_at)
    return row


def provider_capacity(observations=()):
    """Return sanitized current observations supplied by the caller.

    Each input is an independently verified local record. Retain separate rows
    when a provider has several model/account observations. No lookup, active
    test, inferred status or extrapolation from reset dates occurs here.
    """
    records = {name: [] for name in PROVIDERS}
    for source in observations:
        if isinstance(source, dict) and (name := _label(source.get("name"))):
            records.setdefault(name, []).append(_project(name, source))
    return {
        "items": [
            row
            for name, rows in records.items()
            for row in (rows or [_project(name, {})])
        ]
    }
