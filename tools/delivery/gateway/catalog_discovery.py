"""Offline FreeLLMAPI discovery report. Not a router, admission or quota policy."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_pem_public_key

# Pinned upstream public key, exact source:
# https://github.com/tashfeenahmed/freellmapi/blob/5f5ff789f5bb5ddcf6eeff25bf107a8572cefd65/server/src/services/catalog-sync.ts
PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAq9yv4+3EeyMHKsfVYBhkcz1lYgIXSUeHNnN6tNgYX3k=
-----END PUBLIC KEY-----
"""
# These are provider *catalogue labels*, not additional account authorization.
# Existing subscription and direct OpenAI are distinct native mechanisms and
# have no matching platform in this snapshot.
EXISTING_CATALOGUE_MECHANISMS = frozenset({"openrouter", "cloudflare"})
MAX_BYTES = 4 * 1024 * 1024
LIMIT_FIELDS = ("rpm", "rpd", "tpm", "tpd")


def _unique_pairs(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("duplicate catalogue JSON field")
        values[key] = value
    return values


def _reject_constant(_):
    raise ValueError("non-JSON number")


def verify_document(raw: bytes, signature: bytes, public_key: bytes = PUBLIC_KEY):
    if not 0 < len(raw) <= MAX_BYTES or len(signature) != 64:
        raise ValueError("invalid catalogue evidence size")
    try:
        load_pem_public_key(public_key).verify(signature, raw)
    except InvalidSignature as exc:
        raise ValueError("catalogue signature verification failed") from exc
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
                      parse_constant=_reject_constant)


def _positive_or_unknown(value):
    if value is not None and (type(value) is not int or value <= 0):
        raise ValueError("invalid numeric catalogue metadata")
    return value


def _model_id(value):
    if not isinstance(value, str) or not value or len(value) > 512 or any(ord(c) < 32 for c in value):
        raise ValueError("invalid catalogue model identifier")
    return value


def normalize(document, observed=()):
    if (not isinstance(document, dict) or document.get("tier") != "monthly"
            or not isinstance(document.get("version"), str)
            or not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}(?:\.[A-Za-z0-9._-]+)?", document["version"])):
        raise ValueError("not the public monthly catalogue shape")
    generated = datetime.fromisoformat(document["generatedAt"].replace("Z", "+00:00"))
    if generated.tzinfo is None:
        raise ValueError("catalogue generation time lacks timezone")
    platforms = set()
    for row in document["platforms"]:
        platform = row["id"]
        if not isinstance(platform, str) or not re.fullmatch(r"[a-z0-9_-]+", platform) or platform in platforms:
            raise ValueError("invalid or duplicate catalogue platform")
        platforms.add(platform)
    counts, seen, tools = Counter(), set(), []
    for row in document["models"]:
        platform, model = row["platform"], _model_id(row["modelId"])
        identity = (platform, model)
        if platform not in platforms or identity in seen:
            raise ValueError("unrecognized or duplicate catalogue model")
        seen.add(identity)
        modality = row.get("modality", "text")
        if modality not in {"text", "image", "audio"}:
            raise ValueError("unrecognized catalogue modality")
        enabled = row["enabled"]
        tool_flag = row.get("supportsTools")
        if type(enabled) is not bool or (tool_flag is not None and type(tool_flag) is not bool):
            raise ValueError("invalid catalogue capability metadata")
        counts[modality] += 1
        if modality != "text":
            continue
        counts["text_enabled"] += int(enabled)
        if not enabled or tool_flag is not True:
            continue
        limits = row["limits"]
        tools.append({"platform": platform, "model": model,
                      "context_claim": _positive_or_unknown(row["contextWindow"]),
                      "limit_claims": {key: _positive_or_unknown(limits[key]) for key in LIMIT_FIELDS},
                      "existing_catalogue_mechanism": platform in EXISTING_CATALOGUE_MECHANISMS})
    if document["counts"]["platforms"] != len(platforms) or document["counts"]["models"] != len(seen):
        raise ValueError("catalogue declared counts disagree")
    # Observations are supplied separately from owner-produced nonsecret exact
    # provider/model qualification records. They do not make a route eligible.
    observations = set(observed)
    tool_identities = {(row["platform"], row["model"]) for row in tools}
    for row in tools:
        row["separately_observed"] = (row["platform"], row["model"]) in observations
    return {
        "version": document["version"],
        "generated_at": generated.isoformat(),
        "tier": "monthly",
        "discovery_only": True,
        "platform_count": len(platforms),
        "model_count": len(seen),
        "modality_counts": dict(sorted(counts.items())),
        "tool_text_count": len(tools),
        "tool_text_platform_count": len({r["platform"] for r in tools}),
        "tool_text_candidates": sorted(tools, key=lambda r: (r["platform"], r["model"])),
        "observed_absent_from_catalogue_tool_claims": sorted(observations - tool_identities),
        "note": "Catalogue claims are not account entitlement, current free cost, qualification or routing authority.",
    }


def read_observations(path):
    with path.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("observation file exceeds report bound")
    data = json.loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    if not isinstance(data, list):
        raise ValueError("expected exact nonsecret observed identities")
    seen = set()
    for row in data:
        if not isinstance(row, dict) or set(row) != {"platform", "model"}:
            raise ValueError("unexpected observation fields")
        platform = row["platform"]
        if not isinstance(platform, str) or not re.fullmatch(r"[a-z0-9_-]+", platform):
            raise ValueError("invalid observed platform")
        seen.add((platform, _model_id(row["model"])))
    return seen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalogue", type=Path, help="retained public signed response bytes")
    parser.add_argument("signature", type=Path, help="retained raw 64-byte signature")
    parser.add_argument("--observed", type=Path, help="separate exact nonsecret provider/model identity observations")
    args = parser.parse_args()
    with args.catalogue.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    with args.signature.open("rb") as file:
        signature = file.read(65)
    report = normalize(verify_document(raw, signature),
                       read_observations(args.observed) if args.observed else ())
    report["catalogue_sha256"] = hashlib.sha256(raw).hexdigest()
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
