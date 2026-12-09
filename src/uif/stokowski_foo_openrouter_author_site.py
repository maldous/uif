"""Feed authenticated OpenRouter Author qualifications into Foo's live roster."""

from dataclasses import dataclass, replace
from math import isfinite

from .handoff_store import digest
from .provider_discovery import MetadataAdapter, NormalProviderDiscovery
from .provider_pool import ProviderRoute, RouteAvailability
from .quota_handoff import FRESH_SECONDS, SHA, TOKEN
from .stokowski_dynamic_roster import EnrolledModelSource, ProviderEnrollment, QualifiedModel, QualifiedModelRoster
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
from .stokowski_foo_author_runtime import build_enrolled_foo_author_ports
from .stokowski_foo_stock_author_site import stock_author_release_ports
from .stokowski_mixed_routing import MixedRoutingRelease
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer, exact_openrouter_offers
from .stokowski_trial_openrouter_readback import KEY_SHA256


@dataclass(frozen=True)
class FooOpenRouterAuthorSender:
    """Protected site's real Author account/relay readers, not Assess credentials."""
    enrollment: ProviderEnrollment
    read_qualified: object
    resolve_original: object
    resolve_terminal_route: object


def _valid_owner(sender):
    return (type(sender) is FooOpenRouterAuthorSender
            and type(sender.enrollment) is ProviderEnrollment
            and (sender.enrollment.provider, sender.enrollment.client, sender.enrollment.repository,
                 sender.enrollment.roles, sender.enrollment.credential_epoch_sha256)
                == ("openrouter", "opencode", "maldous/uif", frozenset({"author"}), KEY_SHA256)
            and all(type(v) is str and SHA.fullmatch(v) for v in (
                sender.enrollment.account_sha256, sender.enrollment.client_build_sha256))
            and all(callable(p) for p in (sender.read_qualified, sender.resolve_original,
                                         sender.resolve_terminal_route)))


def _fields(offer):
    return (offer.model, offer.canonical, offer.upstream, offer.provider_slug,
            offer.endpoint_id, offer.role, offer.fingerprint)


def _valid_evidence(enrollment, route, offer, status, now):
    return (enrollment.permits(route) and type(route.route_id) is str and TOKEN.fullmatch(route.route_id)
            and type(route.adapter_route_sha256) is str and SHA.fullmatch(route.adapter_route_sha256)
            and route.roles == frozenset({"author"}) and type(offer) is ExactOpenRouterOffer
            and route.model == offer.model and offer.role == "author" and offer.current(now)
            and type(status) is dict
            and tuple(status.get(k) for k in ("model", "canonical", "upstream", "provider_slug",
                  "endpoint_id", "role", "catalogue_sha256")) == _fields(offer)
            and status.get("route_sha256") == route.adapter_route_sha256
            and status.get("account_sha256") == route.account_sha256
            and status.get("credential_epoch_sha256") == route.credential_epoch_sha256
            and status.get("same_key") is True and status.get("zero_cap") is True
            and type(status.get("remaining")) is int and status["remaining"] > 0
            and all(type(t) in (int, float) and isfinite(t) for t in
                    (status.get("observed_at"), status.get("expires_at"), now))
            and offer.observed_at <= status["observed_at"] <= now < status["expires_at"]
            <= status["observed_at"] + FRESH_SECONDS)


