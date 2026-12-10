"""Inject an exact UIF-1359 provider composition at the native runner seam.

This is deliberately a source-only composition.  Callers supply fresh route
observations, qualified transports and Core-owned review lineage.  It neither
discovers a provider, reads credentials, calls a network itself, nor installs a
production roster.  A sender owns one selected operation; after a send begins,
uncertainty is propagated rather than retried or substituted.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime
import hashlib
import json
import re
from typing import Awaitable, Callable

from .native_model_adapter import (
    ModelResult,
    OpenCodeOriginalSelection,
    OpenCodeProcess,
    OpenCodeTransport,
    Unavailable,
    run_opencode_turn,
)
from .opencode_admission import FreeEvidence, Route, admissible
from .provider_pool import PoolSelection, ProviderRoute, RouteAvailability
from .handoff_store import digest
from .stokowski_llamacpp_sender import LlamaCppSender
from .stokowski_hosted_readonly import HostedReadOnlySender
from .stokowski_trial_hosted_transport import (
    OrdinaryHostedEndpoint, OrdinaryHostedReviewBinding, bind_hosted_trial_sender,
)
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_local_candidate_review import (
    AuthorArtifactBinding,
    LocalCandidateReview,
    ReviewContext,
    SourceFreeReceipt,
)
from .stokowski_native_author_receipt import (
    AuthorCaptureAuthority,
    capture_author_postimage,
    prepare_author_workspace,
    restore_native_author_receipt,
    verify_author_candidate,
)
from .stokowski_native_git_publisher import (
    NativeGitPublisherSender,
    ProtectedPublisher,
    register_native_git_publication,
)
from .stokowski_native_provider_runner import (
    ModelCall,
    NativeReviewReservation,
    NativeStage,
    ReservedSender,
    install_provider_roster,
)
from .stokowski_native_source_free_publisher import register_native_source_free_publication
from .stokowski_native_stock_author import StockNativeAuthorPort, retained_stock_author_proof


OpenCodeExecutor = Callable[[object], Awaitable[OpenCodeProcess]]
_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class OpenRouterAuthorPort:
    """An exact prequalified OpenRouter route, supplied at reservation time."""

    route: ProviderRoute
    admission_route: Route
    evidence_for: Callable[[RouteAvailability], Awaitable[FreeEvidence | None]]
    clock: Callable[[], datetime]
    observed_binary_sha256: str
    observed_configuration_sha256: str
    transport: OpenCodeTransport
    execute: OpenCodeExecutor
    max_output_tokens: int
    submitted_model: str
    resolved_model: str
    adapter_route: dict
    source_authority: Callable[[ModelCall], Awaitable[AuthorCaptureAuthority]] | None = None
    writable_stage: NativeStage | None = None
    is_writable_stage: Callable[[NativeStage], bool] | None = None
    execute_original: Callable[[ModelCall, object], Awaitable[OpenCodeProcess]] | None = None


@dataclass(frozen=True)
class LocalReviewerPort:
    """A tool-free reviewer whose source-free lineage is owned by Core."""

    route: ProviderRoute
    sender: LlamaCppSender | HostedReadOnlySender | OrdinaryHostedEndpoint
    max_prompt_bytes: int
    enrollment: OrdinaryHostedReviewBinding | None = None


@dataclass(frozen=True)
class ProtectedPublisherPort:
    """The normal protected publisher port; it remains authoritative for Git."""

    route: ProviderRoute
    publish: ProtectedPublisher


@dataclass(frozen=True)
class EnrolledAuthorLineage:
    """A protected owner resolves the exact sealed author, independently of selection.

    This is not catalogue evidence or a writable grant. The normal native
    workspace receipt and candidate checks below remain required for review.
    """

    route: ProviderRoute


@dataclass(frozen=True)
class UIF1359CompositionPorts:
    """All route descriptors are injected; this object is not a static roster."""

    author: OpenRouterAuthorPort
    reviewer: LocalReviewerPort
    publisher: ProtectedPublisherPort
    source_free_publisher: ProviderRoute | None = None


def _operation(choice: object, route: ProviderRoute) -> str:
    if (
        type(choice) is not PoolSelection
        or choice.route != route
        or type(choice.observation) is not RouteAvailability
        or choice.observation.route != route
        or type(choice.observation.request.operation_id) is not str
        or not choice.observation.request.operation_id
    ):
        raise Unavailable("Selected provider route has no exact operation binding")
    return choice.observation.request.operation_id


def _author_port_identity_matches(port: OpenRouterAuthorPort, route: ProviderRoute) -> bool:
    admission = port.admission_route
    transport = port.transport
    return (
        type(port) is OpenRouterAuthorPort
        and type(route) is ProviderRoute
        and route == port.route
        and (route.provider, route.client) == ("openrouter", "opencode")
        and "author" in route.roles
        and type(admission) is Route
        and (admission.provider, admission.model) == (route.provider, route.model)
        and callable(port.evidence_for)
        and callable(port.clock)
        and type(transport) is OpenCodeTransport
        and (transport.provider, transport.model, transport.account)
        == (admission.provider, admission.model, admission.account)
        and callable(port.execute)
        and (port.source_authority is None or callable(port.source_authority))
        and isinstance(port.submitted_model, str)
        and isinstance(port.resolved_model, str)
        and (route.model, admission.model, transport.model) == (port.submitted_model,) * 3
        and type(port.adapter_route) is dict
        and port.adapter_route == {
            "schema": "uif.openrouter-author-route/1",
            "provider": "openrouter",
            "upstream": admission.upstream,
            "endpoint": transport.endpoint,
            "submitted_model": port.submitted_model,
            "historical_resolved_model": port.resolved_model,
            "provider_id": transport.provider_id,
            "configuration_sha256": transport.configuration_sha256,
        }
        and route.adapter_route_sha256 == digest(port.adapter_route)
        and route.account_sha256 == digest({"provider": "openrouter", "account": admission.account})
    )


def _author_port_matches(port: OpenRouterAuthorPort, stage: NativeStage, route: ProviderRoute) -> bool:
    return (
        type(stage) is NativeStage
        and (stage.stage, stage.role) == ("investigate", "author")
        and _author_port_identity_matches(port, route)
        and (stage.permission_mode == "plan" or (
            stage.permission_mode in {"auto", "workspace-write"} and port.source_authority is not None
        ))
    )


def _reviewer_port_matches(port: LocalReviewerPort, stage: NativeStage, route: ProviderRoute) -> bool:
    sender = port.sender
    return (
        type(port) is LocalReviewerPort
        and type(route) is ProviderRoute
        and route == port.route
        and (stage.stage, stage.role, stage.permission_mode)
        == ("independent-review", "review", "plan")
        and (
            (type(sender) is LlamaCppSender and route.client == "llama.cpp")
            or (type(sender) is HostedReadOnlySender and sender.route == route)
            or (type(sender) is OrdinaryHostedEndpoint and sender.role == "review")
        )
        and (type(sender) is OrdinaryHostedEndpoint or (sender.model, sender.role) == (route.model, "review"))
        and type(port.max_prompt_bytes) is int
        and 0 < port.max_prompt_bytes <= 65536
    )


def _publisher_port_matches(port: ProtectedPublisherPort, stage: NativeStage, route: ProviderRoute) -> bool:
    return (
        type(port) is ProtectedPublisherPort
        and type(route) is ProviderRoute
        and route == port.route
        and (stage.stage, stage.role) == ("publish", "publish")
        and callable(port.publish)
    )


async def reserve_openrouter_author_sender(stage, choice, *, port):
    """Reserve only the selected existing OpenRouter author original."""
    route = choice.route if type(choice) is PoolSelection else None
    if type(route) is not ProviderRoute or type(port) is not OpenRouterAuthorPort:
        return None
    if not _author_port_matches(port, stage, route):
        return None
    operation = _operation(choice, route)
    evidence = await port.evidence_for(choice.observation)
    if not admissible(
        port.admission_route, evidence, now=port.clock(),
        observed_binary_sha256=port.observed_binary_sha256,
        observed_configuration_sha256=port.observed_configuration_sha256,
    ):
        return None

    async def invoke(call: ModelCall) -> ModelResult:
        if call.stage != stage or call.assert_current is None:
            raise Unavailable("OpenRouter author call lost native custody")
        # Core records its provider intent only after its own current-stage
        # fence.  Recheck immediately before the one admitted process call.
        await call.assert_current()
        author_stage = stage
        if stage.permission_mode == "plan" and (
            port.writable_stage == stage
            or (port.is_writable_stage is not None and port.is_writable_stage(stage))
        ):
            if port.source_authority is None:
                raise Unavailable("Writable source authority is unavailable")
            author_stage = replace(stage, permission_mode="workspace-write")
        prepared = None
        if author_stage.permission_mode in {"auto", "workspace-write"}:
            authority = await port.source_authority(call)
            prepared = await prepare_author_workspace(
                stage.workspace, author_stage, call.turn, route, authority, call.assert_current,
                max_file_bytes=1024 * 1024,
            )
        async def execute(command):
            if port.execute_original is not None:
                return await port.execute_original(call, command)
            return await port.execute(command)

        result = await run_opencode_turn(
            call.turn,
            original=call.turn,
            selected=(route.client, route.model),
            route=port.admission_route,
            evidence=evidence,
            now=port.clock(),
            observed_binary_sha256=port.observed_binary_sha256,
            observed_configuration_sha256=port.observed_configuration_sha256,
            prompt=call.prompt,
            max_output_tokens=port.max_output_tokens,
            transport=port.transport,
            permission_mode=author_stage.permission_mode,
            workspace=stage.workspace,
            original_selection=None,
            execute=execute,
        )
        if prepared is not None:
            receipt = await capture_author_postimage(prepared, result, call.assert_current)
            result = replace(result, author_receipt=receipt)
        return result

    return ReservedSender(stage, route.route_id, route.client, route.model, operation, invoke)


async def reserve_uif1359_sender(
    stage: NativeStage,
    choice: PoolSelection,
    review: NativeReviewReservation | None,
    *,
    publication: object,
    ports: UIF1359CompositionPorts,
) -> ReservedSender | None:
    """Return a sender only for one already-selected, exact qualified route.

    ``provider_pool_reserver`` decides whether another currently qualified route
    may be tried after this function returns ``None``.  This function never
    catches a started transport result, so ``UnconfirmedTurn`` stays bound to
    the original operation and cannot trigger a fallback.
    """

    if type(stage) is not NativeStage or type(ports) is not UIF1359CompositionPorts:
        raise Unavailable("UIF-1359 composition inputs are invalid")
    route = choice.route if type(choice) is PoolSelection else None
    if type(route) is not ProviderRoute:
        raise Unavailable("UIF-1359 composition requires a selected route")

    if stage.role == "author":
        return await reserve_openrouter_author_sender(stage, choice, port=ports.author)

    if stage.role == "review":
        port = ports.reviewer
        if not _reviewer_port_matches(port, stage, route):
            return None
        if type(review) is not NativeReviewReservation or review.stage != stage:
            return None
        operation = _operation(choice, route)

        async def current(call: ModelCall) -> ReviewContext:
            return await native_review_context(
                publication, call, review, choice.observation, ports.author,
            )

        sender = port.sender
        if type(sender) is OrdinaryHostedEndpoint:
            offer = choice.observation.openrouter_offer
            if (type(offer) is not ExactOpenRouterOffer or (offer.model, offer.role) != (route.model, "review")
                    or type(port.enrollment) is not OrdinaryHostedReviewBinding or port.enrollment.route != route):
                return None
            sender = bind_hosted_trial_sender(sender, route, "review", ordinary_offer=offer, enrollment=port.enrollment)
        review_sender = LocalCandidateReview(
            publication, current, sender, port.max_prompt_bytes,
        )
        return ReservedSender(
            stage, route.route_id, route.client, route.model, operation, review_sender,
        )

    if stage.role == "publish":
        operation = _operation(choice, route)
        if route == ports.source_free_publisher and (route.provider, route.client) == ("native", "native"):
            try:
                sender = register_native_source_free_publication(
                    stage, runner=route.client, model=route.model, publication=publication,
                )
            except (KeyError, OSError, TypeError, ValueError):
                return None
            if sender.turn.invocation != operation:
                return None
            return ReservedSender(stage, route.route_id, route.client, route.model, operation, sender)

        port = ports.publisher
        if not _publisher_port_matches(port, stage, route):
            return None
        try:
            registered = register_native_git_publication(
                stage, runner=route.client, model=route.model, publication=publication,
            )
        except (KeyError, OSError, TypeError, ValueError):
            return None
        if registered.operation != operation:
            return None
        return ReservedSender(
            stage, route.route_id, route.client, route.model, operation,
            NativeGitPublisherSender(registered, publication, port.publish),
        )

    return None


def _json_object(raw: bytes, label: str) -> dict:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, UnicodeDecodeError):
        raise Unavailable(f"Native {label} is not valid JSON") from None
    if type(value) is not dict:
        raise Unavailable(f"Native {label} is not an object")
    return value


def _recorded_author_route(receipt: object) -> ProviderRoute:
    """Reconstruct the author route only from Core's sealed settlement."""
    if type(receipt) is not dict or type(receipt.get("selected_route")) is not dict:
        raise Unavailable("Settled author route is unavailable")
    selected = receipt["selected_route"]
    if set(selected) != {
        "route_id", "provider", "client", "model", "client_build_sha256",
        "account_sha256", "credential_epoch_sha256", "adapter_route_sha256",
        "workspace_id", "project_id", "repository", "roles",
    } or type(selected["roles"]) is not list:
        raise Unavailable("Settled author route is incomplete")
    try:
        route = ProviderRoute(**{**selected, "roles": frozenset(selected["roles"])})
    except (TypeError, ValueError):
        raise Unavailable("Settled author route is malformed") from None
    if (
        (receipt.get("route_id"), receipt.get("client"), receipt.get("model"), receipt.get("role"))
        != (route.route_id, route.client, route.model, "author")
        or not all(_HEX64.fullmatch(value) for value in (
            route.client_build_sha256, route.account_sha256,
            route.credential_epoch_sha256, route.adapter_route_sha256,
        ))
        or "author" not in route.roles
    ):
        raise Unavailable("Settled author route aliases its receipt")
    return route


