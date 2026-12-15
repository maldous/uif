"""Select a sender at Core's existing model-runner boundary."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from enum import Enum
from functools import wraps
from hashlib import sha256
from itertools import count
import json
import logging
import os
from pathlib import Path
from time import monotonic
from types import MappingProxyType
from typing import Awaitable, Callable

from .native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn, run_selected_turn
from .provider_discovery import NormalProviderDiscovery
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .provider_pool import PoolRequest, ProviderRoute, RouteAvailability, select_route
from .quota_handoff import TOKEN
from .stokowski_diagnostics import pool_reason, record_diagnostic


logger = logging.getLogger(__name__)
ROLES = {
    "assess": "assess",
    "investigate": "author",
    "independent-review": "review",
    "publish": "publish",
}


@dataclass(frozen=True)
class NativeStagePolicy:
    """Owner-declared model role and capabilities, independent of provider.

    Legacy delegation is explicit per state. Managed states always require a
    reservation, including when an observer returns CONFIGURED.
    """

    role: str
    required_capabilities: frozenset[str] = frozenset()
    legacy: bool = False


NATIVE_STAGE_POLICIES = MappingProxyType({
    # Enrolled role contracts establish baseline suitability. These are only
    # additional workflow requirements, never invented provider qualifications.
    state: NativeStagePolicy(role)
    for state, role in ROLES.items()
})


def _stage_policies(policies):
    if policies is None:
        return None
    result = dict(policies)
    if not result or any(
        type(state) is not str or not TOKEN.fullmatch(state)
        or type(policy) is not NativeStagePolicy or policy.role not in set(ROLES.values())
        or type(policy.legacy) is not bool
        or type(policy.required_capabilities) is not frozenset
        or any(type(capability) is not str or not TOKEN.fullmatch(capability)
               for capability in policy.required_capabilities)
        for state, policy in result.items()
    ):
        raise ValueError("Invalid native model stage policies")
    return MappingProxyType(result)


def validate_native_stage_policies(states, policies=NATIVE_STAGE_POLICIES):
    """Check parsed Core StateConfig objects before installing a workflow.

    Gates, terminal states and deterministic actions stay with Core. Every
    agent state must have an explicit declaration; aliases use the same role
    contract without adding another dispatch branch.
    """
    declared = _stage_policies(policies)
    if declared is None or not hasattr(states, "items"):
        raise ValueError("Expected parsed native states and declared model policies")
    agents = {name for name, state in states.items() if getattr(state, "type", None) == "agent"}
    missing = agents - declared.keys()
    if missing:
        raise Unavailable("Native model states lack declared provider policy: " + ", ".join(sorted(missing)))
    return MappingProxyType({name: declared[name] for name in agents})


@dataclass(frozen=True)
class NativeStage:
    issue_id: str
    issue_identifier: str
    stage: str
    role: str
    run: int
    attempt: int
    scope_sha256: str
    permission_mode: str
    workspace: Path
    required_capabilities: frozenset[str] = frozenset()
    managed: bool = False


@dataclass(frozen=True)
class NativeIssueObservation:
    """Immutable issue fields used by one current native review reservation."""

    id: str
    identifier: str
    state: str
    title: str
    description: str | None


@dataclass(frozen=True)
class NativeReviewReservation:
    """Read-only Core inputs captured before its settlement is superseded.

    These are recorded inputs, not proof that a provider-specific author
    artifact is contained in the candidate.  That proof remains with the
    registered review adapter.  JSON inputs remain immutable bytes; the only
    live capability exposed to a sender factory is a current-state assertion.
    """

    stage: NativeStage
    issue: NativeIssueObservation
    checkpoint_json: bytes
    comments_json: bytes
    authority_json: bytes
    author_settlement_json: bytes
    human_context_sha256: str
    assert_current: Callable[[], Awaitable[None]]
    retry_settlement_json: bytes | None = None


@dataclass(frozen=True)
class ModelCall:
    turn: TurnKey
    stage: NativeStage
    prompt: str
    on_event: Callable | None
    on_pid: Callable | None
    assert_current: Callable[[], Awaitable[None]] | None = None
    retain_review_request: Callable[[dict], None] | None = None
    owns_review_dispatch: Callable[[], bool] | None = None
    retain_hosted_review_request: Callable[[dict], None] | None = None
    retain_assess_request: Callable[[dict], Awaitable[None]] | None = None


@dataclass(frozen=True)
class ReservedSender:
    stage: NativeStage
    route_id: str
    client: str
    model: str
    invocation: str
    invoke: Callable[[ModelCall], Awaitable[ModelResult]] | None
    # A stock Codex or Claude route uses the existing supervised process.
    selected_route: ProviderRoute | None = None
    openrouter_offer: ExactOpenRouterOffer | None = None
    guarded_retry: bool = False
    assess_roster: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ProviderSnapshot:
    request: PoolRequest
    routes: tuple[ProviderRoute, ...]
    observations: tuple[RouteAvailability, ...]
    registered_clients: dict[str, str]
    now: float
    owner_paused: bool
    pending_original: bool
    # Scope and work suitability can be proved before an exact provider quote.
    prequote_capable: frozenset[ProviderRoute] = frozenset()
    required_capabilities: frozenset[str] = frozenset()


@dataclass(frozen=True)
class PreparedAuthorNoStart:
    """Optional hosted Author candidates declined before crossing dispatch."""

    snapshot: ProviderSnapshot
    assert_grant: Callable[[], Awaitable[None]]


class NativeRunner(Enum):
    """Explicit owner decision to use the workflow's unchanged runner."""

    CONFIGURED = "configured"


