"""Qualified Workers AI and Responses Author sources for the protected Foo site.

The owner provides observation, journal and live-grant callbacks. Composition
cannot mint account evidence, quote a request, or perform a provider call.
"""

from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from datetime import datetime, timezone
from math import isfinite
from typing import Callable

from .handoff_store import digest
from .native_model_adapter import Unavailable
from .openai_quota_admission import ApiRoute
from .provider_discovery import MetadataAdapter, NormalProviderDiscovery
from .provider_pool import (
    IncludedResponsesGrant, IncludedResponsesRequest, PoolRequest, PoolSelection, RouteAvailability, select_route,
)
from .quota_handoff import FRESH_SECONDS, SHA, TOKEN
from .stokowski_author_work_shape import AUTHOR_WORK_CAPABILITIES, BOUNDED_TEXT_EDIT
from .stokowski_dynamic_roster import (
    EnrolledModelSource, ProviderEnrollment, QualifiedModel, QualifiedModelRoster,
)
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
from .stokowski_mixed_routing import MixedRoutingRelease
from .stokowski_native_provider_runner import ModelCall, NativeStage, ReservedSender
from .stokowski_openai_responses_author import OpenAIResponsesAuthorSender, ResponsesAuthorReservation
from .stokowski_openai_responses_sender import ResponsesReservation
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner
from .stokowski_workers_ai_author import WorkersAIAuthorEditor, WorkersAIWritableSender, _exact_direct_author


@dataclass(frozen=True)
class FooHostedAuthorOwner:
    enrollment: ProviderEnrollment
    # Async read returns the whole current tuple[QualifiedModel, ...], or None
    # for unknown. It must read role-qualified evidence, not catalogue names.
    read_qualified: Callable
    # Synchronous projection of owner evidence onto an exact PoolRequest.
    project: Callable
    # Async issue-scoped lookup; no send or reservation effect here.
    read_sender: Callable
    # Independently observed exact fence for this attempt and chosen route.
    assert_original: Callable
    read_terminal_route: Callable
    capabilities: Callable | None = None


def _exact_responses_sender(sender, route, observation):
    grant = observation.responses_grant
    quote = observation.request.responses
    return (type(sender) is OpenAIResponsesAuthorSender
            and sender.route == route and type(grant) is IncludedResponsesGrant
            and type(sender.api_route) is ApiRoute and sender.api_route == grant.route
            and route.adapter_route_sha256 == digest(asdict(sender.api_route))
            and route.account_sha256 == digest({"organization": sender.api_route.organization})
            and callable(sender.authority) and callable(sender.reserve_author)
            and type(quote) is IncludedResponsesRequest
            and type(sender.deadline) is datetime and sender.deadline.tzinfo is timezone.utc
            and sender.deadline.timestamp() == quote.deadline)


