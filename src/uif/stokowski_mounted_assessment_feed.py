"""Project mounted Foo assessment budget readers into the dynamic model roster.

Workers AI and capped Responses already authenticate their own account socket
peers and reserve their own budgets. This moves those exact reader/sender pairs
onto one dynamic roster using their existing discovery scheduler. It does not
query provider catalogues, mount credentials, enable authoring, change caps,
or submit inference. An unmounted or unqualified model is never admitted.
"""
from dataclasses import dataclass, replace
import logging
from math import isfinite

from .provider_discovery import Adapter, MetadataAdapter, NormalProviderDiscovery
from .provider_pool import ProviderRoute
from .quota_handoff import FRESH_SECONDS
from .stokowski_dynamic_roster import (
    EnrolledModelSource, ProviderEnrollment, QualifiedModel, QualifiedModelRoster,
)
from .stokowski_mixed_routing import MixedRoutingRelease
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner


_WORKERS = ("cloudflare", "workers-ai")
_RESPONSES = ("openai-responses-capped", "responses")


@dataclass(frozen=True)
class _Evidence:
    adapter: Adapter
    value: dict


def _qualified(route, status, now):
    if (type(status) is not dict or status.get("model") != route.model
            or status.get("credential_epoch") != route.credential_epoch_sha256
            or status.get("usable") is not True):
        return False
    times = (status.get("at"), now, status.get("until"))
    if not all(type(value) in (int, float) and isfinite(value) for value in times):
        return False
    start, checked, end = times
    if not 0 <= start <= checked < end <= start + FRESH_SECONDS:
        return False
    if (route.provider, route.client) == _WORKERS:
        return status.get("policy") == "uif.workers-free-cutoff.local-7500/1"
    return (type(status.get("daily_limit_microusd")) is int
            and status["daily_limit_microusd"] == 1_000_000
            and type(status.get("remaining_microusd")) is int
            and 0 < status["remaining_microusd"] <= 1_000_000)


def _enrollment(route):
    return ProviderEnrollment(route.provider, route.client, route.client_build_sha256,
                              route.account_sha256, route.credential_epoch_sha256,
                              route.workspace_id, route.project_id, route.repository, route.roles)


def _bind_family(roster, enrollment, pairs):
    """Use the exact sender held beside each authenticated reader."""
    senders = {adapter.route: reserve for adapter, reserve in pairs}
    def project(evidence, request):
        return evidence.adapter.project(evidence.value, request)

    def capabilities(evidence, request):
        read = evidence.adapter.capabilities
        return read(evidence.value, request) if read is not None else None

    async def reserve(stage, choice, review=None):
        sender = senders.get(choice.route)
        if sender is None:
            return None
        return await sender(stage, choice, review)

    accept = roster.bind_source(EnrolledModelSource(enrollment, project, capabilities, reserve))
    qualified, last_tick = {}, -1
    last_status = {}

    def publish(adapter, status):
        nonlocal last_tick
        now = roster.clock()
        model = adapter.route
        if _qualified(model, status, now):
            payload = _Evidence(adapter, dict(status))
            qualified[model.route_id] = QualifiedModel(model, payload, status["until"])
        else:
            qualified.pop(model.route_id, None)
        for route_id, row in tuple(qualified.items()):
            if not _qualified(row.route, row.evidence.value, now):
                qualified.pop(route_id)
        # Existing metadata readers execute on one event loop. Use the actual
        # monotone provider timestamps for each model and one local tick only
        # for the atomic family update. Clock reversal cannot extend old proof.
        if not now > last_tick:
            return
        rows = tuple(qualified.values())
        accept(rows, observed_at=now, expires_at=max((row.expires_at for row in rows),
                                                     default=now + FRESH_SECONDS))
        last_tick = now
        for bound_adapter, _ in pairs:
            bound = bound_adapter.route
            ready = bound.route_id in qualified
            if last_status.get(bound.route_id) != ready:
                logging.getLogger(__name__).info(
                    "Authenticated roster feed: %s %s %s",
                    bound.provider, bound.model, "qualified" if ready else "held",
                )
                last_status[bound.route_id] = ready

    def reader(adapter):
        async def read():
            status = None
            try:
                status = await adapter.read()
                return {"model": adapter.route.model}
            finally:
                publish(adapter, status)

        def describe(current, *, now):
            row = qualified.get(adapter.route.route_id)
            ready = current is not None and row is not None and now < row.expires_at
            return {"provider": adapter.route.provider, "model": adapter.route.model,
                    "dispatch_hold": None if ready else "owner-budget-unproved",
                    "qualified": ready, "available_until": row.expires_at if ready else None,
                    "role": "assess"}
        return MetadataAdapter("dynamic-owner-" + adapter.route.route_id, read, describe)

    return tuple(reader(adapter) for adapter, _ in pairs)


