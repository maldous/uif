"""Metadata-only projection of the installed OpenCode model catalogue.

The OpenCode server catalogue describes models visible to one local client.  It
does not attest an account, price actually charged, sender configuration,
capacity, or permission to run a turn.  Keep it diagnostic-only until a
separate enrolled sender supplies those facts at the effect boundary.
"""

from collections import Counter
from dataclasses import dataclass
from math import isfinite
import re

from .provider_discovery import MetadataAdapter

_MAX_ROWS = 4096
_MAX_ID = 192
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._:/-]*")
_CLI_ATTACHMENT_TYPES = frozenset(("text", "image", "pdf"))


@dataclass(frozen=True)
class OpenCodeCatalogueModel:
    """One sanitized catalogue row; never a route or availability receipt."""
    provider_id: str
    model_id: str
    state: str
    cost_state: str
    advertised_input: frozenset[str]
    usable_attachments: frozenset[str]

    @property
    def identity(self):
        return f"{self.provider_id}/{self.model_id}"

    @property
    def free(self):
        return self.state == "active" and self.cost_state == "zero"


def _valid_id(value):
    return type(value) is str and 0 < len(value) <= _MAX_ID and _ID.fullmatch(value) is not None


def _cost_state(value):
    """Classify stated catalogue price without treating it as billing proof."""
    if type(value) is not list or not value:
        return "malformed"
    amounts = []
    for tier in value:
        if type(tier) is not dict or set(tier) != {"input", "output", "cache"}:
            return "malformed"
        cache = tier["cache"]
        if type(cache) is not dict or set(cache) != {"read", "write"}:
            return "malformed"
        values = (tier["input"], tier["output"], cache["read"], cache["write"])
        if any(type(amount) not in (int, float)
               or (type(amount) is float and not isfinite(amount))
               or amount < 0 for amount in values):
            return "malformed"
        amounts.extend(values)
    return "zero" if all(amount == 0 for amount in amounts) else "metered"


def _inputs(value):
    if type(value) is not dict or type(value.get("input")) is not list:
        return frozenset()
    return frozenset(item for item in value["input"] if _valid_id(item))


def _state(row):
    if row.get("enabled") is not True:
        return "disabled"
    if row.get("status") != "active":
        return "inactive"
    if row.get("type") != "chat":
        return "unsupported-type"
    return "active"


def normalize_opencode_catalogue(payload):
    """Sanitize v2.3.2 ``opencode api get /api/model`` metadata.

    The parser accepts dynamic provider/model IDs; it maintains no provider or
    model allowlist.  Audio/video may remain advertised for diagnostics but are
    deliberately excluded from usable attachments because the verified CLI
    contract passes only text, image and PDF prompt media.
    """
    rows, _ = _project_catalogue(payload)
    return rows


def _project_catalogue(payload):
    if type(payload) is not dict or set(payload) != {"location", "data"}:
        raise ValueError("malformed OpenCode catalogue envelope")
    rows = payload["data"]
    if type(rows) is not list or len(rows) > _MAX_ROWS:
        raise ValueError("malformed OpenCode catalogue rows")
    result = {}
    duplicates = set()
    quarantine = Counter()
    for row in rows:
        if type(row) is not dict:
            quarantine["malformed-row"] += 1
            continue
        provider_id, model_id = row.get("providerID"), row.get("modelID")
        if not _valid_id(provider_id) or "/" in provider_id or not _valid_id(model_id):
            quarantine["invalid-identity"] += 1
            continue
        identity = (provider_id, model_id)
        if identity in duplicates:
            quarantine["duplicate-identity"] += 1
            continue
        if identity in result:
            # Both rows are ambiguous, even if their advertised fields agree.
            del result[identity]
            duplicates.add(identity)
            quarantine["duplicate-identity"] += 2
            continue
        advertised = _inputs(row.get("capabilities"))
        result[identity] = OpenCodeCatalogueModel(
            provider_id=provider_id,
            model_id=model_id,
            state=_state(row),
            cost_state=_cost_state(row.get("cost")),
            advertised_input=advertised,
            usable_attachments=frozenset({"text"}) | (advertised & _CLI_ATTACHMENT_TYPES),
        )
    return tuple(result[key] for key in sorted(result)), quarantine


def catalogue_diagnostic(payload):
    """Return a compact roster row compatible with MetadataAdapter diagnostics."""
    rows, quarantine = _project_catalogue(payload)
    diagnostic = {
        "provider": "opencode",
        "client": "opencode",
        "metadata_state": "catalogue-partial" if quarantine else "catalogue-observed",
        "account_observation": None,
        "dispatch_hold": "metadata-only-no-account-quota-sender-evidence",
        "models": tuple({
            "identity": row.identity,
            "provider_id": row.provider_id,
            "model_id": row.model_id,
            "state": row.state,
            "cost_state": row.cost_state,
            "advertised_input": tuple(sorted(row.advertised_input)),
            "usable_attachments": tuple(sorted(row.usable_attachments)),
        } for row in rows),
        "free_model_ids": tuple(row.identity for row in rows if row.free),
    }
    if quarantine:
        diagnostic["quarantined_rows"] = sum(quarantine.values())
        diagnostic["quarantine_reasons"] = dict(sorted(quarantine.items()))
    return diagnostic


def opencode_catalogue_adapter(route_id="opencode-catalogue", read=None):
    """Mount an optional local metadata reader without creating a dispatch route."""
    if type(route_id) is not str or not route_id or (read is not None and not callable(read)):
        raise ValueError("invalid OpenCode catalogue metadata adapter")

    def describe(evidence, *, now):
        del now
        return catalogue_diagnostic(evidence)

    return MetadataAdapter(route_id, read, describe)
