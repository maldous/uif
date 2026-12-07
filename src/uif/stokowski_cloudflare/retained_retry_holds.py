"""Restore paused retry bookkeeping before a detached Native owner starts.

The archive is evidence, not ownership. These rows have no live deadline or
native retry context. Run no retry, provider, Linear, or workspace action.
"""
from dataclasses import dataclass
import re
from uuid import UUID

from ..handoff_store import require


@dataclass(frozen=True)
class HeldRetry:
    issue_id: str
    identifier: str
    attempt: int

    def __post_init__(self):
        require(type(self.issue_id) is str and str(UUID(self.issue_id)) == self.issue_id
                and type(self.identifier) is str
                and re.fullmatch(r"[A-Z][A-Z0-9]+-[1-9][0-9]*", self.identifier)
                and type(self.attempt) is int and self.attempt > 0,
                "retained_retry_scope")


def restore_detached_retry_holds(owner, rows, *, project, retry_entry):
    """Populate the real dashboard rows; keep them out of every retry entrypoint.

    Invoke only on the cold replacement, with the exact retry projection from
    the separately pinned, verified checkpoint. This does not make the owner
    eligible for production start or replace existing startup/cleanup rules.
    """
    require(type(project) is str and owner.project_name == project
            and not owner._running and not owner.retry_attempts
            and not owner.running and not owner._retry_timers
            and not owner.claimed and type(rows) is list and bool(rows),
            "retained_retry_owner_not_cold")
    holds = []
    for row in rows:
        require(type(row) is dict and set(row) == {
            "issue_id", "issue_identifier", "session_id", "state_name", "status", "attempt", "error",
        } and row["error"] == "paused" and
            all(row[key] is None for key in ("session_id", "state_name", "status")),
            "retained_retry_not_a_paused_row")
        holds.append(HeldRetry(row["issue_id"], row["issue_identifier"], row["attempt"]))
    ids = {hold.issue_id for hold in holds}
    require(len(ids) == len(holds) == len({hold.identifier for hold in holds}),
            "retained_retry_duplicate")
    entries = {hold.issue_id: retry_entry(issue_id=hold.issue_id, identifier=hold.identifier,
                 attempt=hold.attempt, due_at_ms=0, error="paused") for hold in holds}

    eligible, dispatch = owner._is_eligible, owner._dispatch
    schedule, handle = owner._schedule_retry, owner._handle_retry

    def held_eligible(issue, *args, **kwargs):
        return issue.id not in ids and eligible(issue, *args, **kwargs)

    def held_dispatch(issue, *args, **kwargs):
        if issue.id not in ids:
            return dispatch(issue, *args, **kwargs)

    def held_schedule(issue, *args, **kwargs):
        if issue.id not in ids:
            return schedule(issue, *args, **kwargs)

    async def held_handle(issue_id, *args, **kwargs):
        if issue_id not in ids:
            return await handle(issue_id, *args, **kwargs)

    owner._is_eligible = held_eligible
    owner._dispatch = held_dispatch
    owner._schedule_retry = held_schedule
    owner._handle_retry = held_handle
    owner.retry_attempts.update(entries)
    owner._retained_startup_retry_ids = frozenset(ids)
    return tuple(holds)


def bind_retained_startup(path, expected_sha256):
    """Load the installer's protected projection, not operator-supplied issue data."""
    from ..effect_authority import pinned_sha
    from ..handoff_store import digest
    from .remote_authority import protected_record

    record = protected_record(path)
    require(type(record) is dict and set(record) == {
        "schema", "project", "checkpoint_sha256", "paused_projects", "retrying",
    } and record["schema"] == "uif.native-retained-startup/1"
        and digest(record) == pinned_sha(expected_sha256)
        and type(record["project"]) is str
        and type(record["paused_projects"]) is list
        and all(type(name) is str and name for name in record["paused_projects"])
        and len(set(record["paused_projects"])) == len(record["paused_projects"])
        and record["project"] in record["paused_projects"]
        and type(record["retrying"]) is list and bool(record["retrying"]),
        "native_retained_startup_binding")
    pinned_sha(record["checkpoint_sha256"])

    def before_register(owner):
        from stokowski.models import RetryEntry

        require(owner.project_name in record["paused_projects"] and owner.pool is not None
                and owner.pool.total_running() == 0, "native_retained_startup_active")
        for name in record["paused_projects"]:
            owner.pool.pause(name)
        if owner.project_name != record["project"]:
            return None
        holds = restore_detached_retry_holds(owner, record["retrying"],
                                            project=record["project"], retry_entry=RetryEntry)
        # This profile starts parked. Terminal-state cleanup could delete the
        # workspaces before exact retained effects can be reconciled.
        cleanup = owner._startup_cleanup

        async def preserve_checkpoint_on_start():
            owner._startup_cleanup = cleanup

        owner._startup_cleanup = preserve_checkpoint_on_start
        return holds

    return before_register
