"""Exact ordinary OpenRouter offers projected from the existing refresh."""

from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite
import re

_FREE = re.compile(r"[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*:free")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,190}")
_SHA = re.compile(r"[0-9a-f]{64}")
_REQUIREMENTS = {"assess": "structured_outputs", "review": "response_format", "author": "tools"}


def exact_free_model(model):
    if not isinstance(model, str) or not _FREE.fullmatch(model):
        return False
    author, name = model.removesuffix(":free").split("/")
    return author != "openrouter" and not re.search(r"(?:^|[-_.])(latest|default|auto)(?:$|[-_.])", name)


@dataclass(frozen=True)
class ExactOpenRouterOffer:
    model: str
    canonical: str
    upstream: str
    provider_slug: str
    endpoint_id: str
    role: str
    fingerprint: str
    observed_at: float
    expires_at: float
    catalogue_id: str | None = None

    def __post_init__(self):
        if (
            not exact_free_model(self.model) or self.canonical != self.model.removesuffix(":free")
            or (self.catalogue_id is not None and not exact_free_model(self.catalogue_id))
            or self.role not in _REQUIREMENTS
            or not isinstance(self.upstream, str) or not 0 < len(self.upstream) <= 128
            or not self.upstream.isprintable()
            or not all(isinstance(v, str) and _TOKEN.fullmatch(v) for v in (self.provider_slug, self.endpoint_id))
            or not isinstance(self.fingerprint, str) or not _SHA.fullmatch(self.fingerprint)
            or not all(type(t) in (int, float) and isfinite(t) for t in (self.observed_at, self.expires_at))
            or not 0 <= self.observed_at < self.expires_at <= self.observed_at + 90
        ):
            raise ValueError("Ordinary OpenRouter offer lacks exact endpoint identity")

    def current(self, now):
        return self.observed_at <= now < self.expires_at


def endpoint_identity(endpoint, *, model):
    """Use OpenRouter's ID or a fingerprint of its exact dated endpoint tuple."""
    return endpoint.get("id") or sha256(json.dumps([
        model, endpoint.get("provider_name"), endpoint.get("tag"),
    ], separators=(",", ":")).encode()).hexdigest()


def _zero_endpoint(endpoint):
    fields = endpoint.get("pricing", {}).get("fields", {})
    return (
        all(fields.get(key, {}).get("state") == "zero" for key in ("prompt", "completion"))
        and all(row.get("state") == "zero" or (key == "request" and row.get("state") == "missing")
                for key, row in fields.items())
    )


def exact_openrouter_offers(snapshot, *, role, now):
    """Use only fresh exact offers, without enrolling a sender from catalogue data."""
    if role not in _REQUIREMENTS or snapshot.get("aggregate_state") not in {"observed", "partial"}:
        return ()
    observed = snapshot.get("aggregate_observed_at")
    valid_until = snapshot.get("aggregate_valid_until")
    if not all(type(t) in (int, float) for t in (observed, valid_until)) or not 0 <= observed <= now < valid_until:
        return ()
    offers = {}
    for model, record in snapshot.get("records", {}).items():
        canonical = record.get("canonical_slug")
        if (
            not exact_free_model(model) or not isinstance(canonical, str)
            or not exact_free_model(canonical.removesuffix(":free") + ":free")
            or record.get("alias_target") or not record.get("advertised") or record.get("exclusion")
            or record.get("deprecated") or record.get("expiration_date")
            or "text" not in (record.get("input_modalities") or ())
            or "text" not in (record.get("output_modalities") or ())
        ):
            continue
        evidence = record.get("endpoint_evidence", {})
        endpoints = record.get("endpoints", {})
        seen = evidence.get("observed_at")
        endpoint_until = record.get("endpoint_valid_until")
        if (
            evidence.get("state") != "observed" or endpoints.get("state") != "observed"
            or endpoints.get("model_id") != model
            or not all(type(t) in (int, float) for t in (seen, endpoint_until))
            or not 0 <= seen <= now < endpoint_until
        ):
            continue
        exact_model = canonical.removesuffix(":free") + ":free"
        for endpoint in endpoints.get("records", ()):
            version = endpoint.get("versioned_model_id") or endpoint.get("model_id")
            parameters = endpoint.get("supported_parameters") or ()
            if (
                not isinstance(version, str)
                or version.removesuffix(":free") != canonical.removesuffix(":free")
                or endpoint.get("deprecated") or endpoint.get("expiration_date")
                or not _zero_endpoint(endpoint)
                or not (_REQUIREMENTS[role] in parameters
                        or role == "review" and "structured_outputs" in parameters)
            ):
                continue
            try:
                offer = ExactOpenRouterOffer(
                    exact_model, exact_model.removesuffix(":free"), endpoint["provider_name"], endpoint["tag"],
                    endpoint_identity(endpoint, model=exact_model), role, record["fingerprint"], now,
                    min(now + 90, valid_until, endpoint_until), model,
                )
            except (TypeError, KeyError, ValueError):
                continue
            offers.setdefault((offer.canonical, offer.provider_slug, offer.endpoint_id), offer)
    return tuple(offers[key] for key in sorted(offers))
