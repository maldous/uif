"""Cold Native reconstruction for a retained failed reservation.

This adapter represents an already-authorized reservation locally.  It never
creates or renews a claim, invokes a provider, contacts Linear, or writes a
journal.  The separately enrolled owner must verify every pinned original
before this code changes the cold owner's in-memory projection.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import re
from uuid import UUID

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, require


@dataclass(frozen=True)
class HeldFailedReservation:
    issue_id: str
    issue_identifier: str
    attempt: int | None
    state_name: str
    status: str
    session_id: str | None
    error: str | None
    claim_sha256: str
    fence_sha256: str
    journal_sha256: str
    replay_fence_sha256: str
    owner_sha256: str
    workspace_sha256: str
    original_sha256: str

    def __post_init__(self):
        require(type(self.issue_id) is str and str(UUID(self.issue_id)) == self.issue_id
                and type(self.issue_identifier) is str
                and re.fullmatch(r"[A-Z][A-Z0-9]+-[1-9][0-9]*", self.issue_identifier)
                and (self.attempt is None or type(self.attempt) is int and self.attempt > 0)
                and type(self.state_name) is str
                and re.fullmatch(r"[a-z][a-z0-9_-]{0,127}", self.state_name)
                and self.status == "failed"
                and (self.session_id is None or type(self.session_id) is str)
                and (self.error is None or type(self.error) is str), "retained_failed_scope")
        for value in (self.claim_sha256, self.fence_sha256, self.journal_sha256,
                      self.replay_fence_sha256, self.owner_sha256,
                      self.workspace_sha256, self.original_sha256):
            pinned_sha(value)


def verify_detached_failed_holds(rows, verify_failed):
    """Return only rows whose independently owned originals still match."""
    require(type(rows) is list and bool(rows) and callable(verify_failed),
            "retained_failed_unverified")
    try:
        holds = tuple(HeldFailedReservation(**row) if type(row) is dict else None for row in rows)
    except (TypeError, ValueError) as exc:
        raise Hold("retained_failed_scope") from exc
    require(all(hold is not None for hold in holds)
            and len({hold.issue_id for hold in holds}) == len(holds)
            and len({hold.issue_identifier for hold in holds}) == len(holds),
            "retained_failed_duplicate")
    for hold in holds:
        require(verify_failed(asdict(hold)) is True, "retained_failed_unverified")
    return holds


def restore_detached_failed_holds(owner, rows, *, project, run_attempt, verify_failed):
    """Restore exact failed rows on a cold owner without admitting work.

    ``verify_failed`` is the enrolled owner-side read.  It receives an
    detached copy of the row and must return ``True`` only after comparing its claim,
    fence, journal, replay fence, workspace and owner pin at their real
    custody boundaries.  It deliberately runs before any in-memory mutation.
    """
    require(type(project) is str and owner.project_name == project
            and not owner._running and not owner.running and not owner.claimed
            and not owner._tasks and not owner._slot_held and type(rows) is list and bool(rows)
            and callable(run_attempt) and callable(verify_failed)
            and all(callable(getattr(owner, name, None)) for name in (
                "_is_eligible", "_dispatch", "_schedule_retry", "_handle_retry", "_release_slot")),
            "retained_failed_owner_not_cold")
    holds = verify_detached_failed_holds(rows, verify_failed)

    from stokowski.pool import ConcurrencyPool
    pool = owner.pool
    require(type(pool) is ConcurrencyPool and pool.total_running() == 0
            and pool.project_running(project) == 0 and pool.is_paused(project)
            and all(pool.is_paused(name) for name in pool.per_project_caps)
            and all(type(count) is int and count == 0
                    for count in pool.running_per_project.values()),
            "retained_failed_pool")
    attempts = {}
    for hold in holds:
        attempt = run_attempt(issue_id=hold.issue_id, issue_identifier=hold.issue_identifier,
                              attempt=hold.attempt, state_name=hold.state_name,
                              status=hold.status, session_id=hold.session_id,
                              error=hold.error)
        require(getattr(attempt, "issue_id", None) == hold.issue_id
                and getattr(attempt, "issue_identifier", None) == hold.issue_identifier
                and getattr(attempt, "attempt", None) == hold.attempt
                and getattr(attempt, "state_name", None) == hold.state_name
                and getattr(attempt, "status", None) == "failed"
                and getattr(attempt, "session_id", None) == hold.session_id
                and getattr(attempt, "error", None) == hold.error,
                "retained_failed_attempt")
        attempt._uif_retained_failed = hold
        # The pinned Core's reconciler recognises this marker and retains this
        # exact object, task and slot rather than retiring it from Linear state.
        attempt._uif_retained_recipient = True
        attempts[hold.issue_id] = attempt

    project_cap = pool.project_cap(project)
    require(len(attempts) <= pool.global_cap
            and (project_cap is None or len(attempts) <= project_cap),
            "retained_failed_slot")
    # This is a cold projection of already-held capacity, not a new claim.
    # Keep the pool paused; do not use its claim/release APIs.
    pool.running_per_project[project] = len(attempts)
    require(pool.is_paused(project) and pool.total_running() == len(attempts),
            "retained_failed_slot")
    owner.running.update(attempts)
    owner.claimed.update(attempts)
    owner._slot_held.update(attempts)
    _install_failed_hold_guards(owner, frozenset(attempts))
    owner._retained_startup_failed_ids = frozenset(attempts)
    return holds


def _install_failed_hold_guards(owner, ids):
    """Keep retained failures out of fresh intake and generic reconciliation."""
    eligible, dispatch = owner._is_eligible, owner._dispatch
    schedule, retry, release = owner._schedule_retry, owner._handle_retry, owner._release_slot

    def held_eligible(issue, *args, **kwargs):
        return issue.id not in ids and eligible(issue, *args, **kwargs)

    def held_dispatch(issue, *args, **kwargs):
        if issue.id not in ids:
            return dispatch(issue, *args, **kwargs)

    def held_schedule(issue, *args, **kwargs):
        if issue.id not in ids:
            return schedule(issue, *args, **kwargs)

    async def held_retry(issue_id, *args, **kwargs):
        if issue_id not in ids:
            return await retry(issue_id, *args, **kwargs)

    def held_release(issue_id):
        if issue_id not in ids:
            return release(issue_id)

    owner._is_eligible = held_eligible
    owner._dispatch = held_dispatch
    owner._schedule_retry = held_schedule
    owner._handle_retry = held_retry
    owner._release_slot = held_release
