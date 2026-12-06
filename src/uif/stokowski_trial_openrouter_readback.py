"""Fixed read-only account and endpoint observation for the UIF-1374 author."""

from decimal import Decimal
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import time

MODEL = "baidu/ernie-5.5-flash-preview:free"
KEY_SHA256 = "925de0af3e40294ddb7b19777e0693cc33af7fcf7b26c5ab9e99eb672a5f255c"


class MetadataStatus(ValueError):
    def __init__(self, status):
        super().__init__("OpenRouter metadata unavailable")
        self.status = status


def _get(path, key):
    client = HTTPSConnection("openrouter.ai", timeout=6)
    try:
        client.request("GET", path, headers={
            "Authorization": "Bearer " + key.decode("ascii"), "Cache-Control": "no-store",
        })
        response = client.getresponse()
        raw = response.read(131073)
        if response.status != 200:
            raise MetadataStatus(response.status)
        if len(raw) > 131072:
            raise ValueError("OpenRouter metadata unavailable")
        return json.loads(raw)["data"]
    finally:
        client.close()


def observe(*, model=MODEL, provider="Baidu"):
    """Run only in the credential-mounted, isolated worker."""
    observed = int(time.time())
    try:
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "openrouter-api-key"
        with path.open("rb") as stream:
            key = stream.read(513)
        if not 0 < len(key) <= 512 or sha256(key).hexdigest() != KEY_SHA256:
            return None
        account = _get("/api/v1/key", key)
        from urllib.parse import quote

        offer = _get("/api/v1/models/" + quote(model, safe="/") + "/endpoints", key)
        endpoints = [row for row in offer["endpoints"] if row.get("provider_name") == provider]
        if len(endpoints) != 1 or offer.get("id") != model:
            return None
        prices = endpoints[0]["pricing"]
        remaining = account["free_model_daily_requests"]["remaining"]
        return {
            "model": model, "observed_at": observed,
            "same_key": True,
            "zero_cap": type(account.get("limit")) in (int, float) and account["limit"] == 0,
            "byok_in_cap": account.get("include_byok_in_limit") is True,
            "headroom": type(remaining) is int and remaining > 0,
            "prompt_zero": Decimal(str(prices["prompt"])) == 0,
            "completion_zero": Decimal(str(prices["completion"])) == 0,
            "request_price": ("unreported" if "request" not in prices else
                              "zero" if Decimal(str(prices["request"])) == 0 else "nonzero"),
        }
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError):
        return None


def eligible(row, now, *, model=MODEL):
    return (
        type(row) is dict and row.get("model") == model
        and type(row.get("observed_at")) is int and 0 <= now - row["observed_at"] < 90
        and all(row.get(field) is True for field in (
            "same_key", "zero_cap", "byok_in_cap", "headroom", "prompt_zero", "completion_zero",
        ))
        and row.get("request_price") in ("zero", "unreported")
    )


EXACT_MODEL = "baidu/ernie-5.5-flash-preview-20261110:free"
REVIEW_MODEL = "nvidia/nemotron-3.5-super-vl:free"
EXACT_REVIEW_MODEL = "nvidia/nemotron-3.5-super-vl-20261015:free"


def verified_ernie_generation(response, generation):
    """Accept the public alias only when the same receipt proves the dated model."""
    return _verified_generation(response, generation, MODEL, EXACT_MODEL, "Baidu")


def verified_reviewer_generation(response, generation):
    return _verified_generation(response, generation, REVIEW_MODEL, EXACT_REVIEW_MODEL, "Nvidia")


def _verified_generation(response, generation, alias, exact, provider):
    import re

    if type(response) is not dict or type(generation) is not dict:
        return False
    identifier = response.get("id")
    usage = response.get("usage")
    if not isinstance(identifier, str) or not re.fullmatch(r"gen-[A-Za-z0-9-]{1,140}", identifier):
        return False
    if type(usage) is not dict:
        return False
    cost, total = usage.get("cost"), generation.get("total_cost")
    return (
        response.get("model") in (alias, exact)
        and response.get("provider") == provider
        and generation.get("id") == identifier
        and generation.get("model") == exact
        and generation.get("provider_name") == provider
        and type(cost) in (int, float) and cost == 0
        and type(total) in (int, float) and total == 0
    )


def read_ernie_generation(response, key):
    """Read only the original generation using the same protected identity."""
    return _read_generation(response, key, verified_ernie_generation)


def read_reviewer_generation(response, key):
    return _read_generation(response, key, verified_reviewer_generation)


def _read_generation(response, key, verify, *, credential_epoch_sha256=None):
    """Read a generation using the bound credential epoch.

    Historical trial callers retain the pinned default.  Ordinary enrolled
    routes pass their authenticated epoch explicitly while preserving this
    same bounded GET-only reconciliation and no-resend behavior.
    """
    import re
    from urllib.parse import quote

    credential_epoch_sha256 = KEY_SHA256 if credential_epoch_sha256 is None else credential_epoch_sha256
    identifier = response.get("id") if type(response) is dict else None
    if (
        not isinstance(identifier, str) or not re.fullmatch(r"gen-[A-Za-z0-9-]{1,140}", identifier)
        or type(key) is not bytes or not 0 < len(key) <= 512
        or not isinstance(credential_epoch_sha256, str)
        or sha256(key).hexdigest() != credential_epoch_sha256
    ):
        return None
    path = "/api/v1/generation?id=" + quote(identifier, safe="")
    try:
        try:
            generation = _get(path, key)
        except MetadataStatus as exc:
            if exc.status != 404:
                return None
            # Generation indexing can lag behind the completion response.
            # Repeat only this exact metadata GET, never the model request.
            time.sleep(2)
            generation = _get(path, key)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not verify(response, generation):
        return None
    return {field: generation[field] for field in ("id", "model", "provider_name", "total_cost")}