_NO_REVIEW_CAPTURE = object()


def _provider_diagnostic(stage):
    started = monotonic()
    try:
        operation = sha256(json.dumps({
            "scope": stage.scope_sha256, "stage": stage.stage, "run": stage.run,
            "attempt": stage.attempt, "role": stage.role,
        }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    except Exception:
        operation = None

    def observe(outcome, reason, error=None):
        try:
            record_diagnostic("native", "provider", outcome, reason, started,
                              operation=operation, error=error)
        except Exception:
            pass
    return observe


def provider_pool_reserver(observe, reserve_route, reserve_other_role, *, pooled_lifecycle_roles=()):
    """Distribute work within each role and current project roster.

    Callers can register assess and publish with this pool when they already
    have a scoped observer and sender. A pooled role uses only that snapshot.
    Other roles continue through the enrolled callback. Publisher authority
    and native publication preflight remain with the existing owner.
    """
    lifecycle_roles = frozenset(pooled_lifecycle_roles)
    if not lifecycle_roles <= {"assess", "publish"}:
        raise ValueError("Only assess and publish are optional pooled roles")
    pooled_roles = {"author", "review"} | lifecycle_roles
    positions = {}

    async def reserve(stage, review=_NO_REVIEW_CAPTURE, *, capture_review=None, excluded=frozenset(), assess_roster=None):
        diagnostic = _provider_diagnostic(stage)
        if (excluded or assess_roster is not None) and stage.role != "assess":
            raise Unavailable("Only Assess can exclude an exact confirmed no-start route")
        has_review_argument = review is not _NO_REVIEW_CAPTURE
        if review is not None and has_review_argument and (
            type(review) is not NativeReviewReservation
            or review.stage != stage
            or stage.role != "review"
        ):
            raise Unavailable("Native review reservation does not match this stage")
        if capture_review is not None and (has_review_argument or stage.role != "review"):
            raise Unavailable("Native review capture does not match this stage")
        if stage.role not in pooled_roles:
            if has_review_argument:
                raise Unavailable("Native review reservation cannot use a legacy role")
            return await reserve_other_role(stage)

        snapshot = await observe(stage)
        if snapshot is NativeRunner.CONFIGURED:
            return None if excluded else NativeRunner.CONFIGURED
        if snapshot is None:
            diagnostic("empty", "provider_snapshot_absent")
            return None
        request = snapshot.request
        if (request.key.issue_id != stage.issue_id or request.scope_sha256 != stage.scope_sha256
                or request.role != stage.role):
            diagnostic("hold", "provider_selection_evidence_binding_mismatch")
            raise Unavailable("Provider observations do not bind the current native stage")
        if snapshot.pending_original is not False:
            diagnostic("hold", "provider_selection_original_operation_reconciliation_required")
            raise UnconfirmedTurn("Original provider operation requires reconciliation")
        if not stage.required_capabilities <= snapshot.required_capabilities:
            diagnostic("hold", "provider_capability_missing")
            raise Unavailable("Provider observations omit native stage capabilities")
        allocation = None
        if (excluded or assess_roster is not None) and request.intent != "new":
            return None
        if request.intent == "new" and not excluded:
            roster = (request.key.workspace_id, request.key.project_id, request.role, request.route_ids)
            allocation = next(positions.setdefault(roster, count()))
        # A reservation callback returning None is an explicit no-start result:
        # it has not supplied a sender or crossed the dispatch boundary.  Keep
        # trying only the remaining, already-qualified routes in this exact
        # snapshot.  Exceptions (including cancellation) deliberately escape:
        # they do not prove that an original operation had no effect.
        attempted = set(excluded)
        if assess_roster is not None:
            attempted.update(set(request.route_ids) - assess_roster)
        route_order = tuple(sorted(request.route_ids, key=attempted.__contains__)) if attempted else None
        for _ in request.route_ids:
            choice = select_route(
                request, routes=snapshot.routes, observations=snapshot.observations, now=snapshot.now,
                owner_paused=snapshot.owner_paused, pending_original=snapshot.pending_original,
                route_order=route_order, allocation_position=allocation if route_order is None else None,
                registered_clients=snapshot.registered_clients,
            )
            if choice.route is None or choice.route.route_id in attempted:
                if choice.route is None:
                    # Use only the decision already returned by this selection.
                    # Never emit a provider, account, route identifier or payload.
                    for rejection in dict.fromkeys(why for _, why in choice.rejected):
                        diagnostic("hold", pool_reason(rejection))
                    diagnostic("hold", pool_reason(choice.hold))
                else:
                    diagnostic("empty", "provider_reservations_exhausted")
                return None
            if capture_review is not None and not has_review_argument:
                review = await capture_review()
                if review is not None and (type(review) is not NativeReviewReservation
                                           or review.stage != stage):
                    raise Unavailable("Native review reservation does not match this stage")
                has_review_argument = True
            sender = (
                await reserve_route(stage, choice, review)
                if has_review_argument
                else await reserve_route(stage, choice)
            )
            if sender is not None:
                route = choice.route
                if (not _matches_sender(sender, stage, route)
                        or (sender.selected_route is not None
                            and sender.selected_route != route)):
                    raise Unavailable("Sender reservation differs from selected exact route")
                return replace(sender, selected_route=route, openrouter_offer=choice.observation.openrouter_offer,
                               assess_roster=(frozenset(request.route_ids) if stage.role == "assess"
                                              and request.intent == "new" else frozenset()))
            diagnostic("hold", "provider_reservation_declined")
            attempted.add(choice.route.route_id)
            route_order = tuple(route_id for route_id in request.route_ids
                                if route_id not in attempted) + tuple(
                                    route_id for route_id in request.route_ids
                                    if route_id in attempted)
        diagnostic("empty", "provider_reservations_exhausted")
        return None

    return reserve


def _matches_sender(sender, stage, route):
    return (type(sender) is ReservedSender and sender.stage == stage
            and type(route) is ProviderRoute and stage.role in route.roles
            and (sender.route_id, sender.client, sender.model)
            == (route.route_id, route.client, route.model))


def _owns_stage(owner, issue, attempt, task):
    return (
        owner.running.get(issue.id) is attempt
        and owner._tasks.get(issue.id) is task
        and issue.id in owner.claimed
        and issue.id in owner._slot_held
        and issue.id not in owner._pending_gates
        and not (owner.pool and owner.pool.is_paused(owner.project_name))
    )


_SETTLEMENT_NAME = "settlement.json"


def _json_object(raw: bytes, label: str) -> dict:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, UnicodeDecodeError):
        raise Unavailable(f"Native {label} is not valid JSON") from None
    if type(value) is not dict:
        raise Unavailable(f"Native {label} is not an object")
    return value


def _canonical_json(value, label: str) -> bytes:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError):
        raise Unavailable(f"Native {label} is not canonical JSON") from None


