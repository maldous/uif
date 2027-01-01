"""Compare the latest original receipt with an owner decision and current inputs.

The owner callback receives the independently observed target and returns
{criterion: {"decision": {receipt_sha256, fingerprint, owner, reference,
reviewed_at, expires_at}, "current": fingerprint_or_None}}. The two SHA-256
pins cover the entire original receipt and the reviewed inputs for that claim.
The callback independently derives current inputs, withholding the decision
on revocation. Never infer an approval from a current observation.
"""

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from hashlib import sha256

SCOPES = {
    "D27": "offline-qualification",
    "morgan-canceled-issue-readback": "original-cancellation",
    "morgan-29-inert-correspondence": "inert-correspondence",
    "morgan-ordinary-read-only": "ordinary-read-only",
}

_FIELDS = {"receipt_sha256", "fingerprint", "owner", "reference", "reviewed_at", "expires_at"}
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_HEX = re.compile(r"[0-9a-f]{64}")


def instant(value: object) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Expected an evidence timestamp")
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        raise ValueError("Evidence timestamp has no time zone")
    return timestamp.astimezone(UTC)


def identifier(value: object) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("Invalid acceptance evidence identity")
    return value


def receipt_sha256(row: Mapping) -> str:
    encoded = json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return sha256(encoded).hexdigest()


def snapshot(callback, target):
    """An unavailable owner source must not silently select legacy behavior."""
    try:
        decisions = callback(dict(target))
        if isinstance(decisions, Mapping):
            return {key: decisions.get(key) for key in SCOPES}
    except (OSError, LookupError, RuntimeError, ValueError, TypeError, OverflowError):
        pass
    return {}


def _invalid(cause):
    return {"state": "invalidated", "cause": cause}


def assess(row, observed, now, entry):
    """Return only bounded causes and owner references, never input material."""
    if not isinstance(entry, Mapping) or entry.keys() != {"decision", "current"}:
        return _invalid("decision_unavailable")
    decision = entry["decision"]
    if not isinstance(decision, Mapping) or decision.keys() != _FIELDS:
        return _invalid("decision_invalid")
    try:
        reviewed = instant(decision["reviewed_at"])
        expiry = instant(decision["expires_at"])
        owner = identifier(decision["owner"])
        reference = identifier(decision["reference"])
        if not observed <= reviewed <= now < expiry:
            return _invalid("decision_out_of_date")
        if decision["receipt_sha256"] != receipt_sha256(row):
            return _invalid("receipt_changed")
        if not _HEX.fullmatch(decision["fingerprint"]):
            return _invalid("decision_invalid")
    except (ValueError, OverflowError, TypeError, RecursionError):
        return _invalid("decision_invalid")
    current = entry["current"]
    if not isinstance(current, str) or not _HEX.fullmatch(current):
        return _invalid("inputs_unavailable")
    if current != decision["fingerprint"]:
        return _invalid("inputs_changed")
    return {"reuse": {
        "scope": SCOPES[row["criterion"]], "original_deployment": row["deployment"],
        "owner": owner, "reference": reference,
        "reviewed_at": reviewed.isoformat(), "expires_at": expiry.isoformat(),
    }}
