"""Mount enrolled review and Git publication independently of Author selection.

The protected site supplies existing account readers, isolated reviewer senders
and the credential-owning publisher. No credentials, admission, Linear intake
or second publication journal are created here. Core retains publication
preflight, settlement and tracker effects under their original operations.
"""

from dataclasses import asdict, dataclass, replace
from math import isfinite
from typing import Callable

from .native_model_adapter import Unavailable
from .handoff_store import digest
from .provider_discovery import Adapter, MetadataAdapter, NormalProviderDiscovery
from .provider_pool import PoolSelection, ProviderRoute, RouteAvailability
from .stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding, UIFCheckRequirementsSource,
    build_native_uif_github_publisher,
)
from .stokowski_local_candidate_review import LocalCandidateReview
from .stokowski_hosted_readonly import HostedReadOnlySender
from .stokowski_openai_responses_sender import OpenAIResponsesSender
from .stokowski_workers_ai_sender import WorkersAISender
from .stokowski_native_git_publisher import NativeGitPublisherSender, register_native_git_publication
from .stokowski_native_provider_runner import NativeReviewReservation, NativeStage, ReservedSender
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner
from .stokowski_native_terminal_settlement import ProtectedNativeTerminalPort
from .stokowski_foo_refill import FooReleaseRefill
from .stokowski_uif1359_composition import native_review_context
from .stokowski_dynamic_roster import EnrolledModelSource, ProviderEnrollment, QualifiedModel, QualifiedModelRoster
from .quota_handoff import FRESH_SECONDS, SHA


@dataclass(frozen=True)
class FooIndependentReviewer:
    adapter: Adapter
    # Returns the already enrolled sender for this exact current selection.
    # The isolated hosted sender verifies generation, role, quota and cost.
    read_sender: Callable
    # Resolves enrolled author lineage from the retained original, including
    # authors no longer offered by the current provider catalogue.
    read_author: Callable
    max_prompt_bytes: int = 65536
    read_hosted_reviewer: Callable | None = None


@dataclass(frozen=True)
class FooGitPublisher:
    adapter: Adapter
    execution: GitHubPublisherExecutionBinding
    requirements: UIFCheckRequirementsSource
    transfer_custody: Callable
    publish_fence: object | None = None


@dataclass(frozen=True)
class FooDynamicReviewer:
    """An existing isolated account owner; catalogue names never enroll it."""
    enrollment: ProviderEnrollment
    read_qualified: Callable
    project: Callable
    read_sender: Callable
    read_author: Callable
    capabilities: Callable | None = None
    max_prompt_bytes: int = 65536
    read_hosted_reviewer: Callable | None = None


@dataclass(frozen=True)
class FooDeliveryPorts:
    reviewers: tuple[FooIndependentReviewer, ...] = ()
    publisher: FooGitPublisher | None = None
    terminal: ProtectedNativeTerminalPort | None = None
    reviewer_sources: tuple[FooDynamicReviewer, ...] = ()
    refill: FooReleaseRefill | None = None
    publication_only: object | None = None


def _selected(stage, choice, route):
    return (
        type(stage) is NativeStage and type(choice) is PoolSelection
        and choice.route == route and type(choice.observation) is RouteAvailability
        and choice.observation.route == route
        and choice.observation.request.role == stage.role
        and choice.observation.request.key.issue_id == stage.issue_id
        and choice.observation.request.scope_sha256 == stage.scope_sha256
    )


def bind_foo_control_scoped_git_publisher(*, composition, port):
    """Bind custody to the issue's verified Control continuation.

    This preserves the enrolled execution identity and custody callback.
    It neither implements a transfer nor grants repository access.
    """
    import asyncio

    from .handoff_store import require
    from .stokowski_native_git_publisher import ProtectedGitPublicationRequest
    from .stokowski_normal_delivery_native import current_verified_delivery

    require(type(port) is FooGitPublisher and callable(port.transfer_custody),
            "foo_git_publisher_owner")

    async def transfer(request):
        require(type(request) is ProtectedGitPublicationRequest and callable(request.assert_current),
                "foo_git_publisher_request")

        async def assert_current():
            await request.assert_current()
            pair = await asyncio.to_thread(current_verified_delivery, composition, request.binding.issue_id)
            require(pair is not None, "foo_git_publisher_control_original_absent")
            proof, claim = pair
            require(request.binding == proof.candidate.binding
                    and request.workspace == proof.workspace
                    and request.binding.issue_id == proof.assignment.scope.key.issue_id
                    and request.binding.scope_sha256 == proof.assignment.scope_sha256
                    and request.binding.repo == proof.assignment.source.repository
                    and claim.project == proof.claim.project == "UIF"
                    and claim.attempt_id == dict(proof.stage_attempts)["publish"],
                    "foo_git_publisher_control_original_changed")

        await assert_current()
        receipt = await port.transfer_custody(replace(request, assert_current=assert_current))
        await assert_current()
        return receipt

    return replace(port, transfer_custody=transfer)