def _retained_source_free_artifact(settlement: dict) -> bytes:
    """Use one Core-retained author artifact, never a caller-supplied alias."""
    result = settlement.get("result_text")
    if type(result) is str and result.strip():
        return result.encode("utf-8")
    report = settlement.get("report")
    if type(report) is dict:
        try:
            return json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError):
            pass
    raise Unavailable("Settled author has no retained source-free artifact")


async def native_review_context(
    publication: object,
    call: ModelCall,
    review: NativeReviewReservation,
    review_receipt: RouteAvailability,
    author_port: OpenRouterAuthorPort | StockNativeAuthorPort | EnrolledAuthorLineage,
) -> ReviewContext:
    """Derive candidate and writer lineage from protected Core settlement bytes."""
    if type(call) is not ModelCall or type(review) is not NativeReviewReservation:
        raise Unavailable("Native review inputs are unavailable")
    if (
        call.stage != review.stage
        or (call.stage.role, call.stage.permission_mode) != ("review", "plan")
        or type(review_receipt) is not RouteAvailability
        or review_receipt.route.client != call.turn.runner
    ):
        raise Unavailable("Native review inputs do not match the stage")
    await review.assert_current()
    checkpoint = _json_object(review.checkpoint_json, "review checkpoint")
    settlement = _json_object(review.author_settlement_json, "author settlement")
    comments = json.loads(review.comments_json)
    authority = _json_object(review.authority_json, "review authority")
    issue, stage = review.issue, review.stage
    expected_checkpoint = {
        "issue": issue.identifier, "issue_id": issue.id,
        "state": stage.stage, "run": stage.run,
        "scope_sha256": stage.scope_sha256, "invocation": checkpoint.get("invocation"),
        "human_context_sha256": publication.human_context(comments),
    }
    if type(comments) is not list or authority.get("role") != "review":
        raise Unavailable("Core review authority is unavailable")
    if type(getattr(issue, "id", None)) is not str or type(getattr(issue, "identifier", None)) is not str:
        raise Unavailable("Core review issue identity is unavailable")
    if publication.scope(issue) != stage.scope_sha256:
        raise Unavailable("Core scope changed before review")
    if any(checkpoint.get(name) != value for name, value in expected_checkpoint.items()):
        raise Unavailable("Core checkpoint does not bind the current review")
    if not isinstance(checkpoint["invocation"], str) or not _HEX32.fullmatch(checkpoint["invocation"]):
        raise Unavailable("Core checkpoint has no exact invocation")
    receipt = settlement.get("provider_receipt")
    author_route = _recorded_author_route(receipt)
    stock_author = type(author_port) is StockNativeAuthorPort
    if stock_author:
        if author_route != author_port.route or checkpoint.get("kind") != "git":
            raise Unavailable("Settled stock writer does not bind this Git candidate")
    elif type(author_port) is EnrolledAuthorLineage:
        if author_port.route != author_route or author_route.provider == "codex":
            raise Unavailable("Settled author route is not the enrolled author identity")
    elif type(author_port) is not OpenRouterAuthorPort or not _author_port_identity_matches(author_port, author_route):
        raise Unavailable("Settled author route is not the enrolled author identity")
    if (
        settlement.get("issue_id") != issue.id
        or settlement.get("identifier") != issue.identifier
        or settlement.get("scope_sha256") != stage.scope_sha256
        or settlement.get("run") != stage.run
        or settlement.get("kind") != "worker"
        or settlement.get("phase") != "complete"
        or settlement.get("target") != stage.stage
        or settlement.get("report_posted") is not True
        or type(settlement.get("session_id")) is not str
        or not settlement["session_id"]
        or receipt.get("session_id") != settlement["session_id"]
        or type(receipt.get("invocation")) is not str
        or not _HEX32.fullmatch(receipt["invocation"])
    ):
        raise Unavailable("Settled author receipt does not bind this review")
    if checkpoint.get("kind") == "git":
        raw_writer = receipt.get("author_workspace_receipt")
        if type(raw_writer) is not str or not raw_writer.isascii():
            raise Unavailable("Sealed Git candidate lacks the actual author's workspace receipt")
        repo, base, _origin = publication.target(authority)
        if (checkpoint.get("repo"), checkpoint.get("base")) != (repo, base):
            raise Unavailable("Sealed Git candidate does not match current review authority")
        writer = restore_native_author_receipt(
            raw_writer.encode("ascii"), route=author_route, operation=receipt["invocation"],
            session_id=receipt["session_id"],
        )
        settled_attempt = settlement.get("attempt")
        if "attempt" not in settlement or (settled_attempt is not None and type(settled_attempt) is not int):
            raise Unavailable("Sealed Git candidate lacks the settled writer attempt")
        if (settled_attempt if settled_attempt is not None else 0) != writer.attempt:
            raise Unavailable("Sealed Git candidate does not match the settled writer attempt")
        if stock_author:
            if not await asyncio.to_thread(retained_stock_author_proof, settlement, author_route, stage, checkpoint):
                raise Unavailable("Sealed Git candidate lacks the enrolled stock writer proof")
        else:
            await asyncio.to_thread(verify_author_candidate, stage.workspace, stage, author_route, writer, checkpoint)
        await review.assert_current()
        lineage = AuthorArtifactBinding(writer.operation, checkpoint["invocation"], checkpoint["candidate"])
        return ReviewContext(issue, comments, authority, checkpoint, settlement, author_route, review_receipt, lineage)
    if checkpoint != {**expected_checkpoint, "kind": "source-free", "candidate": issue.id}:
        raise Unavailable("Core source-free checkpoint does not bind the current review")
    artifact = _retained_source_free_artifact(settlement)
    artifact_sha256 = hashlib.sha256(artifact).hexdigest()
    source_free = SourceFreeReceipt(
        issue.id, stage.scope_sha256, stage.run, receipt["invocation"], artifact_sha256, artifact,
    )
    lineage = AuthorArtifactBinding(receipt["invocation"], checkpoint["invocation"], artifact_sha256)
    return ReviewContext(
        issue, comments, authority, checkpoint, settlement, author_route,
        review_receipt, lineage, source_free,
    )


