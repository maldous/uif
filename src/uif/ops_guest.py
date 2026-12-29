"""Prepare a static, short-lived guest observation from approved counters only."""

from base64 import b64encode, b64decode
from datetime import UTC, datetime
import json
import time

MAX_BYTES = 2048
TTL = 300


def _check(data, now):
    if set(data) != {
        "version",
        "at",
        "expires",
        "projects",
        "active",
        "completed",
        "days",
    }:
        raise ValueError("Unknown guest fields")
    if type(data["version"]) is not int or data["version"] != 1:
        raise ValueError("Unknown guest format")
    if type(data["days"]) is not list or len(data["days"]) != 7:
        raise ValueError("Seven daily observations required")
    for value in [data["projects"], data["active"], data["completed"], *data["days"]]:
        if type(value) is not int or not 0 <= value <= 10**7:
            raise ValueError("Expected a bounded count")
    at = datetime.fromisoformat(data["at"])
    if (
        at.tzinfo is None
        or type(data["expires"]) is not int
        or not (at.timestamp() <= now < data["expires"] <= at.timestamp() + TTL)
    ):
        raise ValueError("Expired or invalid guest observation")


def sign(counts, key, *, approved, at, now=None):
    """Owner-supplied Ed25519 signing key. Never send data or load credentials."""
    if approved is not True or type(at) is not int:
        raise PermissionError(
            "Guest publication requires explicit approval and observation time"
        )
    data = {k: counts[k] for k in ("projects", "active", "completed", "days")}
    data.update(
        version=1, at=datetime.fromtimestamp(at, UTC).isoformat(), expires=at + TTL
    )
    _check(data, time.time() if now is None else now)
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    result = json.dumps(
        dict(
            payload=b64encode(payload).decode(),
            signature=b64encode(key.sign(payload)).decode(),
        )
    ).encode()
    if len(result) > MAX_BYTES:
        raise ValueError("Guest observation too large")
    return result


def verify(packet, public_key, *, now=None):
    if len(packet) > MAX_BYTES:
        raise ValueError("Guest observation too large")
    obj = json.loads(packet)
    if set(obj) != {"payload", "signature"}:
        raise ValueError("Invalid guest packet")
    payload = b64decode(obj["payload"], validate=True)
    public_key.verify(b64decode(obj["signature"], validate=True), payload)
    data = json.loads(payload)
    _check(data, time.time() if now is None else now)
    return data
