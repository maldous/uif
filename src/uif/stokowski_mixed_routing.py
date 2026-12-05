"""Bind ordinary pooled routes to the native scheduler and protected senders."""

from dataclasses import dataclass
from typing import Awaitable, Callable

from .provider_discovery import NormalProviderDiscovery
from .provider_pool import PoolSelection, ProviderRoute
from .stokowski_native_provider_runner import (
    NativeReviewReservation, NativeRunner, NativeStage, ReservedSender, install_provider_roster,
)
from .stokowski_provider_observer import OwnerProviderRequest, bind_provider_observer
from .stokowski_uif1359_composition import UIF1359CompositionPorts, reserve_uif1359_sender


@dataclass(frozen=True)
class MixedRoutingRelease:
    discovery: NormalProviderDiscovery
    observe_owner: Callable[[NativeStage], Awaitable[OwnerProviderRequest | NativeRunner | None]]
    # Each entry is the exact route and its existing protected reservation port.
    hosted: tuple[tuple[ProviderRoute, Callable[
        [NativeStage, PoolSelection, NativeReviewReservation | None],
        Awaitable[ReservedSender | None],
    ]], ...] = ()
    composition: UIF1359CompositionPorts | None = None


def bind_mixed_routing(release: MixedRoutingRelease):
    """Build the normal launcher callback from enrolled, exact routes."""
    if type(release) is not MixedRoutingRelease:
        raise ValueError("Expected enrolled mixed routing configuration")
    observe = bind_provider_observer(release.discovery, release.observe_owner)
    ports = dict(release.hosted)
    observed = tuple(adapter.route for adapter in release.discovery.adapters)
    if len(ports) != len(release.hosted) or any(
        type(route) is not ProviderRoute or route not in observed
        or route.provider not in {"openrouter", "groq", "cloudflare", "openai-responses"}
        or not route.roles <= {"assess", "author", "review"} or not callable(reserve)
        for route, reserve in ports.items()
    ):
        raise ValueError("Hosted route requires an enrolled protected reservation port")
    if release.composition is not None and type(release.composition) is not UIF1359CompositionPorts:
        raise ValueError("Expected existing protected publication composition")
    if release.composition is not None and release.composition.reviewer.route.provider == "local-review":
        raise ValueError("Mixed routing does not enroll local inference")

    async def configured(stage):
        # The observer alone may explicitly choose the workflow lane.
        result = await observe(stage)
        return NativeRunner.CONFIGURED if result is NativeRunner.CONFIGURED else None

    def install(orchestrator, publication):
        async def reserve(stage, choice, review=None):
            route = choice.route
            if (route.provider, route.client) == ("codex", "codex") and stage.role != "publish":
                return ReservedSender(
                    stage, route.route_id, route.client, route.model,
                    choice.observation.request.operation_id, None,
                )
            if route in ports:
                if stage.role == "review" and review is None:
                    return None
                sender = await ports[route](stage, choice, review)
                if sender is not None and (type(sender) is not ReservedSender or sender.invoke is None):
                    raise ValueError("Protected hosted port must reserve its exact sender")
                return sender
            if release.composition is not None:
                return await reserve_uif1359_sender(
                    stage, choice, review, publication=publication, ports=release.composition,
                )
            return None

        install_provider_roster(
            orchestrator, publication, release.discovery, observe, reserve, configured,
            pooled_lifecycle_roles=("assess", "publish"),
        )

    return install