def _protected_review_records(publication, workspace: Path) -> tuple[bytes, bytes]:
    open_directory = getattr(publication, "_open_scoped_directory", None)
    read_bytes = getattr(publication, "_read_regular_bytes", None)
    binding = getattr(publication, "BINDING", None)
    if (
        not callable(open_directory)
        or not callable(read_bytes)
        or not isinstance(binding, Path)
        or binding.parent != Path(".stokowski")
        or not isinstance(workspace, Path)
        or not workspace.is_absolute()
    ):
        raise Unavailable("Native review capture requires protected Core evidence readers")
    try:
        directory = open_directory(workspace, (".stokowski",))
        try:
            checkpoint = read_bytes(binding.name, max_bytes=64 * 1024, dir_fd=directory)
            settlement = read_bytes(_SETTLEMENT_NAME, max_bytes=1024 * 1024, dir_fd=directory)
        finally:
            os.close(directory)
    except (OSError, TypeError, ValueError):
        raise Unavailable("Native review checkpoint or author settlement is unavailable") from None
    return checkpoint, settlement


def _validate_review_inputs(stage: NativeStage, checkpoint: dict, settlement: dict) -> None:
    """Check Core routing facts only; the selected adapter validates their contents."""

    if (
        checkpoint.get("issue") != stage.issue_identifier
        or checkpoint.get("issue_id") != stage.issue_id
        or checkpoint.get("state") != stage.stage
        or checkpoint.get("run") != stage.run
        or checkpoint.get("scope_sha256") != stage.scope_sha256
    ):
        raise Unavailable("Native review checkpoint does not match this stage")

    report = settlement.get("report")
    routing = report.get("routing") if type(report) is dict else None
    if (
        settlement.get("issue_id") != stage.issue_id
        or settlement.get("identifier") != stage.issue_identifier
        or settlement.get("state") != "investigate"
        or settlement.get("run") != stage.run
        or settlement.get("scope_sha256") != stage.scope_sha256
        or settlement.get("kind") != "worker"
        or settlement.get("phase") != "complete"
        or settlement.get("target") != stage.stage
        or settlement.get("report_posted") is not True
        or type(routing) is not dict
        or (routing.get("issue"), routing.get("state"), routing.get("run"))
        != (stage.issue_identifier, "investigate", stage.run)
    ):
        raise Unavailable("Native author settlement does not match this review stage")


async def _capture_native_review(owner, issue, stage, publication, assert_current):
    if stage.role != "review":
        raise Unavailable("Native review capture is restricted to independent review")
    current_issue = getattr(owner, "_publication_current_issue", None)
    current_comments = getattr(owner, "_publication_comments", None)
    states_for = getattr(owner, "_states_for", None)
    delivery_authority = getattr(owner, "_delivery_authority", None)
    human_context_for = getattr(publication, "human_context", None)
    if not all(callable(value) for value in (
        current_issue, current_comments, states_for, delivery_authority, human_context_for,
    )):
        raise Unavailable("Native review capture requires current Core custody readers")
    current = await current_issue(issue)
    if (
        current.id != stage.issue_id
        or current.identifier != stage.issue_identifier
        or current.state != issue.state
        or publication.scope(current) != stage.scope_sha256
        or not all(isinstance(getattr(current, key, None), str)
                   for key in ("id", "identifier", "state", "title"))
        or current.description is not None and not isinstance(current.description, str)
    ):
        raise Unavailable("Native current issue does not match the review stage")
    states = states_for(current)
    if type(states) is not dict:
        raise Unavailable("Native review capture requires current Core stage custody")
    state_cfg = states.get(stage.stage)
    publication_cfg = getattr(state_cfg, "publication", None)
    if type(publication_cfg) is not dict or publication_cfg.get("role") != "review":
        raise Unavailable("Native review authority is unavailable")
    authority = delivery_authority(publication_cfg)
    comments = await current_comments(issue.id)
    if type(authority) is not dict or authority.get("role") != "review" or type(comments) is not list:
        raise Unavailable("Native review authority or human context is unavailable")

    comments_json = _canonical_json(comments, "review comments")
    authority_json = _canonical_json(authority, "review authority")
    human_context = human_context_for(comments)
    checkpoint_json, live_settlement = _protected_review_records(publication, stage.workspace)
    checkpoint = _json_object(checkpoint_json, "review checkpoint")
    settlement_json = live_settlement
    retry_source = getattr(owner, "_guarded_review_retry_author", None)
    if callable(retry_source):
        recovered = retry_source(issue, stage, checkpoint_json, authority_json, comments_json, live_settlement)
        if recovered is not None:
            settlement_json = recovered
    settlement = _json_object(settlement_json, "author settlement")
    if checkpoint.get("human_context_sha256") != human_context:
        raise Unavailable("Native review checkpoint does not match current human context")
    _validate_review_inputs(stage, checkpoint, settlement)

    async def capture_is_current():
        await assert_current()
        latest_comments = await current_comments(issue.id)
        latest_states = states_for(issue)
        latest_cfg = (latest_states.get(stage.stage)
                      if type(latest_states) is dict else None)
        latest_publication = getattr(latest_cfg, "publication", None)
        latest_authority = (delivery_authority(latest_publication)
                            if type(latest_publication) is dict else None)
        latest_checkpoint, _ = _protected_review_records(publication, stage.workspace)
        if (
            _canonical_json(latest_comments, "review comments") != comments_json
            or human_context_for(latest_comments) != human_context
            or _canonical_json(latest_authority, "review authority") != authority_json
            or latest_checkpoint != checkpoint_json
        ):
            raise Unavailable("Native review evidence changed after capture")

    await capture_is_current()
    _, latest_settlement = _protected_review_records(publication, stage.workspace)
    if latest_settlement != live_settlement:
        raise Unavailable("Native author settlement changed during review capture")
    return NativeReviewReservation(
        stage,
        NativeIssueObservation(current.id, current.identifier, current.state,
                               current.title, current.description),
        checkpoint_json, comments_json, authority_json, settlement_json,
        human_context, capture_is_current,
        live_settlement if live_settlement != settlement_json else None,
    )