def bind_foo_git_publisher(publication, port):
    """Reserve Core's original operation using the existing protected writer."""
    if (type(port) is not FooGitPublisher or type(port.adapter) is not Adapter
            or type(port.adapter.route) is not ProviderRoute
            or port.adapter.route.roles != frozenset({"publish"})):
        raise ValueError("Expected the enrolled Foo Git publisher")
    route = port.adapter.route
    publish = build_native_uif_github_publisher(
        port.execution, port.requirements, port.transfer_custody,
    )

    if port.publish_fence is not None:
        from .stokowski_foo_publish_fence import PublishFence
        if type(port.publish_fence) is not PublishFence:
            raise ValueError("Invalid enrolled Publish fence")
        protected_send = publish

        async def publish(request):
            with port.publish_fence.sending(request.binding):
                return await protected_send(request)

    async def reserve(stage, choice, review=None):
        if (not _selected(stage, choice, route) or stage.role != "publish"
                or review is not None):
            return None
        try:
            registered = register_native_git_publication(
                stage, runner=route.client, model=route.model, publication=publication,
            )
        except (KeyError, OSError, TypeError, ValueError):
            return None
        if registered.operation != choice.observation.request.operation_id:
            return None
        return ReservedSender(
            stage, route.route_id, route.client, route.model, registered.operation,
            NativeGitPublisherSender(registered, publication, publish), selected_route=route,
        )

    return reserve


def bind_foo_independent_reviewer(publication, port):
    if (type(port) is not FooIndependentReviewer or type(port.adapter) is not Adapter
            or type(port.adapter.route) is not ProviderRoute
            or port.adapter.route.roles != frozenset({"review"})
            or not callable(port.read_sender) or not callable(port.read_author)
            or port.read_hosted_reviewer is not None and not callable(port.read_hosted_reviewer)
            or type(port.max_prompt_bytes) is not int or not 0 < port.max_prompt_bytes <= 65536):
        raise ValueError("Expected the enrolled isolated Foo reviewer")
    route = port.adapter.route

    async def reserve(stage, choice, review=None):
        if (not _selected(stage, choice, route)
                or (stage.role, stage.permission_mode) != ("review", "plan")
                or type(review) is not NativeReviewReservation or review.stage != stage):
            return None
        if port.read_hosted_reviewer is not None:
            # The protected owner supplies its actual typed recipient. Reuse
            # Native's existing registration/recovery path before any send.
            from .stokowski_ordinary_hosted_ports import (
                OrdinaryStockReviewerPort, reserve_ordinary_stock_openrouter_review)
            recipient = port.read_hosted_reviewer(stage, choice)
            if type(recipient) is not OrdinaryStockReviewerPort or recipient.route != route:
                return None
            author = await port.read_author(stage, review)
            reserved = await reserve_ordinary_stock_openrouter_review(stage, choice, review,
                publication=publication, author_port=author, reviewer=recipient)
            return replace(reserved, selected_route=route) if reserved is not None else None
        sender = await port.read_sender(stage, choice)
        if not _review_sender_matches(sender, route):
            return None

        async def current(call):
            await review.assert_current()
            author = await port.read_author(stage, review)
            # native_review_context verifies the sealed writer receipt and
            # complete candidate; LocalCandidateReview checks distinct account,
            # model, session and complete issue input before and after the call.
            if author is None:
                raise Unavailable("Original author enrollment is unavailable")
            return await native_review_context(publication, call, review, choice.observation, author)

        operation = choice.observation.request.operation_id
        return ReservedSender(
            stage, route.route_id, route.client, route.model, operation,
            LocalCandidateReview(publication, current, sender, port.max_prompt_bytes), selected_route=route,
        )

    return reserve


