"""Protected per-account model bounds for the existing Workers Free ledger."""

import json
import os
import re
import stat

from .stokowski_cloudflare.client import MAX_OUTPUT_TOKENS, MODEL_RESERVATIONS

SCHEMA = "uif.workers-free-assess.model-bounds/1"
MODEL_ID = re.compile(r"@cf/[a-z0-9][a-z0-9._/-]{1,180}")
DIGEST = re.compile(r"[a-f0-9]{64}")
MAX_MODELS = 24
_MAX_POLICY = 16384


def model_bounds(path, *, account, epoch, policy, daily_max):
    """Read an optional owner-enrolled complete set; absence preserves incumbents.

    The root-protected file is the qualification authority, not a public
    catalogue. Each row retains a reference to verified model/rate evidence and
    must cover the whole input window and existing output cap conservatively.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return dict(MODEL_RESERVATIONS)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                or not 0 < info.st_size <= _MAX_POLICY):
            raise ValueError("unprotected Workers Assess model bounds")
        raw = file.read(_MAX_POLICY + 1)
    if len(raw) > _MAX_POLICY:
        raise ValueError("Workers Assess model bounds too large")

    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate model policy field")
        return value

    value = json.loads(raw, object_pairs_hook=unique)
    if (type(value) is not dict or set(value) != {"schema", "account", "epoch", "policy", "models"}
            or (value["schema"], value["account"], value["epoch"], value["policy"])
            != (SCHEMA, account, epoch, policy) or type(value["models"]) is not list
            or len(value["models"]) > MAX_MODELS):
        raise ValueError("Workers Assess model bounds do not match the enrolled account")
    result = {}
    for row in value["models"]:
        if (type(row) is not dict or set(row) != {
                "model", "capability", "verified_rates_sha256", "input_window",
                "input_millineurons", "output_millineurons"}
                or type(row["model"]) is not str or not MODEL_ID.fullmatch(row["model"])
                or any(part in {"", ".", ".."} for part in row["model"].split("/"))
                or row["model"] in result or row["capability"] != "assess-chat"
                or type(row["verified_rates_sha256"]) is not str
                or not DIGEST.fullmatch(row["verified_rates_sha256"])
                or any(type(row[key]) is not int or row[key] < 1 for key in (
                    "input_window", "input_millineurons", "output_millineurons"))):
            raise ValueError("unqualified Workers Assess model assignment")
        amount = row["input_window"] * row["input_millineurons"] + MAX_OUTPUT_TOKENS * row["output_millineurons"]
        if not MODEL_RESERVATIONS.get(row["model"], 1) <= amount < daily_max:
            raise ValueError("Workers Assess request bound is unsafe")
        result[row["model"]] = amount
    return result
