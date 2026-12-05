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


def run_readonly(role, prompt):
    """Perform one hosted request from its credential-mounted process."""
    if os.geteuid() != 883:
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
    if sha256(key).hexdigest() != KEY_SHA256 or not eligible(
        observe(model=model, provider=upstream), time.time(), model=model,
    ):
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
    client = HTTPSConnection("openrouter.ai", timeout=90)
    try:
        client.request("POST", "/api/v1/chat/completions", body=json.dumps(payload), headers={
            "Authorization": "Bearer " + key.decode("ascii"),
            "Content-Type": "application/json",
        })
        reply = client.getresponse()
        raw = reply.read(262145)
        if reply.status != 200 or len(raw) > 262144:
            raise UnconfirmedTurn("Hosted worker completion was not confirmed")
        response = json.loads(raw)
    except (OSError, ValueError):
        raise UnconfirmedTurn("Hosted worker completion was not confirmed") from None
    finally:
        client.close()
    generation = read_generation(response, key)
    if generation is None:
        raise UnconfirmedTurn("Hosted worker generation was not confirmed")
    choices = response.get("choices")
    finish = choices[0].get("finish_reason") if (
        type(choices) is list and len(choices) == 1 and type(choices[0]) is dict
    ) else None
    logger.info("Hosted trial generation role=%s generation=%s finish=%s cost=0",
                role, generation["id"], finish if finish in ("length", "stop") else "other")
    return response, generation