def _review_sender_matches(sender, route):
    """Require existing admitted read-only adapters, never an arbitrary callable."""
    if type(sender) is HostedReadOnlySender:
        return sender.route == route and sender.role == "review"
    if type(sender) is WorkersAISender:
        direct = sender.route
        return (sender.role == "review" and (route.provider, route.client) == ("cloudflare", "workers-ai")
                and direct.gateway_id is None
                and (route.model, route.credential_epoch_sha256, route.account_sha256)
                == (direct.model, direct.credential_epoch_sha256, digest({"account_id": direct.account_id}))
                and route.adapter_route_sha256 == digest(asdict(direct)))
    if type(sender) is OpenAIResponsesSender:
        return (sender.role == "review" and (route.provider, route.client) == ("openai-responses", "responses")
                and route.model == sender.route.model
                and route.account_sha256 == digest({"organization": sender.route.organization})
                and route.adapter_route_sha256 == digest(asdict(sender.route)))
    return False


def enroll_foo_dynamic_reviewer(base, publication, owner):
    """Refresh review membership through the existing qualified Native roster."""
    if (type(owner) is not FooDynamicReviewer or type(owner.enrollment) is not ProviderEnrollment
            or type(base.model_roster) is not QualifiedModelRoster
            or owner.enrollment.roles != frozenset({"review"})
            or (owner.enrollment.provider, owner.enrollment.client) not in {
                ("openrouter", "opencode"), ("groq", "opencode"),
                ("cloudflare", "workers-ai"), ("openai-responses", "responses"),
            }
            or not all(type(value) is str and SHA.fullmatch(value) for value in (
                owner.enrollment.client_build_sha256, owner.enrollment.account_sha256,
                owner.enrollment.credential_epoch_sha256,
            ))
            or not all(callable(fn) for fn in (owner.read_qualified, owner.project,
                                              owner.read_sender, owner.read_author))
            or owner.capabilities is not None and not callable(owner.capabilities)
            or owner.read_hosted_reviewer is not None and not callable(owner.read_hosted_reviewer)
            or type(owner.max_prompt_bytes) is not int or not 0 < owner.max_prompt_bytes <= 65536):
        raise ValueError("Expected an enrolled dynamic isolated reviewer")
    enrollment, roster = owner.enrollment, base.model_roster
    native = base.observe_owner
    if (enrollment.workspace_id, enrollment.project_id, enrollment.repository) != (
        native.workspace_id, native.project_id, native.repository,
    ):
        raise ValueError("Dynamic reviewer differs from Native ownership")
    last = -1

    async def refresh():
        nonlocal last
        rows = await owner.read_qualified()
        now = roster.clock()
        if (type(rows) is not tuple or type(now) not in (int, float) or not isfinite(now) or now <= last
                or any(type(row) is not QualifiedModel or not enrollment.permits(row.route)
                       or row.route.roles != frozenset({"review"}) or row.evidence is None
                       or type(row.expires_at) not in (int, float) or not isfinite(row.expires_at)
                       or not now < row.expires_at <= now + FRESH_SECONDS for row in rows)):
            return None
        accept(rows, observed_at=now, expires_at=max(
            (row.expires_at for row in rows), default=now + FRESH_SECONDS,
        ))
        last = now
        return {"qualified_models":len(rows)}

    async def reserve(stage, choice, review=None):
        if (type(choice) is not PoolSelection or not enrollment.permits(choice.route)
                or choice.route.roles != frozenset({"review"})):
            return None
        port = FooIndependentReviewer(Adapter(choice.route, owner.read_qualified, owner.project),
                                      owner.read_sender, owner.read_author, owner.max_prompt_bytes, owner.read_hosted_reviewer)
        return await bind_foo_independent_reviewer(publication, port)(stage, choice, review)

    accept = roster.bind_source(EnrolledModelSource(enrollment, owner.project, owner.capabilities, reserve))
    discovery = base.discovery
    diagnostic = 'dynamic-review-' + digest({**asdict(enrollment), 'roles':sorted(enrollment.roles)})[:24]
    return replace(base, discovery=NormalProviderDiscovery(
        discovery.adapters, clock=discovery.clock, interval=discovery.interval, timeout=discovery.timeout,
        diagnostics=(*discovery.diagnostics, MetadataAdapter(diagnostic, refresh, lambda value, **_:value)),
    ))


