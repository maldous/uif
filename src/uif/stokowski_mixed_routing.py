"""Bind ordinary pooled routes to the native scheduler and protected senders."""

import asyncio
from dataclasses import dataclass, replace
import json
from pathlib import Path
from typing import Awaitable, Callable

from .native_model_adapter import Unavailable
from .provider_discovery import NormalProviderDiscovery
from .openrouter_catalogue import OpenRouterCatalogueReader
from .provider_pool import PoolSelection, ProviderRoute
from .stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding, UIFCheckRequirementsSource, build_native_uif_github_publisher,
)
from .stokowski_ordinary_hosted_ports import (
    OrdinaryStockReviewerPort, bind_ordinary_author_port, bind_ordinary_reviewer_port,
    reserve_ordinary_openrouter_assessment, reserve_ordinary_stock_openrouter_review, with_ordinary_openrouter_readers,
)
from .stokowski_trial_activation import TrialPublisherCustody, bind_trial_publisher_custody
from .stokowski_trial_author_transport import OrdinaryAuthorEndpoint
from .stokowski_dynamic_roster import QualifiedModelRoster
from .stokowski_native_provider_runner import (
    NativeReviewReservation, NativeRunner, NativeStage, ReservedSender, install_provider_roster,
)
from .stokowski_native_offmenu_author_runner import install_prepared_author
from .stokowski_native_guarded_review import (
    GuardedNativeReviewPort, install_guarded_review_recovery, reserve_guarded_native_review,
)
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner
from .stokowski_dynamic_openrouter_author import bind_dynamic_openrouter_author
from .stokowski_native_stock_assessment import (
    StockNativeAssessmentPort, reserve_stock_native_assessment, stock_native_assessment_adapter,
)
from .stokowski_native_stock_author import (
    StockNativeAuthorPort, reserve_stock_native_author, retained_stock_author_proof,
)
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_ordinary_assessment_generation import (
    OrdinaryAssessmentAuthority, OrdinaryAssessmentGenerations, ordinary_assessment,
)
from .stokowski_provider_observer import OwnerProviderRequest, bind_provider_observer
from .stokowski_trial_core_binding import OrdinaryCoreAuthorScope
from .stokowski_trial_original import retain_trial_original
from .stokowski_uif1359_composition import (
    OpenRouterAuthorPort, UIF1359CompositionPorts, _recorded_author_route,
    reserve_openrouter_author_sender, reserve_uif1359_sender,
)


@dataclass(frozen=True)
class MixedRoutingRelease:
    discovery: NormalProviderDiscovery
    observe_owner: OrdinaryRouteOwner | Callable[[NativeStage], Awaitable[OwnerProviderRequest | NativeRunner | None]]
    # Each entry is the exact route and its existing protected reservation port.
    hosted: tuple[tuple[ProviderRoute, Callable[
        [NativeStage, PoolSelection, NativeReviewReservation | None],
        Awaitable[ReservedSender | None],
    ]], ...] = ()
    composition: UIF1359CompositionPorts | None = None
    ordinary_author: OrdinaryCoreAuthorScope | None = None
    ordinary_publisher: GitHubPublisherExecutionBinding | None = None
    check_requirements: UIFCheckRequirementsSource | None = None
    openrouter_catalogue: OpenRouterCatalogueReader | None = None
    guarded_review: GuardedNativeReviewPort | None = None
    stock_author: StockNativeAuthorPort | None = None
    stock_assessment: StockNativeAssessmentPort | None = None
    ordinary_hosted_reviews: tuple[OrdinaryStockReviewerPort, ...] = ()
    # Existing protected owner site derives only new assess endpoints on its enrolled account.
    refresh_ordinary_assessment: Callable | None = None
    ordinary_assessment_authority: OrdinaryAssessmentAuthority | None = None
    ordinary_author_port: OpenRouterAuthorPort | None = None
    model_roster: QualifiedModelRoster | None = None
    # Owner of exact per-stage sender enrollment; may only narrow dynamic routes.
    authorize_dynamic_routes: Callable[
        [object, NativeStage, tuple[ProviderRoute, ...]], Awaitable[tuple[ProviderRoute, ...]],
    ] | None = None
    ordinary_author_resolver: Callable | None = None
    # Protected delivery ports are independent of the selected Author backend.
    delivery_ports: object | None = None
    native_stage_policies: dict | None = None
    native_managed_projects: frozenset[str] | None = None
    # Deterministic Git effects use a dedicated binding, never hosted inference.
    protected_publisher: tuple[ProviderRoute, Callable] | None = None
    publication_settlement: object | None = None
    native_terminal_port: object | None = None


