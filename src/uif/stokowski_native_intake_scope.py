"""Restrict one selected Native project to its authorized issues during rollout."""
import asyncio
import logging
from contextvars import ContextVar
from functools import wraps
from uuid import UUID


def install_native_intake_scope(orchestration, tracker, *, project, issues):
    """Keep Core's scheduler, state and tracker client; bound the work it can advance."""
    selected = frozenset(issues)
    if (not isinstance(project, str) or not project.strip() or project != project.strip()
            or not selected or any(not isinstance(key, str) or str(UUID(key)) != key for key in selected)):
        raise ValueError("Expected a project and immutable Linear issue IDs")
    owner_type = orchestration.Orchestrator
    # The selected orchestrator exposes a protected factory here. Its reader
    # is still the installed tracker module's original LinearClient instance.
    client_type = tracker.LinearClient
    if getattr(owner_type, "_uif_intake_scope", None) is not None:
        raise ValueError("Native issue scope already selected")

    # Historical reconstruction and independent child tasks retain their raw
    # tracker reads. Limit the poll and the workspace-deleting startup pass.
    poll_task = ContextVar("uif_scoped_native_poll", default=None)
    poll_owner = ContextVar("uif_scoped_native_owner", default=None)
    historical_gate_read = ContextVar("uif_historical_gate_read", default=None)
    historical_comments = ContextVar("uif_historical_comments", default=None)

    def unresolved_history(owner, issue):
        # Existing in-memory custody is already authoritative. Reconstruction
        # must not reinterpret or overwrite an active/captured older original.
        return (issue.id not in selected and all(issue.id not in getattr(owner, field, {}) for field in (
            "running", "claimed", "_issue_current_state", "_pending_gates", "completed", "_terminal_observed")))

    async def history_snapshots(owner, rows):
        client = owner._ensure_linear_client()
        read = getattr(client, "fetch_issue_snapshots", None)
        snapshots = {}
        if callable(read):
            for offset in range(0, len(rows), 16):
                keys = [row.id for row in rows[offset:offset + 16]]
                try:
                    snapshots.update(await read(keys, owner.cfg.tracker.project_slug))
                except Exception:
                    pass  # Existing strict history readers retain the unknown original.
        return snapshots

    async def hydrate_history(owner, rows):
        resolve = getattr(owner, "_resolve_current_state", None)
        if not callable(resolve):
            return
        pending = [row for row in rows if unresolved_history(owner, row)]
        # Recover local uncertain results first: their held custody must not
        # wait for a complete walk of unrelated management gates.
        path_for = getattr(owner, "_settlement_path", None)
        local = [row for row in pending if callable(path_for)
                 and (path_for(row) / ".stokowski/settlement.json").is_file()]
        older = [row for row in pending if row not in local]
        for group in (local, older):
            snapshots = await history_snapshots(owner, group) if group else {}
            for issue in group:
                if not unresolved_history(owner, issue):
                    continue
                snapshot = snapshots.get(issue.id)
                comments = snapshot[1] if snapshot is not None and snapshot[0] is not None else None
                owner._last_issues.setdefault(issue.id, issue)
                try:
                    await resolve(issue, comments=comments)
                except Exception as exc:
                    logging.getLogger(__name__).warning("Historical Native hydration held issue=%s error=%s",
                                                        issue.identifier, type(exc).__name__)

        rebuild = getattr(owner, "_rebuild_gates_from_linear", None)
        gate_states = getattr(getattr(owner, "cfg", None), "gate_linear_states", None)
        if (not callable(rebuild) or not callable(gate_states)
                or getattr(owner, "_uif_intake_gate_history_hydrated", False)):
            return
        states = list(gate_states())
        rework = owner.cfg.linear_states.rework
        if rework and rework not in states:
            states.append(rework)
        if not states:
            return
        client = owner._ensure_linear_client()
        marker = historical_gate_read.set((owner, asyncio.current_task(), None))
        try:
            gates = await client.fetch_issues_by_states(owner.cfg.tracker.project_slug, states)
        finally:
            historical_gate_read.reset(marker)
        snapshots = await history_snapshots(owner, gates) if gates else {}
        comments = {key:value[1] for key,value in snapshots.items()
                    if value is not None and value[0] is not None}
        marker = historical_gate_read.set((owner, asyncio.current_task(), gates))
        cached = historical_comments.set((asyncio.current_task(), comments))
        try:
            # Only Core's read/in-memory reconstruction is unfiltered. The
            # actual tick, gate responses/refresh, cleanup and effect guards
            # remain scoped. Previously captured originals are excluded above.
            await rebuild()
        finally:
            historical_comments.reset(cached)
            historical_gate_read.reset(marker)
        if all(not unresolved_history(owner, issue) for issue in gates):
            owner._uif_intake_gate_history_hydrated = True

    def scoped_pass(run):
        @wraps(run)
        async def run_for_scope(owner, *args, **kwargs):
            marker = poll_task.set(asyncio.current_task() if owner.project_name == project else None)
            original_owner = poll_owner.set(owner if owner.project_name == project else None)
            try:
                return await run(owner, *args, **kwargs)
            finally:
                poll_owner.reset(original_owner)
                poll_task.reset(marker)
        return run_for_scope

    def issue_list(read, *, candidates=False):
        @wraps(read)
        async def scoped_read(client, *args, **kwargs):
            hydration = historical_gate_read.get()
            if hydration is not None and hydration[1] is asyncio.current_task() and hydration[2] is not None:
                return hydration[2]
            rows = await read(client, *args, **kwargs)
            hydration = historical_gate_read.get()
            if hydration is not None and hydration[1] is asyncio.current_task():
                return [row for row in rows if unresolved_history(hydration[0], row)]
            if poll_task.get() is asyncio.current_task():
                if candidates:
                    try:
                        await hydrate_history(poll_owner.get(), rows)
                    except Exception as exc:
                        logging.getLogger(__name__).warning("Historical Native read remains unavailable: %s",
                                                            type(exc).__name__)
                return [row for row in rows if row.id in selected]
            return rows
        return scoped_read

    comment_read = getattr(client_type, "fetch_comments", None)
    if callable(comment_read):
        @wraps(comment_read)
        async def cached_history_comments(client, issue_id, *args, **kwargs):
            cached = historical_comments.get()
            if cached is not None and cached[0] is asyncio.current_task() and issue_id in cached[1]:
                return cached[1][issue_id]
            return await comment_read(client, issue_id, *args, **kwargs)
        client_type.fetch_comments = cached_history_comments

    state_read = client_type.fetch_issue_states_by_ids

    @wraps(state_read)
    async def scoped_states(client, issue_ids):
        if poll_task.get() is asyncio.current_task():
            issue_ids = [key for key in issue_ids if key in selected]
            if not issue_ids:
                return {}
        return await state_read(client, issue_ids)

    eligible = owner_type._is_eligible
    retry = owner_type._handle_retry
    settle = owner_type._resume_settlement

    def may_advance(owner, issue_id):
        return owner.project_name != project or issue_id in selected

    @wraps(eligible)
    def scoped_eligible(owner, issue, *args, **kwargs):
        return may_advance(owner, issue.id) and eligible(owner, issue, *args, **kwargs)

    @wraps(retry)
    async def scoped_retry(owner, issue_id, *args, **kwargs):
        if may_advance(owner, issue_id):
            return await retry(owner, issue_id, *args, **kwargs)

    @wraps(settle)
    async def scoped_settlement(owner, issue, *args, **kwargs):
        if may_advance(owner, issue.id):
            return await settle(owner, issue, *args, **kwargs)
        return False

    client_type.fetch_candidate_issues = issue_list(client_type.fetch_candidate_issues, candidates=True)
    client_type.fetch_issues_by_states = issue_list(client_type.fetch_issues_by_states)
    client_type.fetch_issue_states_by_ids = scoped_states
    owner_type._tick = scoped_pass(owner_type._tick)
    owner_type._startup_cleanup = scoped_pass(owner_type._startup_cleanup)
    owner_type._is_eligible = scoped_eligible
    owner_type._handle_retry = scoped_retry
    owner_type._resume_settlement = scoped_settlement
    owner_type._uif_intake_scope = (project, selected)