def compose_foo_delivery_release(base, publication, ports):
    """Compose only explicit enrolled ports, preserving all unrelated routing."""
    from .stokowski_mixed_routing import MixedRoutingRelease

    if (type(base) is not MixedRoutingRelease or type(base.observe_owner) is not OrdinaryRouteOwner
            or type(base.discovery) is not NormalProviderDiscovery or type(ports) is not FooDeliveryPorts
            or type(ports.reviewers) is not tuple
            or any(type(port) is not FooIndependentReviewer for port in ports.reviewers)
            or ports.publisher is not None and type(ports.publisher) is not FooGitPublisher):
        raise ValueError("Expected the protected Foo delivery release")
    if (type(ports.reviewer_sources) is not tuple
            or any(type(source) is not FooDynamicReviewer for source in ports.reviewer_sources)):
        raise ValueError("Expected protected dynamic reviewer sources")
    owner, discovery = base.observe_owner, base.discovery
    terminal = ports.terminal
    if terminal is not None and (
        type(terminal) is not ProtectedNativeTerminalPort
        or (terminal.project, terminal.repository) != ('UIF', 'maldous/uif')
        or owner.repository != terminal.repository
        or base.native_managed_projects != frozenset({'UIF'})
        or base.native_stage_policies is None
        or not callable(terminal.submit) or not callable(terminal.read_original)
        or base.native_terminal_port is not None
    ):
        raise ValueError("Foo terminal owner binding is absent, foreign or already enrolled")
    bindings = [(port.adapter, bind_foo_independent_reviewer(publication, port)) for port in ports.reviewers]
    publisher = base.protected_publisher
    if ports.publisher is not None:
        if publisher is not None:
            raise ValueError("Foo delivery publisher is already enrolled")
        publisher = (ports.publisher.adapter.route, bind_foo_git_publisher(publication, ports.publisher))
    adapters = tuple(adapter for adapter, _ in bindings) + (
        (ports.publisher.adapter,) if ports.publisher is not None else ()
    )
    routes = tuple(adapter.route for adapter in adapters)
    ids = {route.route_id for route in routes}
    if (len(ids) != len(routes)
            or any((route.workspace_id, route.project_id, route.repository)
                   != (owner.workspace_id, owner.project_id, owner.repository) for route in routes)
            or ids.intersection(route.route_id for route in owner.routes)
            or ids.intersection(adapter.route.route_id for adapter in discovery.adapters)
            or ids.intersection(route.route_id for route, _ in base.hosted)):
        raise ValueError("Foo delivery enrollment conflicts with the existing release")
    managed = frozenset(role for route in routes for role in route.roles)
    native = owner.native_roles
    if native is not None:
        native -= managed
    enrolled = replace(owner, routes=(*owner.routes, *routes), native_roles=native)
    assessment = base.stock_assessment
    if assessment is not None:
        if assessment.owner is not owner:
            raise ValueError("Foo delivery differs from existing assessment ownership")
        assessment = replace(assessment, owner=enrolled)
    prepared = replace(
        base, observe_owner=enrolled, stock_assessment=assessment,
        protected_publisher=publisher,
        native_terminal_port=terminal if terminal is not None else base.native_terminal_port,
        publication_settlement=ports.publication_only,
        hosted=(*base.hosted, *((adapter.route, reserve) for adapter, reserve in bindings)),
        discovery=NormalProviderDiscovery(
            (*discovery.adapters, *adapters), clock=discovery.clock,
            interval=discovery.interval, timeout=discovery.timeout, diagnostics=discovery.diagnostics,
        ),
    )
    if ports.reviewer_sources:
        if type(prepared.model_roster) is not QualifiedModelRoster:
            raise ValueError("Dynamic reviewer requires the existing Native roster")
        with prepared.model_roster.prepare_enrollment():
            for source in ports.reviewer_sources:
                prepared = enroll_foo_dynamic_reviewer(prepared, publication, source)
    return prepared


def bind_foo_control_scoped_delivery_ports(*, composition, ports):
    """Adapt protected normal effect owners; retain Review and refill as supplied."""
    from .handoff_store import require
    from .stokowski_foo_terminal_owner_site import bind_foo_control_scoped_terminal

    require(type(ports) is FooDeliveryPorts, "foo_control_scoped_delivery_ports")
    return replace(ports,
        publisher=(bind_foo_control_scoped_git_publisher(composition=composition, port=ports.publisher)
                   if ports.publisher is not None else None),
        terminal=(bind_foo_control_scoped_terminal(composition=composition, port=ports.terminal)
                  if ports.terminal is not None else None))