def enroll_foo_openrouter_author(base, *, scope, port):
    """Append the scoped protected adapter without changing the existing roster.

    This is release composition, not installer approval, authority issuance or
    service activation. Callers must supply the independently enrolled scope
    and port; current model eligibility still comes from the normal roster.
    """
    if (type(base) is not MixedRoutingRelease or type(base.observe_owner) is not OrdinaryRouteOwner
            or type(scope) is not OrdinaryCoreAuthorScope or type(port) is not OpenRouterAuthorPort
            or scope.route != port.route or base.ordinary_author is not None
            or base.ordinary_author_port is not None or base.openrouter_catalogue is None):
        raise ValueError("Expected an exact enrolled Foo OpenRouter author")
    owner = base.observe_owner
    route = scope.route
    if (
        scope.workspace.parent != owner.workspace_root
        or (route.workspace_id, route.project_id, route.repository)
        != (owner.workspace_id, owner.project_id, owner.repository)
        or any(existing.route_id == route.route_id for existing in owner.routes)
        or any(adapter.route.route_id == route.route_id for adapter in base.discovery.adapters)
        or any(existing.route_id == route.route_id for existing, _ in base.hosted)
    ):
        raise ValueError("Enrolled Foo OpenRouter author conflicts with the existing roster")
    roles = (frozenset({"assess", "review", "publish"}) if owner.native_roles is None
             else owner.native_roles - {"author"})
    enrolled = replace(owner, routes=(*owner.routes, route), native_roles=roles)
    assessment = base.stock_assessment
    if assessment is not None:
        if assessment.owner is not owner:
            raise ValueError("Existing stock assessment owner differs from the shared roster")
        assessment = replace(assessment, owner=enrolled)
    return replace(base, observe_owner=enrolled, stock_assessment=assessment,
                   ordinary_author=scope, ordinary_author_port=port)


