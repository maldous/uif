"""Project existing enrolled discovery evidence for one native reservation."""

from dataclasses import dataclass
from typing import Awaitable, Callable

from .native_model_adapter import Unavailable
from .provider_discovery import NormalProviderDiscovery
from .provider_pool import PoolRequest, ProviderRoute, RouteAvailability, select_route
from .quota_handoff import LinearKey, TOKEN
from .stokowski_native_provider_runner import NativeRunner, NativeStage, ProviderSnapshot


@dataclass(frozen=True)
class OwnerProviderRequest:
    """Current input from the owner of this stage and its sender enrollment."""

    stage: NativeStage
    request: PoolRequest
    enrolled_routes: tuple[ProviderRoute, ...]
    owner_paused: bool | None
    pending_original: bool | None
    required_capabilities: frozenset[str] = frozenset()


def _capabilities_valid(value):
    return type(value) is frozenset and all(
        type(name) is str and TOKEN.fullmatch(name) for name in value
    )


def bind_provider_observer(
    discovery: NormalProviderDiscovery,
    observe_owner: Callable[[NativeStage], Awaitable[OwnerProviderRequest | NativeRunner | None]],
) -> Callable[[NativeStage], Awaitable[ProviderSnapshot | NativeRunner | None]]:
    """Bind the native observer to existing cached readers and sender enrollment.

    The owner can explicitly delegate an unenrolled stage to the original
    native runner. A missing or invalid owner observation never delegates.
    An installed reader does not enroll a sender. Current enrollment supplied by
    the owner allows qualified additions and removals without a second model list.
    No discovery read, capacity reservation or effect runs at this boundary.
    """
    if type(discovery) is not NormalProviderDiscovery or not callable(observe_owner):
        raise ValueError("Expected enrolled discovery and native owner observer")

    async def observe(stage: NativeStage) -> ProviderSnapshot | NativeRunner | None:
        if type(stage) is not NativeStage:
            raise Unavailable("Provider observer requires a native stage")
        owner = await observe_owner(stage)
        if owner is None or owner is NativeRunner.CONFIGURED:
            return owner
        return observe_provider_request(stage, owner, discovery.adapters,
                                        discovery.observed, discovery.clock)

    return observe


def observe_provider_request(stage, owner, adapters, lookup, clock):
    """Project scoped installed or dynamically qualified evidence identically."""
    if type(stage) is not NativeStage:
        raise Unavailable("Provider observer requires a native stage")
    if type(owner) is not OwnerProviderRequest:
        raise Unavailable("Provider observer requires current owner inputs")
    if type(owner.stage) is not NativeStage or owner.stage != stage:
        raise Unavailable("Provider owner observation does not bind this native run and attempt")
    request = owner.request
    if (
        type(request) is not PoolRequest
        or type(request.key) is not LinearKey
        or request.key.issue_id != stage.issue_id
        or request.role != stage.role
        or request.scope_sha256 != stage.scope_sha256
        or type(request.route_ids) is not tuple
    ):
        raise Unavailable("Provider request does not bind the native stage")
    if (
        type(owner.enrolled_routes) is not tuple
        or any(type(route) is not ProviderRoute for route in owner.enrolled_routes)
        or not _capabilities_valid(owner.required_capabilities)
        or not _capabilities_valid(stage.required_capabilities)
    ):
        raise Unavailable("Provider enrollment or stage capabilities are invalid")
    paused = owner.owner_paused is not False
    required_capabilities = owner.required_capabilities | stage.required_capabilities
    pending = owner.pending_original is not False
    if paused or pending:
        return ProviderSnapshot(request, (), (), {}, clock(), paused, pending,
                                required_capabilities=required_capabilities)

    adapters = tuple(
        adapter for adapter in adapters
        if adapter.route.route_id in request.route_ids
        and adapter.route in owner.enrolled_routes
        and adapter.route.workspace_id == request.key.workspace_id
        and adapter.route.project_id == request.key.project_id
        and adapter.route.repository == request.repository
        and type(adapter.route.roles) is frozenset
        and request.role in adapter.route.roles
        and type(adapter.route.provider) is str
        and type(adapter.route.client) is str
    )
    routes = tuple(adapter.route for adapter in adapters)
    clients = {}
    conflicts = set()
    for route in routes:
        previous = clients.setdefault(route.provider, route.client)
        if previous != route.client:
            conflicts.add(route.provider)
    for provider in conflicts:
        clients.pop(provider)

    # Reuse the selector's request and route policy before projecting.
    scoped = select_route(
        request, routes=routes, observations=(), now=clock(),
        owner_paused=False, pending_original=False, registered_clients=clients,
    )
    eligible = {route_id for route_id, reason in scoped.rejected if reason == "evidence-missing"}
    prequote_ids = {route_id for route_id, reason in scoped.rejected
                    if reason == "responses-explicit-included-request-required"}
    observations = []
    prequote_capable = set()
    for adapter in adapters:
        # The regular selector deliberately rejects unquoted Responses. Its
        # exact enrolled adapter can still prove work suitability without a
        # payload, budget reservation or sender launch.
        prequote = (
            adapter.route.route_id in prequote_ids
            and request.role == "author" and request.intent == "new"
            and request.responses is None and bool(required_capabilities)
            and (adapter.route.provider, adapter.route.client) == ("openai-responses", "responses")
            and clients.get("openai-responses") == "responses"
        )
        if adapter.route.route_id not in eligible and not prequote:
            continue
        evidence = lookup(adapter.route.route_id)
        if evidence is None:
            continue
        try:
            if prequote:
                proven = (adapter.capabilities(evidence, request)
                          if adapter.capabilities is not None else None)
                if _capabilities_valid(proven) and required_capabilities <= proven:
                    prequote_capable.add(adapter.route)
            if adapter.route.route_id not in eligible:
                continue
            row = adapter.project(evidence, request)
            if (type(row) is not RouteAvailability or row.route != adapter.route
                    or row.request != request):
                continue
            if required_capabilities and row.classification == "available":
                proven = (adapter.capabilities(evidence, request)
                          if adapter.capabilities is not None else None)
                if not _capabilities_valid(proven) or not required_capabilities <= proven:
                    continue
        except Exception:
            # Only this route's cached evidence is unusable.
            continue
        observations.append(row)
    return ProviderSnapshot(
        request, routes, tuple(observations), clients, clock(), False, False, frozenset(prequote_capable),
        required_capabilities,
    )
