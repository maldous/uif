"""Typed hosted stage registrations for the protected ordinary native release."""

from dataclasses import replace
import re

from .native_model_adapter import Unavailable
from .provider_pool import ProviderRoute
from .stokowski_native_author_receipt import AuthorCaptureAuthority
from .stokowski_trial_author_transport import (
    OrdinaryAuthorEndpoint, TrialAuthorOriginal, bind_trial_author_client,
)
from .stokowski_trial_core_binding import OrdinaryCoreAuthorScope
from .stokowski_trial_hosted_site import ordinary_endpoint
from .stokowski_ordinary_openrouter import exact_free_model
from .stokowski_uif1359_composition import LocalReviewerPort, OpenRouterAuthorPort


def bind_ordinary_author_port(port, scope, endpoint, publication):
    """Bind a previously enrolled free route to its exact protected receiver."""
    if (
        type(port) is not OpenRouterAuthorPort or type(scope) is not OrdinaryCoreAuthorScope
        or type(endpoint) is not OrdinaryAuthorEndpoint or scope.route != port.route
        or (endpoint.issue_id, endpoint.scope_sha256, endpoint.client_uid)
        != (scope.issue_id, scope.scope_sha256, scope.publisher_uid)
    ):
        raise ValueError("Ordinary author port and protected enrollment differ")
    invoke = bind_trial_author_client(endpoint, timeout=port.transport.timeout_seconds)

    async def original(call):
        stage, turn = call.stage, call.turn
        if (
            (stage.issue_id, stage.issue_identifier, stage.scope_sha256, stage.workspace,
             stage.stage, stage.role)
            != (scope.issue_id, scope.identifier, scope.scope_sha256, scope.workspace,
                "investigate", "author")
            or stage.permission_mode not in {"auto", "workspace-write"}
            or (turn.issue_id, turn.run, turn.attempt, turn.runner, turn.model)
            != (stage.issue_id, stage.run, stage.attempt, scope.route.client, scope.route.model)
            or not callable(call.assert_current)
        ):
            raise Unavailable("Ordinary author lost its current prepared issue custody")
        await call.assert_current()
        return TrialAuthorOriginal(stage.issue_id, stage.scope_sha256, stage.run, stage.attempt, turn.invocation)

    async def authority(call):
        current = await original(call)
        record = publication._read_working_source(scope.workspace)
        selection = record.get("selection")
        if (
            (record.get("phase"), record.get("issue_id"), record.get("scope_sha256"), record.get("run"))
            != ("prepared", current.issue_id, current.scope_sha256, current.run)
            or type(selection) is not dict
            or (selection.get("repo"), selection.get("ref")) != ("maldous/uif", "refs/heads/develop")
            or not re.fullmatch(r"[0-9a-f]{40}", str(selection.get("commit", "")))
        ):
            raise Unavailable("Ordinary author has no matching prepared source")
        await call.assert_current()
        return AuthorCaptureAuthority(
            selection["commit"], scope.approved_paths, current.invocation,
            workspace_exclusive=True, sandbox_workspace_write=True,
        )

    async def execute(call, command):
        if command.permission_mode not in {"auto", "workspace-write"} or command.workspace != scope.workspace:
            raise Unavailable("Ordinary hosted author requires the fenced writable mode")
        return await invoke(await original(call), call.prompt)

    return replace(port, source_authority=authority, execute_original=execute)


def bind_ordinary_reviewer_port(route, *, shared_key_author, max_prompt_bytes):
    """Keep exact candidate review with the native composition."""
    if (
        type(route) is not ProviderRoute
        or (route.repository, route.provider, route.client, route.roles)
        != ("maldous/uif", "openrouter", "opencode", frozenset({"review"}))
        or not exact_free_model(route.model)
        # This socket uses the same pinned key as the ordinary author worker.
        # Configuration cannot turn that into a distinct billing principal.
        or type(shared_key_author) is not ProviderRoute
        or shared_key_author.provider != "openrouter"
        or (route.account_sha256, route.credential_epoch_sha256)
        != (shared_key_author.account_sha256, shared_key_author.credential_epoch_sha256)
        or type(max_prompt_bytes) is not int or not 0 < max_prompt_bytes <= 65536
    ):
        raise ValueError("Expected the enrolled ordinary hosted reviewer route")
    return LocalReviewerPort(route, ordinary_endpoint("review"), max_prompt_bytes)