def bind_mixed_routing(release: MixedRoutingRelease):
    """Build the normal launcher callback from enrolled, exact routes."""
    if type(release) is not MixedRoutingRelease:
        raise ValueError("Expected enrolled mixed routing configuration")
    if release.native_terminal_port is not None and (
        release.native_managed_projects != frozenset({"UIF"}) or release.native_stage_policies is None
    ):
        raise ValueError("Native terminal owner requires the selected managed UIF edition")
    if release.publication_settlement is not None:
        from .stokowski_foo_publication_settlement import FooPublicationOnlyPorts
        if (type(release.publication_settlement) is not FooPublicationOnlyPorts
                or release.native_terminal_port is not None
                or release.native_managed_projects != frozenset({"UIF"})
                or release.native_stage_policies is None):
            raise ValueError("Expected the standalone publication-only UIF owner")
    if release.delivery_ports is not None:
        from .stokowski_foo_delivery_site import FooDeliveryPorts, compose_foo_delivery_release
        if type(release.delivery_ports) is not FooDeliveryPorts:
            raise ValueError("Expected protected independent delivery ports")

        ports = release.delivery_ports
        if ports.publication_only is not None and (ports.terminal is not None
                or release.native_terminal_port is not None or release.publication_settlement is not None):
            raise ValueError("Publication-only settlement cannot mount a Linear terminal writer")
        mount_refill = None
        if ports.refill is not None:
            from .stokowski_foo_refill import prepare_foo_release_refill
            if ((ports.terminal is None and ports.publication_only is None)
                    or ports.refill.publication_completion != (ports.publication_only is not None)
                    or type(release.observe_owner) is not OrdinaryRouteOwner
                    or release.native_managed_projects != frozenset({"UIF"})
                    or release.observe_owner.repository != "maldous/uif"):
                raise ValueError("Release refill requires the enrolled UIF terminal owner")
            mount_refill = prepare_foo_release_refill(
                ports.refill, project="UIF", repository=release.observe_owner.repository,
            )

        def install_delivery(orchestrator, publication):
            prepared = compose_foo_delivery_release(
                replace(release, delivery_ports=None), publication, ports,
            )
            installed = bind_mixed_routing(prepared)(orchestrator, publication)
            if mount_refill is not None:
                mount_refill()
            return installed

        return install_delivery
    discovery = release.discovery
    dynamic_roster = release.model_roster
    if (
        (dynamic_roster is None) != (release.authorize_dynamic_routes is None)
        or (dynamic_roster is not None and (
            type(dynamic_roster) is not QualifiedModelRoster
            or type(release.observe_owner) is not OrdinaryRouteOwner
            or not callable(release.authorize_dynamic_routes)
        ))
    ):
        raise ValueError("Dynamic model discovery requires an enrolled Native route owner")
    ports = dict(release.hosted)
    stock_author = release.stock_author
    scoped_author = release.ordinary_author_port
    dynamic_author = release.ordinary_author_resolver
    if dynamic_author is not None and (
        not callable(dynamic_author) or type(release.observe_owner) is not OrdinaryRouteOwner
        or scoped_author is not None or release.ordinary_author is not None
        or release.observe_owner.repository != "maldous/uif"
    ):
        raise ValueError("Expected the protected dynamic Foo Author owner resolver")
    if scoped_author is not None and (
        type(scoped_author) is not OpenRouterAuthorPort or release.composition is not None
        or type(release.ordinary_author) is not OrdinaryCoreAuthorScope
        or release.openrouter_catalogue is None
        or scoped_author.route != release.ordinary_author.route
        or scoped_author.route in ports
    ):
        raise ValueError("Standalone ordinary author requires the exact protected free relay")
    owner = release.observe_owner
    configured_reviewers = release.ordinary_hosted_reviews
    if type(configured_reviewers) is not tuple or any(type(port) is not OrdinaryStockReviewerPort
                                                      for port in configured_reviewers):
        raise ValueError("Expected explicit ordinary hosted review enrollment")
    reviewers = {port.route: port for port in configured_reviewers}
    if reviewers and (
        len(reviewers) != len(configured_reviewers)
        or type(stock_author) is not StockNativeAuthorPort or type(owner) is not OrdinaryRouteOwner
        or type(release.openrouter_catalogue) is not OpenRouterCatalogueReader
        or any(route not in owner.routes or route in ports or (
            route.account_sha256 == stock_author.route.account_sha256 or route.model == stock_author.route.model
        ) for route in reviewers)
    ):
        raise ValueError("Ordinary hosted review requires independent enrolled stock-author lineage")
    if release.composition is not None and type(release.composition) is not UIF1359CompositionPorts:
        raise ValueError("Expected existing protected publication composition")
    stock_assessment = release.stock_assessment
    if stock_assessment is not None:
        owner = release.observe_owner
        if (
            type(stock_assessment) is not StockNativeAssessmentPort
            or type(discovery) is not NormalProviderDiscovery
            or type(owner) is not OrdinaryRouteOwner or stock_assessment.owner is not owner
            or stock_assessment.route not in owner.routes
        ):
            raise ValueError("Stock assessment requires its enrolled native owner")
        discovery = NormalProviderDiscovery(
            (*discovery.adapters, stock_native_assessment_adapter(stock_assessment, clock=discovery.clock)),
            clock=discovery.clock, interval=discovery.interval, timeout=discovery.timeout,
            diagnostics=discovery.diagnostics,
        )
    generations = None
    refresh_assessment = release.refresh_ordinary_assessment
    seed_assessments = ()
    if refresh_assessment is not None:
        if (not callable(refresh_assessment) or release.openrouter_catalogue is None
                or type(release.observe_owner) is not OrdinaryRouteOwner):
            raise ValueError("Expected existing owner-controlled ordinary assessment enrollment")
        seed_assessments = tuple(route for route in release.observe_owner.routes
                                 if ordinary_assessment(route))
        if not seed_assessments or any(route in ports for route in seed_assessments):
            raise ValueError("Dynamic assess requires scoped ordinary—not supplied—senders")
    if release.openrouter_catalogue is not None:
        if type(release.observe_owner) is not OrdinaryRouteOwner:
            raise ValueError("Ordinary catalogue has no enrolled Core owner")
        allowed_review_routes = set(ports) | set(reviewers)
        reader_reviewers = configured_reviewers
        if release.composition is not None:
            composed_reviewer = release.composition.reviewer
            if release.ordinary_author is None or composed_reviewer.enrollment is not None:
                allowed_review_routes.add(composed_reviewer.route)
            if (release.ordinary_author is not None and composed_reviewer.enrollment is not None
                    and composed_reviewer.route not in reviewers):
                reader_reviewers += (composed_reviewer,)
        discovery = with_ordinary_openrouter_readers(
            discovery, release.openrouter_catalogue,
            tuple(r for r in release.observe_owner.routes if r not in seed_assessments),
            author_port=(release.composition.author
                         if release.ordinary_author is not None and release.composition else scoped_author),
            reviewer_ports=reader_reviewers, allowed_review_routes=allowed_review_routes,
        )
    if refresh_assessment is not None:
        if any(adapter.route in seed_assessments for adapter in discovery.adapters):
            raise ValueError("Dynamic assessment seed is already mounted as a static route")
        generations = OrdinaryAssessmentGenerations(
            discovery=discovery, catalogue=release.openrouter_catalogue,
            seed_routes=seed_assessments, resolve=refresh_assessment,
            authority=release.ordinary_assessment_authority,
        )
        discovery.diagnostics = tuple(
            generations.diagnostic if row.route_id == generations.diagnostic.route_id else row
            for row in discovery.diagnostics
        )
    observed = tuple(adapter.route for adapter in discovery.adapters)
    publisher = release.protected_publisher
    if publisher is not None and (
        type(publisher) is not tuple or len(publisher) != 2
        or type(publisher[0]) is not ProviderRoute or not callable(publisher[1])
        or publisher[0] not in observed or publisher[0] in ports
        or type(release.observe_owner) is not OrdinaryRouteOwner
        or publisher[0] not in release.observe_owner.routes
        or (publisher[0].provider, publisher[0].client, publisher[0].roles, publisher[0].repository)
           != ("github", "github", frozenset({"publish"}), "maldous/uif")
        or release.composition is not None
    ):
        raise ValueError("Git publication requires an independent enrolled protected publisher")
    if len(ports) != len(release.hosted) or any(
        type(route) is not ProviderRoute or route not in observed
        or (route.provider not in {"openrouter", "groq", "cloudflare", "openai-responses"}
            and (route.provider, route.client, route.roles, route.repository)
            != ("openai-responses-capped", "responses", frozenset({"assess"}), "maldous/uif"))
        or not route.roles <= {"assess", "author", "review"} or not callable(reserve)
        for route, reserve in ports.items()
    ):
        raise ValueError("Hosted route requires an enrolled protected reservation port")
    if stock_author is not None and (
        type(stock_author) is not StockNativeAuthorPort or stock_author.route not in observed
        or stock_author.route in ports or type(release.observe_owner) is not OrdinaryRouteOwner
        or stock_author.route not in release.observe_owner.routes
        or (stock_author.route.provider, stock_author.route.client, stock_author.route.roles)
        != ("codex", "codex", frozenset({"author"}))
    ):
        raise ValueError("Stock author requires an enrolled prepared writer route")
    if (
        stock_assessment is not None and stock_author is not None
        and stock_assessment.stock is not stock_author.stock
        and Path(stock_assessment.stock.socket_path).resolve() == Path(stock_author.stock.socket_path).resolve()
    ):
        raise ValueError("Assessment and author on one stock listener require the same reservation owner")
    guarded = release.guarded_review
    if guarded is not None and (
        type(guarded) is not GuardedNativeReviewPort or guarded.route not in observed
        or guarded.route in ports
        or type(release.observe_owner) is not OrdinaryRouteOwner
        or guarded.route not in release.observe_owner.routes
        or (guarded.route.provider, guarded.route.client, guarded.route.roles, guarded.route.repository)
        != ("codex", "codex", frozenset({"review"}), "maldous/uif")
    ):
        raise ValueError("Guarded review requires its exact enrolled native route")
    if release.composition is not None and release.composition.reviewer.route.provider == "local-review":
        raise ValueError("Mixed routing does not enroll local inference")

    scope = release.ordinary_author
    if type(release.observe_owner) is OrdinaryRouteOwner and scope is None and any(
        route.provider == "openrouter" and "author" in route.roles and route not in ports
        and dynamic_author is None
        for route in release.observe_owner.routes
    ):
        raise ValueError("Ordinary OpenRouter author transport is not enrolled")
    if scope is not None and (
        type(scope) is not OrdinaryCoreAuthorScope
        or type(release.observe_owner) is not OrdinaryRouteOwner
        or scope.workspace.parent != release.observe_owner.workspace_root
        or scope.route not in release.observe_owner.routes
        or (scoped_author is None and (
            release.composition is None or release.composition.author.route != scope.route
            or type(release.ordinary_publisher) is not GitHubPublisherExecutionBinding
            or type(release.check_requirements) is not UIFCheckRequirementsSource
        ))
    ):
        raise ValueError("Ordinary hosted author scope is not enrolled in this release")

    def install(orchestrator, publication):
        owner = release.observe_owner
        observe_options = {}
        if type(owner) is OrdinaryRouteOwner and scope is not None:
            scoped = release.composition
            observe_options = {
                "scoped_routes": ((scope.route,) if scoped_author is not None else
                                  (scoped.author.route, scoped.reviewer.route, scoped.publisher.route,
                                   scoped.source_free_publisher)),
                "issue_scope": (scope.issue_id, scope.scope_sha256, scope.workspace),
            }
        if type(owner) is OrdinaryRouteOwner:
            def owner_for(stage):
                if generations is None or type(stage) is not NativeStage or stage.role != "assess":
                    return owner
                routes = tuple(r for r in owner.routes if r not in seed_assessments)
                return replace(owner, routes=(*routes, *generations.current.routes),
                               native_roles=(owner.native_roles or frozenset()) - {"assess"})

            async def bound_owner(stage):
                return await owner_for(stage).bind(publication, **observe_options)(stage)
        else:
            bound_owner = owner
        observe = bind_provider_observer(discovery, bound_owner)
        observe_dynamic = None
        if dynamic_roster is not None:
            owner_key = (owner.workspace_id, owner.project_id, owner.repository)
            owner_scope = dict(workspace_id=owner_key[0], project_id=owner_key[1], repository=owner_key[2])

            async def observe_dynamic(stage, routes):
                enrolled = dynamic_roster.enrolled_roles(**owner_scope)
                if stage.role not in enrolled:
                    return await bound_owner(stage)
                fixed_ids = {adapter.route.route_id for adapter in discovery.adapters}
                fixed_ids.update(route.route_id for route in owner_for(stage).routes)
                candidates = tuple(route for route in routes
                                   if route.route_id not in fixed_ids and stage.role in route.roles
                                   and (route.workspace_id, route.project_id, route.repository) == owner_key)
                admitted = ()
                if candidates:
                    try:
                        supplied = await release.authorize_dynamic_routes(publication, stage, candidates)
                    except (OSError, ValueError, TypeError, Unavailable):
                        supplied = None
                    if (type(supplied) is tuple and all(type(route) is ProviderRoute
                                                       and route in candidates for route in supplied)
                            and len({route.route_id for route in supplied}) == len(supplied)):
                        admitted = supplied
                active_owner = owner_for(stage)
                delegated = (frozenset({"assess", "author", "review", "publish"})
                             if active_owner.native_roles is None else active_owner.native_roles)
                # No available model must not re-enable the old runner for a
                # dynamic-owned role. Other roles preserve existing delegation.
                scoped_owner = replace(active_owner, routes=active_owner.routes + admitted,
                                       native_roles=delegated - enrolled
                                       - {role for route in active_owner.routes for role in route.roles})
                return await scoped_owner.bind(publication, **observe_options)(stage)

        composition = release.composition
        author_port = scoped_author
        reserve_dynamic_author = (bind_dynamic_openrouter_author(orchestrator, publication, dynamic_author)
                                  if dynamic_author is not None else None)
        if scope is not None:
            endpoint = OrdinaryAuthorEndpoint(
                Path("/run/uif-ordinary-author") / scope.issue_id / "owner.sock",
                0, scope.publisher_uid, scope.issue_id, scope.scope_sha256,
            )
            if author_port is not None:
                author_port = bind_ordinary_author_port(author_port, scope, endpoint, publication)
            else:
                custody = bind_trial_publisher_custody(
                    TrialPublisherCustody(endpoint, scope.workspace, scope.route, release.ordinary_publisher),
                    publication, ordinary=True,
                )
                composition = replace(
                    composition,
                    author=bind_ordinary_author_port(composition.author, scope, endpoint, publication),
                    reviewer=bind_ordinary_reviewer_port(
                        composition.reviewer.route, shared_key_author=scope.route,
                        max_prompt_bytes=composition.reviewer.max_prompt_bytes,
                        enrollment=composition.reviewer.enrollment,
                    ),
                    publisher=replace(
                        composition.publisher,
                        publish=build_native_uif_github_publisher(
                            release.ordinary_publisher, release.check_requirements, custody,
                        ),
                    ),
                )
            retain_trial_original(
                orchestrator, publication, issue_id=scope.issue_id, workspace=scope.workspace,
                scope=scope.scope_sha256, route=scope.route, ordinary=True,
            )

        async def configured(stage):
            if observe_dynamic is not None:
                # The installed roster handles ordinary pooled roles. Preserve
                # native-only effect preflight for other explicitly delegated roles.
                result = await observe_dynamic(stage, ())
            else:
                result = await observe(stage)
            return NativeRunner.CONFIGURED if result is NativeRunner.CONFIGURED else None

        async def reserve(stage, choice, review=None):
            route = choice.route
            if publisher is not None and route == publisher[0]:
                return await publisher[1](stage, choice, review)
            if stage.role == "review":
                if (stage.permission_mode != "plan" or type(review) is not NativeReviewReservation
                        or review.stage != stage):
                    return None
                try:
                    retained = json.loads(review.author_settlement_json)
                    author = _recorded_author_route(retained["provider_receipt"])
                except (ValueError, KeyError, TypeError, Unavailable):
                    return None
                request = choice.observation.request
                epoch = request.openrouter_author_credential_epoch_sha256
                if epoch is not None:
                    try:
                        author_offer = ExactOpenRouterOffer(**retained["provider_receipt"]["openrouter_offer"])
                    except (ValueError, KeyError, TypeError):
                        return None
                    if (
                        (author.provider, author.client, author.roles, author.credential_epoch_sha256)
                        != ("openrouter", "opencode", frozenset({"author"}), epoch)
                        or (author_offer.model, author_offer.role) != (author.model, "author")
                    ):
                        return None
                if (author.workspace_id, author.project_id, author.repository,
                    author.account_sha256, author.model) != (
                    request.key.workspace_id, request.key.project_id, request.repository,
                    request.author_account_sha256, request.author_model,
                ):
                    return None
            if stage.role == "review" and guarded is not None and route == guarded.route:
                if author.provider == "codex" and not await asyncio.to_thread(
                    retained_stock_author_proof, retained, author, stage, json.loads(review.checkpoint_json),
                ):
                    return None
                return await reserve_guarded_native_review(publication, stage, choice, review, guarded)
            if stage.role == "author" and stock_author is not None and route == stock_author.route:
                return await reserve_stock_native_author(stage, choice, stock_author)
            if stage.role == "review" and route in reviewers:
                return await reserve_ordinary_stock_openrouter_review(
                    stage, choice, review, publication=publication, author_port=stock_author, reviewer=reviewers[route],
                )
            if stage.role == "assess" and stock_assessment is not None and route == stock_assessment.route:
                return await reserve_stock_native_assessment(stage, choice, stock_assessment)
            if (route.provider, route.client) == ("codex", "codex") and stage.role != "publish":
                return ReservedSender(
                    stage, route.route_id, route.client, route.model,
                    choice.observation.request.operation_id, None,
                )
            if (
                release.openrouter_catalogue is not None and route.provider == "openrouter"
                and stage.role == "assess" and route.roles == frozenset({"assess"})
                and (route in generations.current.routes if generations is not None
                     else route in release.observe_owner.routes)
                and type(choice.observation.openrouter_offer) is ExactOpenRouterOffer
            ):
                return await reserve_ordinary_openrouter_assessment(stage, choice, review)
            if route in ports:
                sender = await ports[route](stage, choice, review)
                if sender is not None and (type(sender) is not ReservedSender or sender.invoke is None):
                    raise ValueError("Protected hosted port must reserve its exact sender")
                return sender
            if reserve_dynamic_author is not None and (stage.role, route.provider) == ("author", "openrouter"):
                return await reserve_dynamic_author(stage, choice)
            if author_port is not None and route == scope.route:
                offer = choice.observation.openrouter_offer
                if (
                    (stage.issue_id, stage.issue_identifier, stage.scope_sha256, stage.workspace)
                    != (scope.issue_id, scope.identifier, scope.scope_sha256, scope.workspace)
                    or (stage.stage, stage.role) != ("investigate", "author")
                    or stage.permission_mode not in {"auto", "workspace-write"}
                    or type(offer) is not ExactOpenRouterOffer
                    or (offer.model, offer.role, offer.provider_slug)
                    != (route.model, "author", author_port.admission_route.upstream)
                ):
                    return None
                return await reserve_openrouter_author_sender(stage, choice, port=author_port)
            if composition is not None:
                if scope is not None and route == scope.route:
                    offer = choice.observation.openrouter_offer
                    if type(offer) is not ExactOpenRouterOffer or (
                        offer.model, offer.role, offer.provider_slug,
                    ) != (route.model, "author", composition.author.admission_route.upstream):
                        return None
                return await reserve_uif1359_sender(
                    stage, choice, review, publication=publication, ports=composition,
                )
            return None

        if dynamic_roster is None:
            install_provider_roster(
                orchestrator, publication, discovery, observe, reserve, configured,
                pooled_lifecycle_roles=("assess", "publish"),
                **({"stage_policies": release.native_stage_policies}
                   if release.native_stage_policies is not None else {}),
                **({"managed_projects": release.native_managed_projects}
                   if release.native_managed_projects is not None else {}),
            )
        else:
            def select_dynamic_sender(stage, route):
                if reserve_dynamic_author is not None and (stage.role, route.provider) == ("author", "openrouter"):
                    return reserve
                return None

            dynamic_roster.install(
                orchestrator, publication, discovery, observe_dynamic, reserve, configured,
                pooled_lifecycle_roles=("assess", "publish"),
                **({"stage_policies": release.native_stage_policies}
                   if release.native_stage_policies is not None else {}),
                **({"managed_projects": release.native_managed_projects}
                   if release.native_managed_projects is not None else {}),
                **({"resolve_dynamic_sender": select_dynamic_sender} if reserve_dynamic_author is not None else {}),
            )
        if guarded is not None:
            install_guarded_review_recovery(orchestrator, publication, guarded)
        if reviewers:
            from .stokowski_ordinary_hosted_review_recovery import install_ordinary_hosted_review_recovery

            install_ordinary_hosted_review_recovery(
                orchestrator, publication, reviewers=tuple(reviewers.values()), author_port=stock_author,
            )
        if type(release.observe_owner) is OrdinaryRouteOwner and release.observe_owner.repository == "maldous/uif":
            install_prepared_author(
                orchestrator, publication, project="UIF",
                admits_source=(
                    replace(owner, native_roles=(owner.native_roles or frozenset()) | {"author"})
                    .admits_prepared_source if dynamic_roster is not None
                    and "author" in dynamic_roster.enrolled_roles(**owner_scope)
                    else owner.admits_prepared_source
                ),
            )
        if release.publication_settlement is not None:
            from .stokowski_foo_publication_settlement import install_foo_publication_only_mode

            install_foo_publication_only_mode(orchestrator.Orchestrator, publication, release.publication_settlement)
        elif (release.native_terminal_port is not None
                or release.native_stage_policies is not None
                and release.native_managed_projects == frozenset({"UIF"})):
            from .stokowski_native_terminal_settlement import install_native_terminal_settlement

            def admits_terminal(owner, issue):
                attempt = owner.running.get(issue.id)
                record = getattr(attempt, "settlement_record", None)
                if type(record) is not dict:
                    return False
                policy = release.native_stage_policies.get(record.get("state"))
                return (getattr(policy, "role", None) == "publish"
                        and getattr(policy, "legacy", True) is False)

            install_native_terminal_settlement(
                orchestrator.Orchestrator, publication, release.native_terminal_port,
                resolve_linear_state=getattr(orchestrator, "_resolve_linear_state_name", None),
                selected_project="UIF", selected_repository="maldous/uif",
                admits_issue=admits_terminal,
            )

    return install
