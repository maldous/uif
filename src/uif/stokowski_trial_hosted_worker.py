"""Fixed OpenRouter request code for protected, read-only UIF trial workers."""

from hashlib import sha256
from http.client import HTTPSConnection
import json
import logging
import os
from pathlib import Path
import time

from .native_model_adapter import Unavailable, UnconfirmedTurn
from .stokowski_trial_openrouter_readback import (
    EXACT_MODEL, EXACT_REVIEW_MODEL, KEY_SHA256, MODEL, REVIEW_MODEL,
    eligible, observe, read_ernie_generation, read_reviewer_generation,
)


logger = logging.getLogger(__name__)
_READONLY_UID = 883


def _object_schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _assessment_format():
    text = {"type": "string"}
    claim = _object_schema({"claim": text, "evidence": text, "source": text})
    source = _object_schema({"repo": text, "ref": text, "commit": text})
    routing = _object_schema({
        "issue": text, "state": {"const": "assess"}, "run": {"type": "integer"},
        **{name: {"type": "boolean"} for name in (
            "actionable", "ownership_clear", "deferred", "owner_pause", "uncertain_effects",
        )},
        "missing_inputs": {"type": "array", "items": text},
        "continuation": {"enum": ["investigate", "independent-review", None]},
        "working_source": {"anyOf": [source, {"type": "null"}]},
    })
    report = _object_schema({
        "summary": text, "verdict": {"enum": ["approve", "complete", "blocked", "deferred"]},
        "claims": {"type": "array", "items": claim}, "routing": routing,
    })
    return {"type": "json_schema", "json_schema": {"name": "native_assessment", "strict": True, "schema": report}}


def run_readonly(role, prompt, *, retain=None, original_response=None):
    """Perform one hosted request from its credential-mounted process."""
    if os.geteuid() != _READONLY_UID:
        raise Unavailable("Hosted worker has no enrolled read-only identity")
    if role == "review":
        model, exact, upstream = REVIEW_MODEL, EXACT_REVIEW_MODEL, "Nvidia"
        read_generation = read_reviewer_generation
    elif role == "assess":
        model, exact, upstream = MODEL, EXACT_MODEL, "Baidu"
        read_generation = read_ernie_generation
    else:
        raise Unavailable("Hosted worker role or identity is out of scope")
    if type(prompt) is not str or not prompt.strip() or len(prompt.encode()) > 262144:
        raise Unavailable("Hosted worker prompt is out of scope")
    try:
        with (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "openrouter-api-key").open("rb") as stream:
            key = stream.read(513)
    except (KeyError, OSError):
        raise Unavailable("Protected hosted credential is unavailable") from None
    if sha256(key).hexdigest() != KEY_SHA256:
        raise Unavailable("Protected hosted credential is unavailable")

    if original_response is not None:
        generation = read_generation(original_response, key)
        if generation is None:
            raise UnconfirmedTurn("hosted-generation-unconfirmed")
        return original_response, generation
    if not eligible(observe(model=model, provider=upstream), time.time(), model=model):
        raise Unavailable("Protected hosted route is unavailable")

    payload = {
        "model": exact,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 8192 if role == "assess" else 4096,
        "provider": {
            "only": [upstream.lower()],
            "allow_fallbacks": False,
            "require_parameters": True,
            "max_price": {"prompt": 0, "completion": 0, "request": 0},
        },
    }
    if role == "assess":
        payload["response_format"] = _assessment_format()
        payload["reasoning"] = {"enabled": False}
    client = HTTPSConnection("openrouter.ai", timeout=90)
    try:
        client.request("POST", "/api/v1/chat/completions", body=json.dumps(payload), headers={
            "Authorization": "Bearer " + key.decode("ascii"),
            "Content-Type": "application/json",
        })
        reply = client.getresponse()
        raw = reply.read(262145)
        if reply.status != 200 or len(raw) > 262144:
            raise UnconfirmedTurn("hosted-http-unconfirmed")
        response = json.loads(raw)
    except (OSError, ValueError):
        raise UnconfirmedTurn("hosted-response-unconfirmed") from None
    finally:
        client.close()
    if type(response) is not dict:
        raise UnconfirmedTurn("hosted-response-shape")
    if retain is not None:
        try:
            retain(response)
        except (OSError, ValueError):
            raise UnconfirmedTurn("hosted-capture-failed") from None
    generation = read_generation(response, key)
    if generation is None:
        raise UnconfirmedTurn("hosted-generation-unconfirmed")
    choices = response.get("choices")
    finish = choices[0].get("finish_reason") if (
        type(choices) is list and len(choices) == 1 and type(choices[0]) is dict
    ) else None
    logger.info("Hosted trial generation role=%s generation=%s finish=%s cost=0",
                role, generation["id"], finish if finish in ("length", "stop") else "other")
    return response, generation