def ordinary_openrouter_adapter(route, *, catalogue, account, clock, author_port=None):
    """Project refreshed catalogue and protected account evidence into a role."""
    from uif.provider_discovery import Adapter
    from uif.provider_pool import RouteAvailability
    from uif.handoff_store import digest
    from uif.stokowski_ordinary_openrouter import exact_openrouter_offers

    if (
        type(route) is not ProviderRoute or route.provider != "openrouter"
        or route.client != "opencode" or not exact_free_model(route.model)
        or type(route.roles) is not frozenset or len(route.roles) != 1
        or not route.roles <= {"assess", "author", "review"}
        or not all(callable(callback) for callback in (catalogue, account, clock))
    ):
        raise ValueError("Ordinary OpenRouter adapter requires exact role enrollment")
    role = next(iter(route.roles))
    if role == "author" and (
        type(author_port) is not OpenRouterAuthorPort or author_port.route != route
        or digest(author_port.adapter_route) != route.adapter_route_sha256
    ):
        raise ValueError("Ordinary author offer requires its separately enrolled write port")

    def endpoint_matches(offer):
        if offer.model != route.model:
            return False
        if role == "author":
            return offer.provider_slug == author_port.admission_route.upstream
        return digest({
            "model": offer.model, "canonical": offer.canonical, "upstream": offer.upstream,
            "provider_slug": offer.provider_slug, "endpoint_id": offer.endpoint_id, "role": role,
        }) == route.adapter_route_sha256

    async def read():
        offers = exact_openrouter_offers(catalogue() or {}, role=role, now=clock())
        candidates = [offer for offer in offers if endpoint_matches(offer)]
        if len(candidates) != 1:
            return None
        offer = candidates[0]
        row = await account(offer)
        return (offer, row) if type(row) is dict else None

    def project(evidence, request):
        offer, row = evidence
        if (
            (row.get("model"), row.get("canonical"), row.get("endpoint_id"),
             row.get("provider_slug"), row.get("upstream"), row.get("role"))
            != (offer.model, offer.canonical, offer.endpoint_id, offer.provider_slug, offer.upstream, role)
            or row.get("same_key") is not True or row.get("zero_cap") is not True
            or row.get("credential_epoch_sha256") != route.credential_epoch_sha256
            or type(row.get("remaining")) is not int or row["remaining"] < 0
            or type(row.get("observed_at")) not in (int, float)
            or type(row.get("expires_at")) not in (int, float)
            or not offer.observed_at <= row["observed_at"] <= clock() < min(offer.expires_at, row["expires_at"])
        ):
            return None
        return RouteAvailability(
            route, request, "available" if row["remaining"] else "hard-quota",
            row["observed_at"], min(offer.expires_at, row["expires_at"]), digest(row),
            True, True, row["remaining"] > 0, openrouter_offer=offer,
        )

    return Adapter(route, read, project)


async def reserve_ordinary_openrouter_assessment(stage, choice, review=None):
    from uif.stokowski_native_provider_runner import ReservedSender
    from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
    from uif.stokowski_trial_hosted_transport import bind_hosted_trial_sender
    from dataclasses import replace
    import json

    route = choice.route
    offer = choice.observation.openrouter_offer
    if (
        review is not None or (stage.stage, stage.role, stage.permission_mode) != ("assess", "assess", "plan")
        or type(offer) is not ExactOpenRouterOffer or (offer.model, offer.role) != (route.model, "assess")
    ):
        return None
    operation = choice.observation.request.operation_id
    sender = bind_hosted_trial_sender(ordinary_endpoint("assess"), route, "assess", ordinary_offer=offer)

    async def assess(call):
        result = await sender(call)
        try:
            body = json.loads(result.text)
        except ValueError:
            from uif.native_model_adapter import UnconfirmedTurn

            raise UnconfirmedTurn("Ordinary hosted assessment did not return the native report") from None
        return replace(result, text="```json\n" + json.dumps(body) + "\n```")

    return ReservedSender(stage, route.route_id, route.client, route.model, operation, assess)


def with_ordinary_openrouter_readers(discovery, reader, routes, *, author_port=None):
    """Mount metadata and protected account readers in the existing poll."""
    from uif.openrouter_catalogue import OpenRouterCatalogueReader
    from uif.provider_discovery import NormalProviderDiscovery
    from uif.stokowski_trial_hosted_transport import bind_hosted_account_reader

    if type(reader) is not OpenRouterCatalogueReader or type(discovery) is not NormalProviderDiscovery:
        raise ValueError("Ordinary OpenRouter readers require the native discovery lifecycle")
    name = "ordinary-openrouter-catalogue"
    existing = {adapter.route.route_id for adapter in discovery.adapters}
    adapters = []
    for route in routes:
        scoped_author = type(author_port) is OpenRouterAuthorPort and route == author_port.route
        if route.provider != "openrouter" or (
            not scoped_author and route.roles not in (frozenset({"assess"}), frozenset({"review"}))
        ):
            continue
        if route.route_id in existing:
            raise ValueError("Ordinary OpenRouter role cannot reuse a different account reader")
        endpoint = ordinary_endpoint("assess" if scoped_author else next(iter(route.roles)))

        async def account(offer, endpoint=endpoint):
            return await bind_hosted_account_reader(endpoint, offer=offer)()

        adapters.append(ordinary_openrouter_adapter(
            route, catalogue=lambda: composed.observed(name), account=account, clock=discovery.clock,
            author_port=author_port if scoped_author else None,
        ))
    composed = NormalProviderDiscovery(
        (*discovery.adapters, *adapters), clock=discovery.clock, interval=discovery.interval,
        timeout=discovery.timeout, diagnostics=(*discovery.diagnostics, reader.metadata_adapter(name)),
    )
    return composed
