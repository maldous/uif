"""Restrict one selected Native project to its authorized issues during rollout."""
import asyncio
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

    def scoped_pass(run):
        @wraps(run)
        async def run_for_scope(owner, *args, **kwargs):
            marker = poll_task.set(asyncio.current_task() if owner.project_name == project else None)
            try:
                return await run(owner, *args, **kwargs)
            finally:
                poll_task.reset(marker)
        return run_for_scope

    def issue_list(read):
        @wraps(read)
        async def scoped_read(client, *args, **kwargs):
            rows = await read(client, *args, **kwargs)
            if poll_task.get() is asyncio.current_task():
                return [row for row in rows if row.id in selected]
            return rows
        return scoped_read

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

    client_type.fetch_candidate_issues = issue_list(client_type.fetch_candidate_issues)
    client_type.fetch_issues_by_states = issue_list(client_type.fetch_issues_by_states)
    client_type.fetch_issue_states_by_ids = scoped_states
    owner_type._tick = scoped_pass(owner_type._tick)
    owner_type._startup_cleanup = scoped_pass(owner_type._startup_cleanup)
    owner_type._is_eligible = scoped_eligible
    owner_type._handle_retry = scoped_retry
    owner_type._resume_settlement = scoped_settlement
    owner_type._uif_intake_scope = (project, selected)