def install_provider_roster(orchestrator, publication, discovery, observe, reserve_route,
                            reserve_other_role, *, pooled_lifecycle_roles=(), reserve_prepared_author=None,
                            reserve_prepared_fallback=None, stage_policies=None, managed_projects=None):
    """Compose the enrolled roster with the existing native service lifecycle.

    Discovery runs alongside normal startup. Only the enrolled observer and
    reservation callback can supply a sender for a scoped native operation.
    Catalogue diagnostics do not grant a reservation or hold up intake.
    """
    if type(discovery) is not NormalProviderDiscovery:
        raise ValueError("Invalid native provider discovery")
    native_start = orchestrator.MultiOrchestrator.start
    policies = _stage_policies(stage_policies)
    lifecycle_roles = set(pooled_lifecycle_roles)
    if policies is not None:
        lifecycle_roles.update(policy.role for policy in policies.values()
                               if not policy.legacy and policy.role in {"assess", "publish"})
    reserve = provider_pool_reserver(
        observe, reserve_route, reserve_other_role, pooled_lifecycle_roles=lifecycle_roles,
    )
    async def reserve_review(stage, capture):
        return await reserve(stage, capture_review=capture)

    async def reserve_assess_fallback(stage, excluded, roster):
        return await reserve(stage, excluded=excluded, assess_roster=roster)

    install_provider_runner(orchestrator, publication, reserve, reserve_review=reserve_review,
                            reserve_assess_fallback=reserve_assess_fallback,
                            reserve_prepared_author=reserve_prepared_author,
                            reserve_prepared_fallback=reserve_prepared_fallback,
                            stage_policies=policies, managed_projects=managed_projects)

    @wraps(native_start)
    async def start(owner):
        return await discovery.run(lambda: native_start(owner))

    orchestrator.MultiOrchestrator.start = start