def install_uif1359_provider_composition(
    orchestrator: object,
    publication: object,
    discovery: object,
    observe: object,
    reserve_other_role: object,
    ports: UIF1359CompositionPorts,
) -> None:
    """Install only injected routes at the established native roster seam."""

    if type(ports) is not UIF1359CompositionPorts:
        raise ValueError("UIF-1359 composition requires typed injected ports")

    async def reserve_route(stage, choice, review=None):
        return await reserve_uif1359_sender(
            stage, choice, review, publication=publication, ports=ports,
        )

    install_provider_roster(
        orchestrator, publication, discovery, observe, reserve_route,
        reserve_other_role, pooled_lifecycle_roles=("publish",),
    )


def bind_uif1359_model_runner(discovery, observe_owner, reserve_other_role, ports):
    """Build the launcher callback from the existing enrolled owner ports."""
    from .stokowski_provider_observer import bind_provider_observer

    if type(ports) is not UIF1359CompositionPorts or not callable(reserve_other_role):
        raise ValueError("UIF-1359 launcher requires enrolled runner ports")
    observe = bind_provider_observer(discovery, observe_owner)

    def install(orchestrator, publication):
        install_uif1359_provider_composition(
            orchestrator, publication, discovery, observe, reserve_other_role, ports,
        )

    return install
