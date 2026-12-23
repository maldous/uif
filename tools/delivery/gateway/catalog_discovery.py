"""Offline FreeLLMAPI discovery report. Not a router, admission or quota policy."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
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
# Optional source adapters exist, but are deliberately not account bindings.
DORMANT_CATALOGUE_MECHANISMS = frozenset({"xkiro", "requesty", "groq", "zhipu", "bazaarlink"})
MAX_BYTES = 4 * 1024 * 1024
LIMIT_FIELDS = ("rpm", "rpd", "tpm", "tpd")
SPECIALIST_ARRAYS = {
    "embeddings": "embedding",
    "transcriptionModels": "audio_transcription",
    "videoModels": "video_generation",
    "searchEngines": "search",
    "decisionModels": "decision",
    "specialistTextModels": "specialist_text",
}
# The public monthly snapshot signs these exact arrays, not a runtime route.
# Existing mechanism is only a label match; no provider account ID, bearer,
# live cost/entitlement or admission is inferred here.
CAPABILITY_FIELDS = {
    "embedding": ("family", "dimensions", "maxInputTokens"),
    "audio_transcription": ("maxBytes", "requestStyle", "subtitleFormats"),
    "video_generation": (),
    "search": ("creditsPerQuery", "features"),
    "decision": ("contextWindow",),
    "specialist_text": ("task",),
}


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


def _label(value, *, optional=False):
    if optional and value is None:
        return None
    if (not isinstance(value, str) or (not optional and not value) or len(value) > 4096
            or any(ord(c) < 32 for c in value)):
        raise ValueError("invalid catalogue label")
    return value


def _boolean(value, *, optional=False):
    if optional and value is None:
        return None
    if type(value) is not bool:
        raise ValueError("invalid catalogue capability metadata")
    return value


def _list(document, key):
    rows = document.get(key)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"invalid catalogue array {key}")
    return rows


def _declared_count(document, key, actual):
    declared = document["counts"].get(key)
    if type(declared) is not int or declared != actual:
        raise ValueError("catalogue declared counts disagree")


def _optional_list(value):
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("invalid catalogue label list")
    return [_label(item) for item in value]


def _specialist_fields(row, capability):
    fields = CAPABILITY_FIELDS[capability]
    values = {}
    for key in fields:
        value = row.get(key)
        if key == "dimensions":
            if value is None:
                raise ValueError("embedding dimensions unavailable")
            values[key] = _positive_or_unknown(value)
        elif key in {"maxInputTokens", "maxBytes", "contextWindow"}:
            values[key] = _positive_or_unknown(value)
        elif key in {"family", "task"}:
            values[key] = _label(value)
        elif key == "requestStyle":
            values[key] = _label(value, optional=True)
        elif key == "subtitleFormats":
            values[key] = _optional_list(value)
        elif key == "creditsPerQuery":
            if value is not None and (type(value) not in {int, float} or
                                      (type(value) is float and not math.isfinite(value)) or value < 0):
                raise ValueError("invalid search credit claim")
            values[key] = value
        elif key == "features":
            if not isinstance(value, dict) or not all(
                    isinstance(k, str) and type(v) is bool for k, v in value.items()):
                raise ValueError("invalid search feature claims")
            values[key] = {_label(k): v for k, v in value.items()}
    return values


def _identity_record(platform, model, source_array, capability, row):
    return {"platform": platform, "model": model, "source_array": source_array,
            "capability": capability, "enabled_claim": _boolean(row["enabled"]),
            "display_name": _label(row.get("displayName"), optional=True),
            "premium_since_claim": _label(row.get("premiumSince"), optional=True),
            "catalogue_mechanism_match": platform in EXISTING_CATALOGUE_MECHANISMS,
            "mechanism_source_status": ("existing_label" if platform in EXISTING_CATALOGUE_MECHANISMS
                                        else "dormant_source" if platform in DORMANT_CATALOGUE_MECHANISMS
                                        else "unmapped_label")}


def _specialists(document, platforms):
    all_rows = []
    counts = {}
    for source_array, capability in SPECIALIST_ARRAYS.items():
        seen = set()
        rows = _list(document, source_array)
        for row in rows:
            platform = row["platform"]
            if not isinstance(platform, str):
                raise ValueError("invalid catalogue platform")
            field = "engineId" if capability == "search" else "modelId"
            model = _model_id(row[field])
            identity = platform, model
            if not isinstance(platform, str) or platform not in platforms or identity in seen:
                raise ValueError("unrecognized or duplicate specialist identity")
            seen.add(identity)
            result = _identity_record(platform, model, source_array, capability, row)
            result.update({"quota_label_claim": _label(row.get("quotaLabel")),
                           "specialist_fields": _specialist_fields(row, capability)})
            # No tool flag is asserted by these arrays, even if a model's
            # identity also appears separately under text/tool entries.
            all_rows.append(result)
        _declared_count(document, source_array, len(rows))
        enabled_key = "enabled" + source_array[0].upper() + source_array[1:]
        enabled = sum(row["enabled"] is True for row in rows)
        if enabled_key in document["counts"]:
            _declared_count(document, enabled_key, enabled)
        counts[source_array] = {"rows": len(rows), "enabled_claims": enabled}
    return sorted(all_rows, key=lambda r: (r["source_array"], r["platform"], r["model"])), counts


def normalize(document, observed=()):
    try:
        return _normalize(document, observed)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed catalogue metadata") from exc


def _normalize(document, observed=()):
    if (not isinstance(document, dict) or document.get("tier") != "monthly"
            or not isinstance(document.get("version"), str)
            or not isinstance(document.get("generatedAt"), str)
            or not isinstance(document.get("counts"), dict)
            or not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}(?:\.[A-Za-z0-9._-]+)?", document["version"])):
        raise ValueError("not the public monthly catalogue shape")
    generated = datetime.fromisoformat(document["generatedAt"].replace("Z", "+00:00"))
    if generated.tzinfo is None:
        raise ValueError("catalogue generation time lacks timezone")
    platforms = set()
    for row in _list(document, "platforms"):
        platform = row["id"]
        if not isinstance(platform, str) or not re.fullmatch(r"[a-z0-9_-]+", platform) or platform in platforms:
            raise ValueError("invalid or duplicate catalogue platform")
        platforms.add(platform)
    counts, seen, tools, main_rows = Counter(), set(), [], []
    for row in _list(document, "models"):
        platform, model = row["platform"], _model_id(row["modelId"])
        identity = (platform, model)
        if not isinstance(platform, str) or platform not in platforms or identity in seen:
            raise ValueError("unrecognized or duplicate catalogue model")
        seen.add(identity)
        modality = row.get("modality", "text")
        if modality not in {"text", "image", "audio"}:
            raise ValueError("unrecognized catalogue modality")
        enabled = _boolean(row["enabled"])
        tool_flag = _boolean(row.get("supportsTools"), optional=True)
        limits = row["limits"]
        if not isinstance(limits, dict):
            raise ValueError("invalid catalogue limits")
        capability = "agent_text_claim" if modality == "text" and tool_flag is True else (
            "text" if modality == "text" else modality)
        result = _identity_record(platform, model, "models", capability, row)
        result.update({"modality": modality, "tool_claim": tool_flag,
                       "vision_claim": _boolean(row.get("supportsVision"), optional=True),
                       "context_claim": _positive_or_unknown(row["contextWindow"]),
                       "limit_claims": {key: _positive_or_unknown(limits[key]) for key in LIMIT_FIELDS},
                       "monthly_budget_label_claim": _label(row.get("monthlyTokenBudget"), optional=True),
                       "request_style_claim": _label(row.get("requestStyle"), optional=True),
                       "media_note_claim": _label(row.get("mediaNote"), optional=True)})
        main_rows.append(result)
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
    _declared_count(document, "platforms", len(platforms))
    _declared_count(document, "models", len(seen))
    if "enabledModels" in document["counts"]:
        _declared_count(document, "enabledModels", sum(r["enabled_claim"] for r in main_rows))
    specialist_rows, specialist_counts = _specialists(document, platforms)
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
        "non_tool_text_count": counts["text"] - sum(r["modality"] == "text"
                                                     and r["tool_claim"] is True for r in main_rows),
        "model_catalogue": sorted(main_rows, key=lambda r: (r["platform"], r["model"])),
        "specialist_catalogue": specialist_rows,
        "specialist_counts": specialist_counts,
        "specialist_entry_count": len(specialist_rows),
        "catalogue_mechanism_labels": sorted(EXISTING_CATALOGUE_MECHANISMS & platforms),
        "dormant_source_mechanism_labels": sorted(DORMANT_CATALOGUE_MECHANISMS & platforms),
        "account_mapping_note": "Mechanism label matches are not account identity or qualification; observations remain separate and capability-unbound.",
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