def install_provider_runner(orchestrator, publication, reserve, *, capture_review_reservation=False,
                            reserve_review=None, reserve_prepared_author=None, reserve_prepared_fallback=None,
                            reserve_assess_fallback=None, stage_policies=None, managed_projects=None):
    """Use a registered reservation callback for native workflow roles.

    The caller supplies the existing quota and sender reservation. Core retains
    workspace preparation, publication preflight, state transitions and reports.
    """
    policies = _stage_policies(stage_policies)
    if managed_projects is not None and (
        type(managed_projects) is not frozenset or not managed_projects
        or any(type(project) is not str or not project for project in managed_projects)
    ):
        raise ValueError("Expected explicit managed native project names")
    if type(capture_review_reservation) is not bool:
        raise ValueError("Native review capture selection must be explicit")
    if reserve_review is not None and (capture_review_reservation or not callable(reserve_review)):
        raise ValueError("Native review reservation cannot use both capture modes")
    if reserve_prepared_author is not None and not callable(reserve_prepared_author):
        raise ValueError("Expected the enrolled prepared Author reserver")
    if reserve_prepared_fallback is not None and (
        reserve_prepared_author is None or not callable(reserve_prepared_fallback)
    ):
        raise ValueError("Prepared Author fallback must use the same enrolled roster")
    native_worker = orchestrator.Orchestrator._run_worker
    native_run = orchestrator.run_turn
    active: ContextVar[tuple | None] = ContextVar("native_model_stage", default=None)

    @wraps(native_worker)
    async def worker(owner, issue, attempt):
        token = active.set((owner, attempt, asyncio.current_task()))
        try:
            return await native_worker(owner, issue, attempt)
        finally:
            active.reset(token)

    @wraps(native_run)
    async def run(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path, issue,
                  attempt, on_event=None, on_pid=None, env=None):
        from .stokowski_foo_effect_feed import observe_attempt
        policy = policies.get(attempt.state_name) if policies is not None else None
        role = policy.role if policy is not None else ROLES.get(attempt.state_name)
        with observe_attempt(model=role != "publish"):
            return await measured_run(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path,
                                      issue, attempt, on_event, on_pid, env)

    async def measured_run(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path, issue,
                  attempt, on_event=None, on_pid=None, env=None):
        invocation_context = active.get()
        if (invocation_context is not None and managed_projects is not None
                and invocation_context[0].project_name not in managed_projects):
            return await native_run(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path,
                                    issue, attempt, on_event, on_pid, env)
        policy = policies.get(attempt.state_name) if policies is not None else None
        if policies is not None and policy is None:
            raise Unavailable("Native model state has no declared provider policy")
        role = policy.role if policy is not None else ROLES.get(attempt.state_name)
        if policy is not None and not policy.legacy and invocation_context is None:
            raise Unavailable("Managed native model state requires current worker custody")
        if invocation_context is None or role is None:
            return await native_run(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path,
                                    issue, attempt, on_event, on_pid, env)

        owner, registered, task = invocation_context
        if (attempt is not registered or task is not asyncio.current_task()
                or not _owns_stage(owner, issue, attempt, task)
                or str(workspace_path) != attempt.workspace_path):
            raise Unavailable("Native provider custody changed")

        scope = publication.scope(issue)
        stage = NativeStage(issue.id, issue.identifier, attempt.state_name, role,
                            owner._issue_state_runs.get(issue.id, 1), attempt.attempt or 0, scope,
                            claude_cfg.permission_mode, workspace_path,
                            policy.required_capabilities if policy is not None else frozenset(),
                            policy is not None and not policy.legacy)
        diagnostic = _provider_diagnostic(stage)
        diagnostic("observed", "provider_scoped_entry")
        retry_record = None
        if (role == "review" and stage.attempt > 0 and owner.project_name == "UIF"
                and callable(getattr(owner, "_guarded_review_retry_author", None))):
            from .stokowski_native_review_retry import (
                new_native_review_retry_intent, read_native_review_retry,
                restore_native_review_retry_pending, retain_native_review_retry_request,
            )

            retained = getattr(attempt, "settlement_record", None)
            if read_native_review_retry(retained, stage) is not None:
                retry_record = retained

        async def assert_current():
            current = await owner._publication_current_issue(issue)
            if (not _owns_stage(owner, issue, attempt, task)
                    or owner._issue_state_runs.get(issue.id, 1) != stage.run
                    or current.id != issue.id or current.identifier != issue.identifier
                    or current.state != issue.state
                    or publication.scope(current) != scope):
                diagnostic("hold", "provider_custody_changed")
                raise Unavailable("Native provider custody changed before dispatch")

        review = None
        async def capture_review():
            nonlocal review
            await assert_current()
            try:
                review = await _capture_native_review(
                    owner, issue, stage, publication, assert_current,
                )
            except Unavailable:
                # Capture is an optional evidence bridge.  A registered route
                # that needs it must decline its own reservation; unrelated
                # established review paths remain eligible.
                await assert_current()
            return review

        preparation_begun = False
        preparation_passed = False

        async def prepare_author_once():
            nonlocal preparation_begun, preparation_passed
            if preparation_begun:
                raise Unavailable("Native Author preparation was already attempted")
            preparation_begun = True
            await assert_current()
            if hooks_cfg.before_run:
                from stokowski.workspace import run_hook

                if not await run_hook(hooks_cfg.before_run, workspace_path, hooks_cfg.timeout_ms, "before_run"):
                    raise Unavailable("Native Author before_run hook failed")
            await assert_current()
            preparation_passed = True

        if role == "review" and reserve_review is not None:
            sender = await reserve_review(stage, capture_review)
        elif role == "review" and capture_review_reservation:
            sender = await reserve(stage, await capture_review())
        elif role == "author" and reserve_prepared_author is not None:
            prepared_sender = await reserve_prepared_author(
                stage, prompt, assert_current, prepare_author_once,
            )
            if prepared_sender is NotImplemented:
                if preparation_begun:
                    raise Unavailable("Prepared Author cannot fall back after running its hook")
                sender = await reserve(stage)
            elif type(prepared_sender) is PreparedAuthorNoStart:
                snapshot = prepared_sender.snapshot
                if (not preparation_passed or type(snapshot) is not ProviderSnapshot
                        or snapshot.pending_original is not False or snapshot.owner_paused is not False
                        or type(snapshot.request) is not PoolRequest
                        or (snapshot.request.key.issue_id, snapshot.request.scope_sha256,
                            snapshot.request.role, snapshot.request.intent)
                        != (stage.issue_id, stage.scope_sha256, "author", "new")
                        or snapshot.request.responses is not None or snapshot.request.original_route is not None
                        or not callable(prepared_sender.assert_grant)):
                    raise Unavailable("Prepared Author has no exact no-start fallback")
                await prepared_sender.assert_grant()
                sender = (await reserve_prepared_fallback(stage, snapshot)
                          if reserve_prepared_fallback is not None else None)
                if sender is not None:
                    if (type(sender) is not ReservedSender or not callable(sender.invoke)
                            or type(sender.selected_route) is not ProviderRoute
                            or sender.selected_route.provider == "openai-responses"
                            or sender.selected_route not in snapshot.routes
                            or sender.invocation != snapshot.request.operation_id):
                        raise Unavailable("Prepared fallback must keep the same hosted Author operation")
                    invoke_prepared_fallback = sender.invoke

                    async def invoke_with_grant(call):
                        async def current_with_grant():
                            await call.assert_current()
                            await prepared_sender.assert_grant()

                        await current_with_grant()
                        return await invoke_prepared_fallback(replace(call, assert_current=current_with_grant))

                    sender = replace(sender, invoke=invoke_with_grant)
            else:
                sender = prepared_sender
                if sender is not None and (
                    not preparation_passed or type(sender) is not ReservedSender
                    or type(sender.selected_route) is not ProviderRoute
                    or (sender.selected_route.provider, sender.selected_route.client)
                    != ("openai-responses", "responses") or not callable(sender.invoke)
                ):
                    raise Unavailable("Prepared Author requires an exact hosted Responses sender")
        else:
            try:
                sender = await reserve(stage)
            except Exception as error:
                diagnostic("unavailable", "provider_reservation_exception", error)
                raise
        if retry_record is not None and (
            type(sender) is not ReservedSender or sender.guarded_retry is not True
            or sender.invoke is None or sender.selected_route is None
            or sender.selected_route.route_id != retry_record["provider_intent"]["route_id"]
            or review is None or review.retry_settlement_json is None
        ):
            restore_native_review_retry_pending(attempt, retry_record)
            raise UnconfirmedTurn("Guarded retry awaits its eligible independent reviewer")
        if sender is NativeRunner.CONFIGURED:
            if policy is not None and not policy.legacy:
                raise Unavailable("Managed native model state cannot delegate to a configured runner")
            await assert_current()
            return await native_run(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path,
                                    issue, attempt, on_event, on_pid, env)
        if sender is None:
            diagnostic("empty", "provider_no_eligible_route")
            if role == "author":
                attempt.native_author_no_start = "no-route"
            attempt.status = "failed"
            attempt.error = "No current eligible model route"
            return attempt
        assess_no_starts = []
        # The initial contemplated operation fixes a finite candidate set.
        # Newly enrolled routes join the next operation, not a moving fallback.
        assess_roster = sender.assess_roster if type(sender) is ReservedSender else frozenset()
        while True:
            if (type(sender) is not ReservedSender or sender.stage != stage
                    or not all(isinstance(value, str) and value.strip()
                               for value in (sender.invocation, sender.route_id, sender.client, sender.model))
                    or (sender.invoke is None and sender.client not in {"codex", "claude"})
                    or (sender.selected_route is not None
                        and not _matches_sender(sender, stage, sender.selected_route))):
                diagnostic("hold", "provider_sender_binding_mismatch")
                raise Unavailable("Native provider reservation does not match this attempt")
            diagnostic("observed", "provider_reservation_selected")

            async def assert_reserved_current():
                await assert_current()
                if review is not None:
                    await review.assert_current()
                    _, settlement = _protected_review_records(publication, stage.workspace)
                    if settlement != (review.retry_settlement_json or review.author_settlement_json):
                        raise Unavailable("Native author settlement changed before provider intent")

            await assert_reserved_current()

            if sender.invoke is not None and hooks_cfg.before_run and not preparation_begun:
                preparation_begun = True
                from stokowski.workspace import run_hook

                if not await run_hook(hooks_cfg.before_run, workspace_path, hooks_cfg.timeout_ms, "before_run"):
                    if retry_record is not None:
                        restore_native_review_retry_pending(attempt, retry_record)
                        raise UnconfirmedTurn("Guarded retry retained before its prelaunch hook completed")
                    attempt.status = "failed"
                    diagnostic("hold", "provider_preparation_refused")
                    attempt.error = "before_run hook failed"
                    return attempt
                await assert_reserved_current()

            key = TurnKey(issue.id, stage.stage, stage.run, stage.attempt, sender.invocation,
                          sender.client, sender.model)
            binding = {"route_id": sender.route_id, "client": sender.client, "model": sender.model,
                       "invocation": sender.invocation, "role": role}
            if sender.selected_route is not None:
                route = sender.selected_route
                binding["selected_route"] = {
                    "route_id": route.route_id,
                    "provider": route.provider,
                    "client": route.client,
                    "model": route.model,
                    "client_build_sha256": route.client_build_sha256,
                    "account_sha256": route.account_sha256,
                    "credential_epoch_sha256": route.credential_epoch_sha256,
                    "adapter_route_sha256": route.adapter_route_sha256,
                    "workspace_id": route.workspace_id,
                    "project_id": route.project_id,
                    "repository": route.repository,
                    "roles": sorted(route.roles),
                }
            if sender.openrouter_offer is not None:
                binding["openrouter_offer"] = asdict(sender.openrouter_offer)
            attempt.model = sender.model
            if retry_record is not None:
                intent = new_native_review_retry_intent(
                    owner, issue, attempt, stage, publication, binding,
                    retained_author=review.author_settlement_json, expected_record=retry_record,
                )
                attempt.settlement_record = intent
            elif assess_no_starts:
                # Replace the closed exact intent in one durable write. Do not
                # create an intervening generic settlement or discard its proof.
                if (getattr(attempt, "settlement_record", None) is not intent
                        or intent.get("provider_outcome") != "not-invoked"
                        or intent.get("phase") != "complete"):
                    raise UnconfirmedTurn("Assess no-start custody changed before fallback")
                intent.pop("assess_original", None)
                intent.pop("provider_outcome", None)
                intent.update(phase="report-unknown", provider_intent=binding,
                              assess_no_starts=list(assess_no_starts))
                owner._save_settlement(issue, intent)
            else:
                intent = owner._new_settlement(issue, attempt)
                intent.update(phase="report-unknown", provider_intent=binding)
                owner._save_settlement(issue, intent)
            diagnostic("authenticated", "provider_intent_retained")
            logger.info("Native sender reserved issue=%s run=%s stage=%s client=%s model=%s",
                        issue.identifier, stage.run, stage.stage, sender.client, sender.model,
                        extra={"linked_to": issue.identifier})

            author_workspace_receipt = None
            stock_author_proof = None
            try:
                if sender.invoke is None:
                    cfg = replace(claude_cfg, model=sender.model, fallback_model=None)
                    diagnostic("observed", "provider_invocation_entered")
                    result = await native_run(sender.client, cfg, hooks_cfg, prompt, workspace_path,
                                              issue, attempt, on_event, on_pid, env)
                    if result is not attempt or result.status != "succeeded" or not result.session_id:
                        raise UnconfirmedTurn("Stock provider did not confirm the reserved attempt")
                else:
                    now = datetime.now(UTC)
                    attempt.status = "streaming"
                    attempt.started_at = attempt.started_at or now
                    attempt.last_event_at = now
                    attempt.turn_count += 1
                    def retain_review_request(request):
                        if role != "review" or type(request) is not dict:
                            raise Unavailable("Only the native review attempt can retain its guarded request")
                        if (not _owns_stage(owner, issue, attempt, task)
                                or getattr(attempt, "settlement_record", None) is not intent
                                or intent.get("guarded_review_request", request) != request):
                            raise UnconfirmedTurn("Guarded review request lost its native original")
                        if retry_record is not None:
                            retain_native_review_retry_request(
                                owner, issue, attempt, stage, publication, intent, request,
                                expected_record=retry_record, expected_checkpoint=review.checkpoint_json,
                            )
                        else:
                            intent["guarded_review_request"] = request
                            owner._save_settlement(issue, intent)

                    def retain_hosted_review_request(request):
                        if (role != "review" or retry_record is not None or type(request) is not dict
                                or not owns_review_dispatch() or intent.get("phase") != "report-unknown"
                                or "guarded_review_request" in intent or "ordinary_hosted_review_request" in intent):
                            raise UnconfirmedTurn("Hosted review cannot replace its native original")
                        checkpoint, live = _protected_review_records(publication, stage.workspace)
                        if (review is None or checkpoint != review.checkpoint_json
                                or _json_object(live, "hosted review settlement") != intent
                                or request.get("offer") != binding.get("openrouter_offer")
                                or request.get("route") != binding.get("selected_route")):
                            raise UnconfirmedTurn("Hosted review no longer owns its source or selected route")
                        from .stokowski_ordinary_hosted_review_recovery import retain_hosted_review_author

                        retain_hosted_review_author(stage.workspace, request, review)
                        intent["ordinary_hosted_review_request"] = request
                        owner._save_settlement(issue, intent)
                        if _json_object(_protected_review_records(publication, stage.workspace)[1],
                                        "hosted review settlement") != intent:
                            raise UnconfirmedTurn("Hosted review original was not retained")

                    def owns_review_dispatch():
                        # Called on Core's event loop when the guard asks to start.
                        # The original worker must still own this exact review.
                        return (not task.done() and not task.cancelling()
                                and _owns_stage(owner, issue, attempt, task)
                                and attempt.settlement_record is intent
                                and attempt.state_name == stage.stage
                                and owner._issue_state_runs.get(issue.id, 1) == stage.run
                                and (attempt.attempt or 0) == stage.attempt
                                and attempt.workspace_path == str(stage.workspace))

                    capture_assess = getattr(owner, "_uif_assess_retain_for_recovery", None)

                    async def retain_assess_request(locator):
                        await assert_current()
                        await capture_assess(issue, attempt, intent, locator)

                    call = ModelCall(key, stage, prompt, on_event, on_pid, assert_current,
                                     retain_review_request if role == "review" else None,
                                     owns_review_dispatch if role == "review" else None,
                                     retain_hosted_review_request if role == "review" else None,
                                     retain_assess_request if role == "assess" and callable(capture_assess) else None)

                    async def invoke(_key):
                        diagnostic("observed", "provider_invocation_entered")
                        return await sender.invoke(call)

                    result = await run_selected_turn(key, selected=(sender.client, sender.model),
                                                     invoke=invoke)
                    if result.author_receipt is not None:
                        from .stokowski_native_author_receipt import NativeAuthorReceipt, encode_native_author_receipt

                        receipt = result.author_receipt
                        if (
                            type(receipt) is not NativeAuthorReceipt or role != "author"
                            or receipt.route != sender.selected_route
                            or (receipt.issue_id, receipt.identifier, receipt.scope_sha256, receipt.run, receipt.attempt)
                            != (stage.issue_id, stage.issue_identifier, stage.scope_sha256, stage.run, stage.attempt)
                            or (receipt.operation, receipt.invocation, receipt.session_id)
                            != (sender.invocation, sender.invocation, result.session_id)
                        ):
                            raise UnconfirmedTurn("Native author workspace receipt does not match the selected operation")
                        try:
                            author_workspace_receipt = encode_native_author_receipt(receipt).decode("ascii")
                        except (TypeError, ValueError, Unavailable) as exc:
                            raise UnconfirmedTurn("Native author workspace receipt could not be retained") from exc
                    if result.stock_author_proof is not None:
                        from .stokowski_native_stock_author import stock_author_proof_matches

                        proof = result.stock_author_proof
                        if (role != "author" or author_workspace_receipt is None
                                or not stock_author_proof_matches(
                                    proof, sender.selected_route, stage, sender.invocation, result.session_id,
                                )
                                or proof.attempt != stage.attempt or proof.source_commit != receipt.base_commit
                                or proof.result_sha256 != sha256(result.text.encode()).hexdigest()):
                            raise UnconfirmedTurn("Stock author proof does not bind the native workspace result")
                        stock_author_proof = asdict(proof)
                    attempt.session_id = result.session_id
                    attempt.result_text = result.text
                    attempt.last_message = result.text[:200]
                    attempt.last_event_at = datetime.now(UTC)
                    attempt.status = "succeeded"
                    diagnostic("authenticated", "provider_invocation_succeeded")
            except Unavailable as exc:
                # The sender positively confirms there was no invocation.
                if retry_record is not None and "guarded_review_request" not in intent:
                    _, latest = _protected_review_records(publication, stage.workspace)
                    if _json_object(latest, "guarded review retry") != retry_record:
                        raise UnconfirmedTurn("Guarded review retry custody changed") from None
                    restore_native_review_retry_pending(attempt, retry_record)
                    raise UnconfirmedTurn("Guarded retry held before successor reservation") from None
                intent.update(phase="complete", provider_outcome="not-invoked")
                owner._save_settlement(issue, intent)
                if (role == "assess" and stage.permission_mode == "plan" and sender.invoke is not None
                        and sender.selected_route is not None and reserve_assess_fallback is not None
                        and sender.route_id in assess_roster):
                    await assert_reserved_current()
                    proof = {**binding, "provider_outcome": "not-invoked"}
                    if "assess_original" in intent:
                        proof["assess_original"] = intent["assess_original"]
                    assess_no_starts.append(proof)
                    excluded = frozenset(item["route_id"] for item in assess_no_starts)
                    alternate = (await reserve_assess_fallback(stage, excluded, assess_roster)
                                 if assess_roster - excluded else None)
                    if (type(alternate) is ReservedSender and alternate.invoke is not None
                            and alternate.selected_route is not None and alternate.route_id in assess_roster - excluded
                            and alternate.invocation == sender.invocation):
                        sender = alternate
                        continue
                if role == "author" and sender.invoke is not None:
                    attempt.native_author_no_start = "confirmed-not-invoked"
                attempt.status = "failed"
                attempt.error = str(exc)
                diagnostic("hold", "provider_invocation_refused", exc)
                return attempt

            except UnconfirmedTurn:
                diagnostic("hold", "provider_invocation_unconfirmed")
                if "assess_original" not in intent or not _owns_stage(owner, issue, attempt, task):
                    raise
                # Retain this attempt for exact observation, never ordinary retry.
                attempt.status = "settling"
                attempt.error = "Observe the retained Assess original; do not replay"
                return attempt

            except Exception as error:
                diagnostic("unavailable", "provider_invocation_exception", error)
                raise

            break

        if sender.invoke is not None and hooks_cfg.after_run:
            from stokowski.workspace import run_hook

            await run_hook(hooks_cfg.after_run, workspace_path, hooks_cfg.timeout_ms, "after_run")

        if (not _owns_stage(owner, issue, attempt, task)
                or getattr(attempt, "settlement_record", None) is not intent):
            raise UnconfirmedTurn("Provider completed after native custody changed")
        attempt.native_provider_receipt = {**binding, "session_id": attempt.session_id}
        if author_workspace_receipt is not None:
            attempt.native_provider_receipt["author_workspace_receipt"] = author_workspace_receipt
        if stock_author_proof is not None:
            attempt.native_provider_receipt["stock_author_proof"] = stock_author_proof
        # Core updates this original in place on worker exit. A new settlement
        # is not guaranteed to be created after a provider has started.
        intent["provider_receipt"] = attempt.native_provider_receipt
        if "assess_original" not in intent:
            intent["session_id"] = attempt.session_id
        # Assess-only custody retains the claim session on disk. The native
        # report wrapper verifies the in-memory provider session before it
        # replaces that session with the original claim session.
        if stage.role == "assess" and stage.permission_mode == "plan":
            # Keep the provider terminal alongside its original intent before
            # Core's reporting/transition callbacks run. This is local evidence,
            # not an authority completion or permission to release the claim.
            text = attempt.result_text
            raw = text.encode("utf-8") if isinstance(text, str) else b""
            if not raw or len(raw) > 256 * 1024:
                raise UnconfirmedTurn("Assessment result is empty or exceeds its evidence bound")
            intent.update(original_status="succeeded", result_text=text, report_posted=False,
                          assessment_result_sha256=sha256(raw).hexdigest())
        try:
            owner._save_settlement(issue, intent)
        except Exception as exc:
            diagnostic("unavailable", "provider_receipt_unretained", exc)
            raise UnconfirmedTurn("Provider result could not be retained on the original") from exc
        diagnostic("authenticated", "provider_receipt_retained")
        return attempt

    native_settlement = orchestrator.Orchestrator._new_settlement

    @wraps(native_settlement)
    def settlement(owner, issue, attempt, *args, **kwargs):
        previous = getattr(attempt, "settlement_record", None)
        record = native_settlement(owner, issue, attempt, *args, **kwargs)
        if (attempt.state_name == "assess" and isinstance(previous, dict)
                and previous.get("assessment_result_sha256") is not None
                and previous.get("result_text") == attempt.result_text):
            record.update(result_text=previous["result_text"],
                          assessment_result_sha256=previous["assessment_result_sha256"])
            if "assess_no_starts" in previous:
                record["assess_no_starts"] = previous["assess_no_starts"]
        receipt = getattr(attempt, "native_provider_receipt", None)
        if receipt is not None:
            record["provider_receipt"] = receipt
            if "selected_route" in receipt:
                record["provider_intent"] = {
                    key: value for key, value in receipt.items()
                    if key not in {"session_id", "author_workspace_receipt", "stock_author_proof"}
                }
            owner._save_settlement(issue, record)
        return record

    orchestrator.Orchestrator._run_worker = worker
    orchestrator.Orchestrator._new_settlement = settlement
    orchestrator.run_turn = run