def mount_foo_openrouter_author(base, sender, *, read_catalogue):
    """Reuse the existing discovery lifecycle, with no hard-coded model list.

    Only the enrolled Author sender may attest account and exact upstream
    qualification. Neither that attestation nor a public offer authorizes a
    run: the existing per-original private relay resolver still owns reserve.
    """
    if (type(base) is not MixedRoutingRelease or not _valid_owner(sender)
            or type(base.model_roster) is not QualifiedModelRoster
            or type(base.discovery) is not NormalProviderDiscovery
            or base.ordinary_author_resolver is not None
            or base.ordinary_author is not None or base.ordinary_author_port is not None
            or not callable(read_catalogue)):
        raise ValueError("Expected one enrolled isolated OpenRouter Author source")
    roster, discovery = base.model_roster, base.discovery
    enrollment = sender.enrollment
    owner = base.observe_owner
    if (enrollment.workspace_id, enrollment.project_id, enrollment.repository) != (
            owner.workspace_id, owner.project_id, owner.repository):
        raise ValueError("OpenRouter Author enrollment differs from the current UIF owner")
    diagnostic = "dynamic-openrouter-author-qualified"
    if any(a.route_id == diagnostic for a in discovery.diagnostics):
        raise ValueError("OpenRouter Author source already installed")

    def project(evidence, request):
        route, offer, status = evidence
        now = roster.clock()
        if request.role != "author" or not _valid_evidence(enrollment, route, offer, status, now):
            return None
        return RouteAvailability(route, request, "available", status["observed_at"],
                                 min(offer.expires_at, status["expires_at"]), digest(status),
                                 True, True, True, openrouter_offer=offer)

    async def no_alternate_sender(*_):
        # bind_mixed_routing installs the issue-scoped private relay as the
        # dynamic reservation callback. Do not fall back to a generic sender.
        return None

    last = -1

    async def refresh():
        nonlocal last
        start = roster.clock()
        offers = exact_openrouter_offers(read_catalogue() or {}, role="author", now=start)
        observations = await sender.read_qualified(offers) if offers else ()
        now = roster.clock()
        if type(observations) is not tuple:
            return None  # Uncertain owner read; existing records expire normally.
        if now <= last:
            return None
        rows, ids, clashes = [], set(), set()
        current_offers = set(offers)
        for row in observations:
            if type(row) is not tuple or len(row) != 3:
                continue
            route, offer, status = row
            if (type(offer) is not ExactOpenRouterOffer or offer not in current_offers
                    or not _valid_evidence(enrollment, route, offer, status, now)):
                continue
            if route.route_id in ids:
                clashes.add(route.route_id)
                continue
            ids.add(route.route_id)
            expiry = min(offer.expires_at, status["expires_at"])
            rows.append(QualifiedModel(route, (route, offer, dict(status)), expiry))
        eligible = tuple(row for row in rows if row.route.route_id not in clashes)
        accept(eligible, observed_at=now, expires_at=max(
            (row.expires_at for row in eligible), default=now + FRESH_SECONDS))
        last = now
        return {"qualified_models": len(eligible)}

    async def resolve(stage, route, offer):
        # The normal reservation validates the projected evidence again. Keep
        # the independently enrolled per-attempt relay as the only destination.
        if not enrollment.permits(route) or not offer.current(roster.clock()):
            return None
        return await sender.resolve_original(stage, route, offer)

    mounted = replace(base, ordinary_author_resolver=resolve,
        discovery=NormalProviderDiscovery(discovery.adapters, clock=discovery.clock,
            interval=discovery.interval, timeout=discovery.timeout,
            diagnostics=(*discovery.diagnostics, MetadataAdapter(
                diagnostic, refresh, lambda value, **_: value))))
    accept = roster.bind_source(EnrolledModelSource(enrollment, project, None, no_alternate_sender))
    return mounted


def openrouter_author_roster_ports(sender):
    """Adapt the protected OpenRouter Author owner to the shared roster site."""
    if not _valid_owner(sender):
        raise ValueError("Expected the protected OpenRouter Author site")

    def prepare(base, _publication):
        catalogue = base.openrouter_catalogue
        if not callable(getattr(catalogue, "_snapshot", None)):
            raise ValueError("No mounted OpenRouter catalogue")
        return mount_foo_openrouter_author(
            base, sender, read_catalogue=lambda: catalogue._snapshot(base.discovery.clock()))

    def resolve(admission, receipt):
        route = sender.resolve_terminal_route(admission, receipt)
        return route if sender.enrollment.permits(route) and route.roles == frozenset({"author"}) else None

    return FooAuthorSenderPorts(sender.enrollment, prepare, resolve)


def build_enrolled_foo_openrouter_author_ports(*, composition, installation_sha256, release_sha256,
                                              read_control_decision, observe_workspace, sender, stock_sender=None):
    openrouter = openrouter_author_roster_ports(sender)
    stock = stock_author_release_ports(stock_sender) if stock_sender is not None else None

    def resolve(admission, receipt):
        if type(receipt) is not dict:
            return None
        if receipt.get("client") == "opencode":
            return openrouter.read_terminal_route(admission, receipt)
        if stock is not None and receipt.get("client") == "codex":
            return stock[1](admission, receipt)
        return None

    def prepare(base, publication):
        if stock is not None:
            base = stock[0](base, publication)
        return openrouter.prepare_release(base, publication)

    return build_enrolled_foo_author_ports(
        composition=composition, installation_sha256=installation_sha256,
        release_sha256=release_sha256, read_control_decision=read_control_decision,
        observe_workspace=observe_workspace, resolve_terminal_route=resolve,
        prepare_release=prepare,
    )
