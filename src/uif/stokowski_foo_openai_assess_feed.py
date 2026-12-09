"""Run OpenAI's protected Assess owner through the normal dynamic roster.

The installed owner contract still owns no-write proof, exact request, and the
single shared daily budget. This module never calls OpenAI or starts work.
"""
from __future__ import annotations

from hashlib import sha256
from math import isfinite
import re

from .handoff_store import digest
from .provider_discovery import Adapter
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_mounted_assessment_feed import (
    QualifiedAssessmentOwnerRow, mount_dynamic_assessment_owner,
)
from .stokowski_mixed_routing import MixedRoutingRelease
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner

_PROVIDER = "openai-responses-capped"
_CAP = 1_000_000
_POLICY = "foo-openai-assess-usd1-utc-day/1"
_ROLE = frozenset({"assess"})
_SHA = re.compile(r"[0-9a-f]{64}")
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


def mount_openai_assess_owner(
    release, *, roster, compose_capped, read_owner, price_upper, price_digest, model_scope,
    organization, credential_epoch, owner_sha, max_output_tokens,
):
    """Observe genuine owner status, pair it with the exact pinned sender.

    The existing owner transport returns one dict from an authenticated peer.
    A protected newer transport may supply a complete tuple from the same
    shared ledger. Its possible model set still must be independently priced
    and enrolled by the protected owner contract.
    """
    if (type(release) is not MixedRoutingRelease
            or type(release.observe_owner) is not OrdinaryRouteOwner
            or any(not callable(fn) for fn in (compose_capped, read_owner, price_upper))
            or type(organization) is not str or not organization
            or any(type(x) is not str or not _SHA.fullmatch(x)
                   for x in (price_digest, credential_epoch, owner_sha))
            or type(model_scope) is not frozenset or not model_scope
            or len(model_scope) > 128
            or not all(type(x) is str and _MODEL.fullmatch(x) for x in model_scope)
            or type(max_output_tokens) is not int or not 16 <= max_output_tokens <= 8192):
        raise ValueError("Protected OpenAI Assess owner inputs required")
    owner = release.observe_owner
    enrollment = ProviderEnrollment(
        _PROVIDER, "responses", owner_sha, digest({"organization": organization}),
        credential_epoch, owner.workspace_id, owner.project_id, owner.repository, _ROLE,
    )

    async def observe():
        raw = await read_owner()
        if type(raw) is dict:
            raw = (raw,)
        if type(raw) is not tuple or len(raw) > len(model_scope):
            return None
        if not raw:
            return ()
        now = roster.clock()
        seen = set()
        ledger = None
        rows = []
        for status in raw:
            if type(status) is not dict:
                return None
            model = status.get("model")
            first, last = status.get("at"), status.get("until")
            remaining = status.get("remaining_microusd")
            common = status.get("utc_day"), status.get("observed_at"), remaining
            if (type(model) is not str or model not in model_scope or model in seen
                    or status.get("policy") != _POLICY
                    or status.get("price_evidence_sha256") != price_digest
                    or status.get("credential_epoch") != credential_epoch
                    or type(status.get("daily_limit_microusd")) is not int
                    or status["daily_limit_microusd"] != _CAP
                    or type(remaining) is not int or not 0 <= remaining <= _CAP
                    or type(status.get("usable")) is not bool
                    or not all(type(x) in (int, float) and isfinite(x) for x in (now, first, last))
                    or not first <= now < last <= first + 30
                    or (ledger is not None and common != ledger)):
                return None
            ledger = common
            seen.add(model)
            amount = price_upper(model, max_output_tokens)
            if type(amount) is not int or amount <= 0:
                return None
            if status["usable"] is False or amount > remaining:
                continue
            result = compose_capped(release, (model,))
            if type(result) is not MixedRoutingRelease:
                return None
            new = tuple(a for a in result.discovery.adapters if a not in release.discovery.adapters)
            senders = tuple(p for p in result.hosted if p not in release.hosted)
            if len(new) != 1 or len(senders) != 1 or type(new[0]) is not Adapter:
                return None
            route = new[0].route
            if (not enrollment.permits(route) or route.model != model or route.roles != _ROLE
                    or route.route_id != "openai-capped-assess-" + sha256(model.encode()).hexdigest()[:16]
                    or senders[0][0] != route or not callable(senders[0][1])):
                return None
            rows.append(QualifiedAssessmentOwnerRow(new[0], status.copy(), senders[0][1]))
        return tuple(rows)

    return mount_dynamic_assessment_owner(
        release, roster=roster, enrollment=enrollment, read_qualified=observe)
