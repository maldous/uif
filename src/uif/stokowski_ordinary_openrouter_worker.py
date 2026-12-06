"""Protected, credential-mounted ordinary OpenRouter read-only worker."""

from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import quote

from .native_model_adapter import Unavailable, UnconfirmedTurn
from .openrouter_catalogue import _endpoints
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer, _zero_endpoint, endpoint_identity
from .stokowski_trial_hosted_worker import _assessment_format
from .stokowski_trial_openrouter_readback import KEY_SHA256, _get, _read_generation


def _key(credential_epoch_sha256=None):
    """Read only the credential explicitly bound to this invocation.

    The legacy default remains for the historical author receipt reader.  The
    hosted ordinary receiver supplies its enrolled credential epoch explicitly;
    it must never silently inherit the retired trial pin.
    """
    try:
        credential_epoch_sha256 = KEY_SHA256 if credential_epoch_sha256 is None else credential_epoch_sha256
        if not isinstance(credential_epoch_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", credential_epoch_sha256):
            return None
        if os.geteuid() != 883:
            return None
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "openrouter-api-key"
        with path.open("rb") as stream:
            key = stream.read(513)
        if 0 < len(key) <= 512 and sha256(key).hexdigest() == credential_epoch_sha256:
            return key
    except (KeyError, OSError):
        pass
    return None


def ordinary_account(offer, *, key=None, account_sha256=None, credential_epoch_sha256=None):
    """Read the shared account and selected endpoint using the same mounted key."""
    credential_epoch_sha256 = KEY_SHA256 if credential_epoch_sha256 is None else credential_epoch_sha256
    key = _key(credential_epoch_sha256) if key is None else key
    now = time.time()
    if (type(offer) is not ExactOpenRouterOffer or type(key) is not bytes
            or sha256(key).hexdigest() != credential_epoch_sha256 or not offer.current(now)
            or account_sha256 is not None and (not isinstance(account_sha256, str)
                                                or not re.fullmatch(r"[0-9a-f]{64}", account_sha256))):
        return None
    try:
        account = _get("/api/v1/key", key)
        listed = _get("/api/v1/models/" + quote(offer.model, safe="/") + "/endpoints", key)
        endpoints = _endpoints({"data": listed}, offer.catalogue_id or offer.model)
        rows = [row for row in endpoints["records"] if row["tag"] == offer.provider_slug]
        if endpoints["state"] != "observed" or len(rows) != 1:
            return None
        row = rows[0]
        version = row["versioned_model_id"] or row["model_id"]
        required = {"assess": {"structured_outputs"}, "review": {"response_format", "structured_outputs"}, "author": {"tools"}}[offer.role]
        if (
            (endpoint_identity(row, model=offer.model), row["provider_name"]) != (offer.endpoint_id, offer.upstream)
            or not isinstance(version, str) or version.removesuffix(":free") != offer.canonical
            or not _zero_endpoint(row) or row["deprecated"] or row["expiration_date"]
            or not required.intersection(row["supported_parameters"] or ())
            or type(account["limit"]) not in (int, float) or account["limit"] != 0
            or account.get("include_byok_in_limit") is not True
        ):
            return None
        remaining = account["free_model_daily_requests"]["remaining"]
        if type(remaining) is not int or remaining < 0:
            return None
        return {
            "model": offer.model, "canonical": offer.canonical, "endpoint_id": offer.endpoint_id,
            "provider_slug": offer.provider_slug, "upstream": offer.upstream, "role": offer.role,
            "same_key": True, "credential_epoch_sha256": credential_epoch_sha256,
            "zero_cap": True, "remaining": remaining, "observed_at": now,
            "expires_at": min(offer.expires_at, now + 90),
            **({"account_sha256": account_sha256} if account_sha256 is not None else {}),
        }
    except (ValueError, OSError, KeyError, TypeError):
        return None


def verified_ordinary_generation(offer, response, generation):
    if type(offer) is not ExactOpenRouterOffer or type(response) is not dict or type(generation) is not dict:
        return False
    identifier = response.get("id")
    usage = response.get("usage")
    exact = {offer.model, offer.canonical}
    response_models = exact | ({offer.catalogue_id} if offer.catalogue_id is not None else set())
    if not isinstance(identifier, str) or not re.fullmatch(r"gen-[A-Za-z0-9-]{1,140}", identifier):
        return False
    return (
        response.get("model") in response_models and generation.get("model") in exact
        and response.get("provider") == generation.get("provider_name") == offer.upstream
        and generation.get("id") == identifier
        and type(usage) is dict and type(usage.get("cost")) in (int, float) and usage["cost"] == 0
        and type(generation.get("total_cost")) in (int, float) and generation["total_cost"] == 0
    )


def _ordinary_account_identity(*, key, account_sha256, credential_epoch_sha256):
    """Recheck the mounted credential and no-overage account without an offer.

    This permits reconciliation of a retained original after its short-lived
    catalogue offer expires.  It deliberately performs no completion POST and
    cannot establish a new offer.
    """
    if (
        type(key) is not bytes or sha256(key).hexdigest() != credential_epoch_sha256
        or not isinstance(account_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", account_sha256)
    ):
        return None
    try:
        account = _get("/api/v1/key", key)
        if (
            type(account.get("limit")) not in (int, float) or account["limit"] != 0
            or account.get("include_byok_in_limit") is not True
        ):
            return None
        return {
            "account_sha256": account_sha256,
            "credential_epoch_sha256": credential_epoch_sha256,
            "same_key": True,
            "zero_cap": True,
            "observed_at": time.time(),
        }
    except (ValueError, OSError, KeyError, TypeError):
        return None


def run_ordinary_readonly(offer, prompt, *, retain=None, original_response=None,
                          account_sha256=None, credential_epoch_sha256=None, assert_current=None,
                          authorize_send=None):
    credential_epoch_sha256 = KEY_SHA256 if credential_epoch_sha256 is None else credential_epoch_sha256
    key = _key(credential_epoch_sha256)
    if key is None or type(offer) is not ExactOpenRouterOffer or offer.role not in {"assess", "review"}:
        raise Unavailable("Ordinary protected route has no enrolled credential")
    if original_response is None:
        account = ordinary_account(
            offer, key=key, account_sha256=account_sha256,
            credential_epoch_sha256=credential_epoch_sha256,
        )
        if (
            type(prompt) is not str or not prompt.strip() or len(prompt.encode()) > 262144
            or not account or account["remaining"] <= 0 or not offer.current(time.time())
        ):
            raise Unavailable("Ordinary free endpoint is unavailable")
        if assert_current is not None and (not callable(assert_current) or assert_current() is not True):
            raise Unavailable("Ordinary hosted route lost its current fence before send")
        # The receiver may require a same-connection Core-task challenge after
        # the potentially blocking account/catalogue reads.  Refusal is still
        # before POST and is therefore a proved no-send outcome.
        if authorize_send is not None and (not callable(authorize_send) or authorize_send() is not True):
            raise Unavailable("Ordinary hosted route lacks current send authorization")
        # The current Core task may spend enough time proving the same
        # original to cross the short offer TTL.  Recheck immediately before
        # dispatch; an expired offer is a proved no-send result even after an
        # ACK was attempted (the caller retains that original conservatively).
        if not offer.current(time.time()):
            raise Unavailable("Ordinary free endpoint expired before send")
        payload = {
            "model": offer.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 8192 if offer.role == "assess" else 4096,
            "provider": {"only": [offer.provider_slug], "allow_fallbacks": False,
                         "require_parameters": True,
                         "max_price": {"prompt": 0, "completion": 0, "request": 0}},
            "response_format": _assessment_format() if offer.role == "assess" else {"type": "json_object"},
        }
        connection = HTTPSConnection("openrouter.ai", timeout=90)
        try:
            connection.request("POST", "/api/v1/chat/completions", body=json.dumps(payload), headers={
                "Authorization": "Bearer " + key.decode("ascii"), "Content-Type": "application/json",
            })
            reply = connection.getresponse()
            body = reply.read(262145)
            if reply.status != 200 or len(body) > 262144:
                raise UnconfirmedTurn("hosted-http-unconfirmed")
            response = json.loads(body)
            if type(response) is not dict:
                raise UnconfirmedTurn("hosted-response-shape")
            if not callable(retain):
                raise UnconfirmedTurn("hosted-capture-failed")
            retain(response)
            if assert_current is not None and assert_current() is not True:
                raise UnconfirmedTurn("Ordinary hosted original lost its current fence")
        except (OSError, ValueError):
            raise UnconfirmedTurn("hosted-response-unconfirmed") from None
        finally:
            connection.close()
    else:
        response = original_response
        if account_sha256 is not None and _ordinary_account_identity(
            key=key, account_sha256=account_sha256,
            credential_epoch_sha256=credential_epoch_sha256,
        ) is None:
            raise UnconfirmedTurn("hosted-account-unconfirmed")
    generation = _read_generation(
        response, key, lambda completion, receipt: verified_ordinary_generation(offer, completion, receipt),
        credential_epoch_sha256=credential_epoch_sha256,
    )
    if generation is None:
        raise UnconfirmedTurn("hosted-generation-unconfirmed")
    return response, generation