def hosted_author_release_ports(owner):
    """Prepare one genuine dynamic owner source, with no inference on mount."""
    if type(owner) is not FooHostedAuthorOwner or type(owner.enrollment) is not ProviderEnrollment:
        raise ValueError("Expected protected hosted Author enrollment")
    enrolled = owner.enrollment
    family = (enrolled.provider, enrolled.client)
    if (family not in {("cloudflare", "workers-ai"), ("openai-responses", "responses")}
            or enrolled.repository != "maldous/uif" or enrolled.roles != frozenset({"author"})
            or not all(type(v) is str and SHA.fullmatch(v) for v in (
                enrolled.client_build_sha256, enrolled.account_sha256, enrolled.credential_epoch_sha256,
            ))
            or not all(callable(port) for port in (
                owner.read_qualified, owner.project, owner.read_sender,
                owner.assert_original, owner.read_terminal_route,
            ))
            or owner.capabilities is not None and not callable(owner.capabilities)):
        raise ValueError("Expected exact isolated hosted Author ports")

    def prepare(base, _publication):
        if (type(base) is not MixedRoutingRelease or type(base.model_roster) is not QualifiedModelRoster
                or type(base.discovery) is not NormalProviderDiscovery
                or type(base.observe_owner) is not OrdinaryRouteOwner
                or (enrolled.workspace_id, enrolled.project_id, enrolled.repository) != (
                    base.observe_owner.workspace_id, base.observe_owner.project_id, base.observe_owner.repository,
                )):
            raise ValueError("Hosted Author source differs from Foo Native owner")
        discovery, roster = base.discovery, base.model_roster
        diagnostic = f"dynamic-{enrolled.provider}-author-{digest(asdict(replace(enrolled, roles=())))[:20]}"
        last = -1

        async def refresh():
            nonlocal last
            rows = await owner.read_qualified()
            now = roster.clock()
            if (type(rows) is not tuple or type(now) not in (int, float) or not isfinite(now)
                    or now <= last):
                return None
            if any(type(row) is not QualifiedModel or not enrolled.permits(row.route)
                   or row.route.roles != frozenset({"author"}) or row.evidence is None
                   or type(row.expires_at) not in (int, float) or not isfinite(row.expires_at)
                   or not now < row.expires_at <= now + FRESH_SECONDS for row in rows):
                return None
            accept(rows, observed_at=now, expires_at=max(
                (row.expires_at for row in rows), default=now + FRESH_SECONDS))
            last = now
            return {"qualified_models": len(rows)}

        def project(evidence, request):
            if type(request) is not PoolRequest or request.role != "author" or request.intent != "new":
                return None
            observation = owner.project(evidence, request)
            if (type(observation) is not RouteAvailability or observation.request != request
                    or not enrolled.permits(observation.route)
                    or observation.route.roles != frozenset({"author"})):
                return None
            return observation

        def capabilities(evidence, request):
            # These exact hosted adapters only implement a bounded text edit;
            # account/model metadata must never promote them to general coding.
            observed = owner.capabilities(evidence, request) if owner.capabilities is not None else frozenset()
            if type(observed) is not frozenset:
                return None
            return (observed - AUTHOR_WORK_CAPABILITIES) | frozenset({BOUNDED_TEXT_EDIT})

        async def reserve(stage, choice, review):
            if (type(stage) is not NativeStage or (stage.stage, stage.role) != ("investigate", "author")
                    or stage.permission_mode not in {"auto", "workspace-write"}
                    or review is not None or type(choice) is not PoolSelection
                    or not enrolled.permits(choice.route) or type(choice.observation) is not RouteAvailability):
                return None
            route, observation = choice.route, choice.observation
            request = observation.request
            if (observation.route != route or request.intent != "new"
                    or (request.key.issue_id, request.scope_sha256, request.role)
                       != (stage.issue_id, stage.scope_sha256, stage.role)
                    or type(request.operation_id) is not str or not TOKEN.fullmatch(request.operation_id)):
                return None
            entry = select_route(request, routes=(route,), observations=(observation,), now=roster.clock(),
                                 owner_paused=False, pending_original=False,
                                 registered_clients={route.provider: route.client})
            if entry.route != route:
                return None
            sender = await owner.read_sender(stage, choice)
            if family[0] == "cloudflare":
                if (type(sender) is not WorkersAIWritableSender or sender.selected != route
                        or not _exact_direct_author(route, sender.route)
                        or route.adapter_route_sha256 != digest(asdict(sender.route))
                        or type(sender.editor) is not WorkersAIAuthorEditor or sender.editor.route != route
                        or sender.editor.direct_route != sender.route or not callable(sender.editor.apply)
                        or not callable(sender.reserve) or not callable(sender.assert_authority)):
                    return None
            else:
                if not _exact_responses_sender(sender, route, observation):
                    return None
                reserve_original = sender.reserve_author

                @asynccontextmanager
                async def reserve_quoted(provider_request):
                    if sha256(provider_request.body).hexdigest() != request.responses.payload_sha256:
                        raise Unavailable("Responses Author payload differs from the included quote")
                    async with reserve_original(provider_request) as reserved:
                        if (type(reserved) is not ResponsesAuthorReservation or reserved.route != route
                                or type(reserved.transport) is not ResponsesReservation
                                or type(reserved.transport.request_upper_microusd) is not int
                                or not 0 < reserved.transport.request_upper_microusd <= request.responses.upper_microusd):
                            raise Unavailable("Responses Author reservation exceeds the included quote")
                        yield reserved

                sender = replace(sender, reserve_author=reserve_quoted)

            async def invoke(call):
                if (type(call) is not ModelCall or call.stage != stage
                        or (call.turn.issue_id, call.turn.stage, call.turn.run, call.turn.attempt,
                            call.turn.invocation, call.turn.runner, call.turn.model)
                        != (stage.issue_id, stage.stage, stage.run, stage.attempt, request.operation_id,
                            route.client, route.model) or not callable(call.assert_current)):
                    raise Unavailable("Hosted Author call differs from selected operation")

                async def current():
                    await call.assert_current()
                    if await owner.assert_original(stage, choice) is not True:
                        raise Unavailable("Hosted Author has no current exact writable grant")

                await current()
                return await sender(replace(call, assert_current=current))

            return ReservedSender(stage, route.route_id, route.client, route.model,
                                  request.operation_id, invoke, selected_route=route)

        mounted = replace(base, discovery=NormalProviderDiscovery(
            discovery.adapters, clock=discovery.clock, interval=discovery.interval, timeout=discovery.timeout,
            diagnostics=(*discovery.diagnostics, MetadataAdapter(diagnostic, refresh, lambda value, **_: value)),
        ))
        accept = roster.bind_source(EnrolledModelSource(enrolled, project, capabilities, reserve))
        return mounted

    return FooAuthorSenderPorts(enrolled, prepare, owner.read_terminal_route)
