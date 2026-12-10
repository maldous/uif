"""Candidate owner-site helper: derive ordinary assessment routes from real metadata.

No provider requests, credentials, activation, or selection issuance here.
Use only inside an owner-selected protected site. The worker rechecks offers
and the credential epoch at use through the actual Core peer.
"""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import ast
import json

from uif.handoff_store import digest
from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_pool import ProviderRoute
from uif.stokowski_foo_assessment_site import commission_foo_assessment
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_hosted_ports import _offer_route_digest
from uif.stokowski_ordinary_hosted_review_site import review_bindings
from uif.stokowski_ordinary_openrouter import exact_openrouter_offers
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

REVIEW_CONFIG = Path("/etc/uif-stokowski/ordinary-openrouter-review.json")
REVIEW_CONFIG_DIGEST = "b08b61fcbbe4d9e02ed87a79672eed5a54c79fec80c0d978d610e43185786e56"
RUNTIME = Path("/opt/uif-stokowski/uif1359-ordinary-site-fe6dc21/runtime.zip")
RUNTIME_DIGEST = "67e18df536600f6127f7c6b2bc849071eb72d5f9d4b925acf1653d7c9e1d2323"


def existing_lineage():
    """Read only pinned redacted account metadata and the installed build."""
    bindings = review_bindings(json.loads(REVIEW_CONFIG.read_bytes()), REVIEW_CONFIG_DIGEST)
    lineage = bindings[0].route
    if sha256(RUNTIME.read_bytes()).hexdigest() != RUNTIME_DIGEST:
        raise ValueError("Assessor worker build no longer matches the verified pin")
    with ZipFile(RUNTIME) as archive:
        source = ast.parse(archive.read("uif/stokowski_trial_openrouter_readback.py"))
    epochs = [node.value.value for node in source.body if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == "KEY_SHA256" for t in node.targets)
              and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)]
    if epochs != [lineage.credential_epoch_sha256] or lineage.account_sha256 in epochs:
        raise ValueError("Assessor and owner account enrollment do not bind the same key epoch")
    return lineage


def derive_hosted_assess_routes(*, owner, snapshot, now):
    """Derive assess-only endpoint identities; the offer snapshot is not a grant."""
    if (type(owner) is not OrdinaryRouteOwner
            or owner.workspace_root != Path("/var/lib/uif-stokowski/native-core-workspaces/uif")):
        raise ValueError("Exact ordinary Native owner is required")
    lineage = existing_lineage()
    scope = (owner.workspace_id, owner.project_id, owner.repository)
    if scope != (lineage.workspace_id, lineage.project_id, lineage.repository) or owner.repository != "maldous/uif":
        raise ValueError("Protected account lineage belongs to a different project")
    # UIF-1384: discover publicly, but do not enroll this deferred account route.
    deferred = {"meta/muse-ember-1.1:free", "meta/muse-ember-1.1-20261208:free"}
    offers = tuple(offer for offer in exact_openrouter_offers(snapshot, role="assess", now=now)
                   if offer.model not in deferred and offer.catalogue_id not in deferred)
    route_digests = [(_offer_route_digest(offer), offer) for offer in offers]
    unique = Counter(route_sha for route_sha, _ in route_digests)
    result = []
    for route_sha, offer in sorted(route_digests, key=lambda pair: pair[0]):
        if unique[route_sha] != 1:
            continue
        route_id = "openrouter-assess-" + digest({
            "account": lineage.account_sha256, "epoch": lineage.credential_epoch_sha256,
            "scope": list(scope), "adapter": route_sha,
        })[:32]
        result.append(ProviderRoute(
            route_id, "openrouter", "opencode", offer.model, RUNTIME_DIGEST,
            lineage.account_sha256, lineage.credential_epoch_sha256, route_sha,
            *scope, frozenset({"assess"}),
        ))
    return tuple(result)


def assemble_hosted_assessment_only(*, base, catalogue, snapshot, now):
    """Preserve non-assess bindings; use only in an explicitly scoped owner release."""
    if (type(base) is not MixedRoutingRelease or type(base.observe_owner) is not OrdinaryRouteOwner
            or type(catalogue) is not OpenRouterCatalogueReader
            or base.stock_assessment is not None
            or base.openrouter_catalogue not in (None, catalogue)):
        raise ValueError("Existing owner-controlled base assessment release is required")
    owner = base.observe_owner
    if owner.native_roles is None or "assess" not in owner.native_roles:
        raise ValueError("Expected an unmodified base assessment slot")
    hosted = derive_hosted_assess_routes(owner=owner, snapshot=snapshot, now=now)
    occupied = ({r.route_id for r in owner.routes} | {r.route_id for r, _ in base.hosted}
                | {adapter.route.route_id for adapter in base.discovery.adapters})
    if not hosted or any(r.route_id in occupied for r in hosted):
        raise ValueError("No verified fresh distinct ordinary assessment offer")
    return replace(base, observe_owner=replace(owner, routes=(*owner.routes, *hosted),
                    native_roles=owner.native_roles - {"assess"}), openrouter_catalogue=catalogue)


def assemble_mixed_assessment(*, base, catalogue, snapshot, now, stock_route, stock,
                              credential_epoch, assert_isolated, limit_id, max_turn_seconds):
    """Prefer this path where the existing included-Codex stock inputs are available."""
    hosted = derive_hosted_assess_routes(owner=base.observe_owner, snapshot=snapshot, now=now)
    if not hosted:
        raise ValueError("No verified fresh distinct ordinary assessment offer")
    return commission_foo_assessment(base, stock_route=stock_route, stock=stock,
                hosted_routes=hosted, catalogue=catalogue, credential_epoch=credential_epoch,
                assert_isolated=assert_isolated, limit_id=limit_id, max_turn_seconds=max_turn_seconds)