def mount_assessment_feeds(release, *, roster, mounted_routes):
    """Splice assessed owner pairs into the existing mixed release, once.

    mounted_routes is the exact typed route delta returned by the already
    selected owner compose functions. Do not derive it from advertised IDs.
    """
    if (type(release) is not MixedRoutingRelease or type(roster) is not QualifiedModelRoster
            or type(release.observe_owner) is not OrdinaryRouteOwner
            or type(release.discovery) is not NormalProviderDiscovery
            or type(mounted_routes) is not tuple or any(type(route) is not ProviderRoute
                                                         for route in mounted_routes)
            or len(set(mounted_routes)) != len(mounted_routes)):
        raise ValueError("Expected exact mounted assessment owners")
    owner = release.observe_owner
    discovery = release.discovery
    readers = {item.route: item for item in discovery.adapters}
    senders = dict(release.hosted)
    groups = {}
    for route in mounted_routes:
        if (route.roles != frozenset({"assess"})
                or (route.provider, route.client) not in {_WORKERS, _RESPONSES}
                or route not in owner.routes or route not in readers
                or type(readers[route]) is not Adapter or not callable(senders.get(route))):
            raise ValueError("Dynamic assessment route lacks its existing protected owner")
        groups.setdefault(_enrollment(route), []).append((readers[route], senders[route]))
    if not groups:
        return release

    diagnostics = list(discovery.diagnostics)
    for enrollment, pairs in groups.items():
        diagnostics.extend(_bind_family(roster, enrollment, pairs))
    selected = set(mounted_routes)
    updated = replace(owner, routes=tuple(route for route in owner.routes if route not in selected))
    stock = release.stock_assessment
    if stock is not None:
        stock = replace(stock, owner=updated)

    return replace(
        release, observe_owner=updated, stock_assessment=stock,
        discovery=NormalProviderDiscovery(
            tuple(adapter for adapter in discovery.adapters if adapter.route not in selected),
            clock=discovery.clock, interval=discovery.interval, timeout=discovery.timeout,
            diagnostics=tuple(diagnostics),
        ),
        hosted=tuple(pair for pair in release.hosted if pair[0] not in selected),
    )


@dataclass(frozen=True)
class QualifiedAssessmentOwnerRow:
    """One exact model reported by a commissioned account owner.

    The publisher supplies the matching per-request projector and reserver;
    a catalogue model name or budget reading alone cannot define a sender.
    The commissioning code owns this callback and its account authentication.
    """

    adapter: Adapter
    status: dict
    reserve: object


def mount_dynamic_assessment_owner(release, *, roster, enrollment, read_qualified):
    """Refresh one authenticated owner's complete set of Assess models.

    Mount only from the installed owner composition. The existing discovery
    lifecycle runs the metadata refresh; it never reserves or invokes a model.
    An authenticated empty snapshot withdraws all its routes. Unknown/invalid
    observations do not extend previous evidence or add any route.
    """
    if (type(release) is not MixedRoutingRelease or type(roster) is not QualifiedModelRoster
            or type(release.discovery) is not NormalProviderDiscovery
            or type(release.observe_owner) is not OrdinaryRouteOwner
            or type(enrollment) is not ProviderEnrollment or not callable(read_qualified)
            or (enrollment.provider, enrollment.client) not in {_WORKERS, _RESPONSES}
            or enrollment.roles != frozenset({"assess"})
            or (enrollment.workspace_id, enrollment.project_id, enrollment.repository)
            != (release.observe_owner.workspace_id, release.observe_owner.project_id,
                release.observe_owner.repository)):
        raise ValueError("Expected a protected dynamic Assess owner")

    discovery = release.discovery
    # One source per exact enrolled family; fixed and dynamic copies of the
    # same enrollment are not interchangeable.
    key = "dynamic-assess-owner-" + enrollment.provider + "-" + enrollment.account_sha256[:16]
    routes = {}
    last_tick = -1

    def project(evidence, request):
        return evidence.adapter.project(dict(evidence.value), request)

    def capabilities(evidence, request):
        reader = evidence.adapter.capabilities
        return reader(dict(evidence.value), request) if reader is not None else None

    async def reserve(stage, choice, review=None):
        sender = routes.get(choice.route)
        if sender is None:
            return None
        return await sender(stage, choice, review)

    async def refresh():
        nonlocal routes, last_tick
        read = await read_qualified()
        now = roster.clock()
        if (type(read) is not tuple or type(now) not in (int, float)
                or not isfinite(now) or now <= last_tick):
            return None
        rows, senders = [], {}
        for result in read:
            if type(result) is not QualifiedAssessmentOwnerRow or type(result.adapter) is not Adapter:
                return None
            adapter = result.adapter
            route = adapter.route
            if (type(route) is not ProviderRoute or not enrollment.permits(route)
                    or route.roles != frozenset({"assess"}) or not callable(adapter.project)
                    or (adapter.capabilities is not None and not callable(adapter.capabilities))
                    or not callable(result.reserve) or not _qualified(route, result.status, now)):
                return None
            if route in senders:
                return None
            senders[route] = result.reserve
            evidence = _Evidence(adapter, dict(result.status))
            rows.append(QualifiedModel(route, evidence, result.status["until"]))
        try:
            accept(tuple(rows), observed_at=now, expires_at=max(
                (row.expires_at for row in rows), default=now + FRESH_SECONDS))
        except ValueError:
            return None
        routes, last_tick = senders, now
        return {"qualified_models": len(rows)}

    mounted = replace(release, discovery=NormalProviderDiscovery(
        discovery.adapters, clock=discovery.clock, interval=discovery.interval,
        timeout=discovery.timeout, diagnostics=(*discovery.diagnostics, MetadataAdapter(
            key, refresh, lambda value, **_: value))))
    accept = roster.bind_source(EnrolledModelSource(enrollment, project, capabilities, reserve))
    return mounted
