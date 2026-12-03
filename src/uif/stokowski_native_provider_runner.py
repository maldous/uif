"""Select a sender at Core's existing model-runner boundary."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import wraps
from itertools import count
import logging
from pathlib import Path
from typing import Awaitable, Callable

from .native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn, run_selected_turn
from .provider_pool import PoolRequest, ProviderRoute, RouteAvailability, select_route


logger = logging.getLogger(__name__)
ROLES = {
    "assess": "assess",
    "investigate": "author",
    "independent-review": "review",
    "publish": "publish",
}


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


@dataclass(frozen=True)
class ModelCall:
    turn: TurnKey
    stage: NativeStage
    prompt: str
    on_event: Callable | None
    on_pid: Callable | None
    assert_current: Callable[[], Awaitable[None]] | None = None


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


@dataclass(frozen=True)
class ProviderSnapshot:
    request: PoolRequest
    routes: tuple[ProviderRoute, ...]
    observations: tuple[RouteAvailability, ...]
    registered_clients: dict[str, str]
    now: float
    owner_paused: bool
    pending_original: bool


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

    async def reserve(stage):
        if stage.role not in pooled_roles:
            return await reserve_other_role(stage)

        snapshot = await observe(stage)
        if snapshot is None:
            return None
        request = snapshot.request
        if (request.key.issue_id != stage.issue_id or request.scope_sha256 != stage.scope_sha256
                or request.role != stage.role):
            raise Unavailable("Provider observations do not bind the current native stage")
        if snapshot.pending_original is not False:
            raise UnconfirmedTurn("Original provider operation requires reconciliation")
        allocation = None
        if request.intent == "new":
            roster = (request.key.workspace_id, request.key.project_id, request.role, request.route_ids)
            allocation = next(positions.setdefault(roster, count()))
        # A reservation callback returning None is an explicit no-start result:
        # it has not supplied a sender or crossed the dispatch boundary.  Keep
        # trying only the remaining, already-qualified routes in this exact
        # snapshot.  Exceptions (including cancellation) deliberately escape:
        # they do not prove that an original operation had no effect.
        attempted = set()
        route_order = None
        for _ in request.route_ids:
            choice = select_route(
                request, routes=snapshot.routes, observations=snapshot.observations, now=snapshot.now,
                owner_paused=snapshot.owner_paused, pending_original=snapshot.pending_original,
                route_order=route_order, allocation_position=allocation if route_order is None else None,
                registered_clients=snapshot.registered_clients,
            )
            if choice.route is None or choice.route.route_id in attempted:
                return None
            sender = await reserve_route(stage, choice)
            if sender is not None:
                route = choice.route
                if (not _matches_sender(sender, stage, route)
                        or (sender.selected_route is not None
                            and sender.selected_route != route)):
                    raise Unavailable("Sender reservation differs from selected exact route")
                return replace(sender, selected_route=route)
            attempted.add(choice.route.route_id)
            route_order = tuple(route_id for route_id in request.route_ids
                                if route_id not in attempted) + tuple(
                                    route_id for route_id in request.route_ids
                                    if route_id in attempted)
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


def install_provider_runner(orchestrator, publication, reserve):
    """Use a registered reservation callback for native workflow roles.

    The caller supplies the existing quota and sender reservation. Core retains
    workspace preparation, publication preflight, state transitions and reports.
    """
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
        invocation_context = active.get()
        role = ROLES.get(attempt.state_name)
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
                            claude_cfg.permission_mode, workspace_path)
        sender = await reserve(stage)
        if sender is None:
            attempt.status = "failed"
            attempt.error = "No current eligible model route"
            return attempt
        if (type(sender) is not ReservedSender or sender.stage != stage
                or not all(isinstance(value, str) and value.strip()
                           for value in (sender.invocation, sender.route_id, sender.client, sender.model))
                or (sender.invoke is None and sender.client not in {"codex", "claude"})
                or (sender.selected_route is not None
                    and not _matches_sender(sender, stage, sender.selected_route))):
            raise Unavailable("Native provider reservation does not match this attempt")

        async def assert_current():
            current = await owner._publication_current_issue(issue)
            if (not _owns_stage(owner, issue, attempt, task)
                    or owner._issue_state_runs.get(issue.id, 1) != stage.run
                    or current.id != issue.id or current.state != issue.state
                    or publication.scope(current) != scope):
                raise Unavailable("Native provider custody changed before dispatch")

        await assert_current()

        if sender.invoke is not None and hooks_cfg.before_run:
            from stokowski.workspace import run_hook

            if not await run_hook(hooks_cfg.before_run, workspace_path, hooks_cfg.timeout_ms, "before_run"):
                attempt.status = "failed"
                attempt.error = "before_run hook failed"
                return attempt
            await assert_current()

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
        attempt.model = sender.model
        intent = owner._new_settlement(issue, attempt)
        intent.update(phase="report-unknown", provider_intent=binding)
        owner._save_settlement(issue, intent)
        logger.info("Native sender reserved issue=%s run=%s stage=%s client=%s model=%s",
                    issue.identifier, stage.run, stage.stage, sender.client, sender.model,
                    extra={"linked_to": issue.identifier})

        try:
            if sender.invoke is None:
                cfg = replace(claude_cfg, model=sender.model, fallback_model=None)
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
                call = ModelCall(key, stage, prompt, on_event, on_pid, assert_current)

                async def invoke(_key):
                    return await sender.invoke(call)

                result = await run_selected_turn(key, selected=(sender.client, sender.model),
                                                 invoke=invoke)
                attempt.session_id = result.session_id
                attempt.result_text = result.text
                attempt.last_message = result.text[:200]
                attempt.last_event_at = datetime.now(UTC)
                attempt.status = "succeeded"
        except Unavailable as exc:
            # The sender positively confirms there was no invocation.
            intent.update(phase="complete", provider_outcome="not-invoked")
            owner._save_settlement(issue, intent)
            attempt.status = "failed"
            attempt.error = str(exc)
            return attempt

        if sender.invoke is not None and hooks_cfg.after_run:
            from stokowski.workspace import run_hook

            await run_hook(hooks_cfg.after_run, workspace_path, hooks_cfg.timeout_ms, "after_run")

        if not _owns_stage(owner, issue, attempt, task):
            raise UnconfirmedTurn("Provider completed after native custody changed")
        attempt.native_provider_receipt = {**binding, "session_id": attempt.session_id}
        return attempt

    native_settlement = orchestrator.Orchestrator._new_settlement

    @wraps(native_settlement)
    def settlement(owner, issue, attempt, *args, **kwargs):
        record = native_settlement(owner, issue, attempt, *args, **kwargs)
        receipt = getattr(attempt, "native_provider_receipt", None)
        if receipt is not None:
            record["provider_receipt"] = receipt
            if "selected_route" in receipt:
                record["provider_intent"] = {
                    key: value for key, value in receipt.items() if key != "session_id"
                }
            owner._save_settlement(issue, record)
        return record

    orchestrator.Orchestrator._run_worker = worker
    orchestrator.Orchestrator._new_settlement = settlement
    orchestrator.run_turn = run
