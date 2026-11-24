"""Offline admission predicates for exact OpenCode no-spend routes.

This module neither launches OpenCode nor performs a request. Its caller must
supply a trusted, freshly observed route record and guard the final transport.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
import re


@dataclass(frozen=True)
class Route:
    provider: str
    model: str
    binary_sha256: str
    account: str


@dataclass(frozen=True)
class FreeEvidence:
    route: Route
    observed_at: datetime
    expires_at: datetime
    free_only: bool
    no_paid_fallback: bool


def admissible(route: Route, evidence: FreeEvidence, *, now: datetime,
               observed_binary_sha256: str) -> bool:
    """Check freshness and identity; caller owns provenance of all observations."""
    times = (now, evidence.observed_at, evidence.expires_at)
    if not all(isinstance(value, datetime) and value.utcoffset() == timedelta(0)
               for value in times):
        return False
    if not (evidence.route == route and evidence.free_only is True
            and evidence.no_paid_fallback is True
            and evidence.observed_at <= now < evidence.expires_at
            and all(isinstance(value, str) for value in (
                route.provider, route.model, route.binary_sha256,
                route.account, observed_binary_sha256,
            ))
            and bool(route.account.strip())
            and re.fullmatch(r"[a-f0-9]{64}", route.binary_sha256)
            and route.binary_sha256 == observed_binary_sha256):
        return False
    if route.provider == "openrouter":
        return bool(re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+:free", route.model))
    if route.provider == "groq":
        return bool(re.fullmatch(r"[a-z0-9_.-]+(?:/[a-z0-9_.-]+)?", route.model))
    return False


def request_matches(route: Route, *, method: str, url: str, body: dict) -> bool:
    """Refuse service/route/model substitutions at the final chat boundary.

    No server-side tools, plugins or extra provider parameters are admitted.
    This is not proof of quota, prices, client retries, or user data permission.
    """
    if method != "POST" or type(body) is not dict or body.get("model") != route.model:
        return False
    common = {"model", "messages", "stream", "max_tokens", "max_completion_tokens"}
    if route.provider == "openrouter":
        if url != "https://openrouter.ai/api/v1/chat/completions":
            return False
        if not re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+:free", route.model):
            return False
        flags = body.get("provider")
        if (type(flags) is not dict or flags.keys() != {"allow_fallbacks", "max_price"}
                or flags["allow_fallbacks"] is not False):
            return False
        ceiling = flags["max_price"]
        return (body.keys() <= common | {"provider"} and type(ceiling) is dict
                and ceiling.keys() == {"prompt", "completion"}
                and all(type(value) is int and value == 0 for value in ceiling.values()))
    return (route.provider == "groq"
            and bool(re.fullmatch(r"[a-z0-9_.-]+(?:/[a-z0-9_.-]+)?", route.model))
            and url == "https://api.groq.com/openai/v1/chat/completions"
            and body.keys() <= common)
