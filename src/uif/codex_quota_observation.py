"""Diagnostic projection of Codex app-server account/rateLimits/read v2.

This parser consumes the method's result JSON, not the JSON-RPC envelope.
It does not launch Codex, authenticate a result, prove coverage/pricing, or
provide reservation authority. Account/session and receipt provenance must
be bound independently by the eventual installed adapter.
"""

from dataclasses import dataclass
import json
import re


@dataclass(frozen=True)
class QuotaWindow:
    name: str
    used_percent: int
    duration_minutes: int
    resets_at_epoch_seconds: int


@dataclass(frozen=True)
class CreditObservation:
    has_credits: bool
    unlimited: bool
    reported_balance: str | None


@dataclass(frozen=True)
class AccountRateLimitObservation:
    windows: tuple[QuotaWindow, ...]
    ordinary_usage_allowed: bool | None
    spend_control_reached: bool | None
    observed_at_epoch_seconds: int | None = None
    credits: CreditObservation | None = None


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("non-JSON constant")


def _iso_epoch(value):
    return type(value) is int and 0 < value <= 253402300799


def _credits(value):
    if (type(value) is not dict or type(value.get("hasCredits")) is not bool
            or type(value.get("unlimited")) is not bool or "balance" not in value):
        return None
    balance = value["balance"]
    if balance is not None and (type(balance) is not str or len(balance) > 32
                                or re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", balance) is None):
        return None
    return CreditObservation(value["hasCredits"], value["unlimited"], balance)


def parse_account_rate_limits(raw, *, account, limit_id, now_epoch_seconds):
    """Read the configured metered bucket's explicitly reported current windows.

    Never substitute the compatibility mirror for a missing identified bucket.
    This deliberately holds incomplete/unknown-version evidence, and the
    observed percentage is not a conservative admission headroom estimate.
    """
    if (type(raw) is not bytes or not 0 < len(raw) <= 64_000
            or type(account) is not str or not account
            or type(limit_id) is not str or not limit_id
            or not _iso_epoch(now_epoch_seconds)):
        return None
    try:
        reply = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                           parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        return None
    if type(reply) is not dict or reply.get("accountId") != account:
        return None
    buckets = reply.get("rateLimitsByLimitId")
    if type(buckets) is not dict:
        return None
    bucket = buckets.get(limit_id)
    if type(bucket) is not dict or bucket.get("limitId") != limit_id:
        return None
    allowed = reply.get("ordinaryUsageAllowed")
    reached = bucket.get("spendControlReached")
    if any(value is not None and type(value) is not bool for value in (allowed, reached)):
        return None
    windows = []
    for name in ("primary", "secondary"):
        if name not in bucket:
            return None
        entry = bucket[name]
        # The App Server wire contract permits either window to be null.
        # This diagnostic does not prove completeness for sender admission.
        if entry is None:
            continue
        if type(entry) is not dict:
            return None
        used, duration, reset = (entry.get(k) for k in
                                 ("usedPercent", "windowDurationMins", "resetsAt"))
        if (type(used) is not int or not 0 <= used <= 100
                or type(duration) is not int or not 0 < duration < 2**31
                or not _iso_epoch(reset) or reset <= now_epoch_seconds):
            return None
        windows.append(QuotaWindow(name, used, duration, reset))
    if not windows:
        return None
    return AccountRateLimitObservation(tuple(windows), allowed, reached,
                                       now_epoch_seconds, _credits(bucket.get("credits")))
