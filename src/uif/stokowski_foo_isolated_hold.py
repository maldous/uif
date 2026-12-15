"""Typed inert projection for one authenticated failed original with unavailable fields."""
from dataclasses import dataclass, fields
import re
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import decode, require, wire


@dataclass(frozen=True)
class Unavailable:
    """A witnessed missing original, deliberately distinct from known null."""
    field: str

    def __post_init__(self):
        require(self.field in {"attempt", "error"}, "foo_isolated_hold_unavailable")


@dataclass(frozen=True)
class IsolatedUnavailableReservation:
    issue_id: str
    issue_identifier: str
    attempt: Unavailable
    state_name: str
    status: str
    session_id: str | None
    error: Unavailable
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
                and type(self.attempt) is Unavailable and self.attempt.field == "attempt"
                and type(self.state_name) is str
                and re.fullmatch(r"[a-z][a-z0-9_-]{0,127}", self.state_name)
                and self.status == "failed" and self.session_id is None
                and type(self.error) is Unavailable and self.error.field == "error",
                "foo_isolated_hold_unavailable")
        for value in (self.claim_sha256, self.fence_sha256, self.journal_sha256,
                      self.replay_fence_sha256, self.owner_sha256,
                      self.workspace_sha256, self.original_sha256):
            pinned_sha(value)


@dataclass(frozen=True)
class InertUnavailableHold:
    """A failed original quarantined outside Core's RunAttempt state machine."""
    direction: str
    reservation: IsolatedUnavailableReservation

    def __post_init__(self):
        require(self.direction in {"forward", "rollback"}
                and type(self.reservation) is IsolatedUnavailableReservation,
                "foo_isolated_hold_scope")


def _record(hold):
    """The verifier gets the exact source row, with direction kept distinct."""
    return {"direction": hold.direction,
            **{field.name: getattr(hold.reservation, field.name)
               for field in fields(hold.reservation)}}


def encode_inert_hold(hold):
    """Serialize a comparison original. This is never authority to restore."""
    require(type(hold) is InertUnavailableHold, "foo_isolated_hold_scope")
    result = _record(hold)
    for name in ("attempt", "error"):
        result[name] = {"unavailable": name}
    return wire(dict(schema="uif.isolated-failed-original/1", hold=result))


def parse_inert_original(raw, *, direction):
    """Parse only. No owner evidence is created by decoding a row."""
    value = decode(raw, limit=8192)
    require(type(value) is dict and set(value) == {"schema", "hold"}
            and value["schema"] == "uif.isolated-failed-original/1"
            and wire(value) == raw and type(value["hold"]) is dict, "foo_isolated_hold_original")
    row = value["hold"].copy()
    require(row.pop("direction", None) == direction
            and set(row) == {f.name for f in fields(IsolatedUnavailableReservation)},
            "foo_isolated_hold_direction")
    for name in ("attempt", "error"):
        require(row[name] == {"unavailable": name}, "foo_isolated_hold_unavailable")
        row[name] = Unavailable(name)
    return InertUnavailableHold(direction, IsolatedUnavailableReservation(**row))


def read_inert_original(raw, *, direction, verify):
    hold = parse_inert_original(raw, direction=direction)
    return authenticate_inert_unavailable_hold(direction, hold.reservation, verify=verify)


def authenticate_inert_unavailable_hold(direction, row, *, verify):
    reservation = row if type(row) is IsolatedUnavailableReservation else IsolatedUnavailableReservation(**row)
    hold = InertUnavailableHold(direction, reservation)
    require(callable(verify) and verify(_record(hold)) is True, "foo_isolated_hold_unverified")
    return hold


def scoped_settling_slot_ids(owner):
    """Return only authenticated pre-session settlements that retain a slot.

    A null Core session never implies occupancy.  It is eligible here only
    when the retained scoped Author original and the live ``RunAttempt`` bind
    the exact same issue, state, and attempt.
    """
    from stokowski.models import RunAttempt
    from .stokowski_foo_held_settlements import scoped_settlement_original

    require(type(getattr(owner, "running", None)) is dict,
            "foo_isolated_hold_scoped_slots")
    result = set()
    for issue_id, attempt in owner.running.items():
        if getattr(attempt, "session_id", None) is not None:
            continue
        require(type(attempt) is RunAttempt and attempt.status == "settling",
                "foo_isolated_hold_scoped_identity")
        record = getattr(attempt, "settlement_record", None)
        scoped_settlement_original(record)
        require(type(issue_id) is str and attempt.issue_id == issue_id
                and record.get("issue_id") == issue_id
                and record.get("identifier") == attempt.issue_identifier
                and record.get("state") == attempt.state_name == "investigate"
                and "attempt" in record and wire(record["attempt"]) == wire(attempt.attempt),
                "foo_isolated_hold_scoped_identity")
        result.add(issue_id)
    return frozenset(result)


def restore_inert_unavailable_hold(owner, hold, *, project, verify):
    """Park an unknown failed original outside Core's RunAttempt state machine."""
    from stokowski.pool import ConcurrencyPool

    require(type(hold) is InertUnavailableHold and type(project) is str
            and callable(verify) and verify(_record(hold)) is True
            and owner.project_name == project == "UIF"
            and hold.reservation.issue_identifier.startswith(project + "-")
            and type(owner.running) is dict and type(owner.claimed) is set
            and type(owner._slot_held) is set and not owner._slot_held
            and not owner._tasks and not owner._retry_timers
            and owner.claimed == set(owner.running)
            and not (set(owner.running) & set(owner.retry_attempts))
            and all(entry.error == "paused" for entry in owner.retry_attempts.values())
            and owner._running is False
            and hold.reservation.issue_id not in owner.running
            and hold.reservation.issue_id not in owner.claimed
            and hold.reservation.issue_id not in owner.retry_attempts
            and not getattr(owner, "_uif_isolated_unavailable_holds", {})
            and all(getattr(attempt, "status", None) == "settling"
                    for attempt in owner.running.values())
            and all(callable(getattr(owner, name, None)) for name in (
                "_is_eligible", "_dispatch", "_schedule_retry", "_handle_retry",
                "_release_slot", "_observe_terminal", "_claim_slot", "_retains_recipient_entry")), "foo_isolated_hold_cold")
    pool = owner.pool
    require(type(pool) is ConcurrencyPool and pool.is_paused(project) and pool.total_running() == 0
            and pool.project_running(project) == 0 and all(pool.is_paused(name) for name in pool.per_project_caps)
            and pool.global_cap >= 1 and (pool.project_cap(project) is None or pool.project_cap(project) >= 1),
            "foo_isolated_hold_pool")
    issue_id = hold.reservation.issue_id
    pool.running_per_project[project] = 1
    owner.claimed.add(issue_id)
    owner._slot_held.add(issue_id)
    owner._uif_isolated_unavailable_holds = {issue_id: hold}
    _install_inert_guards(owner, frozenset({issue_id}), frozenset({hold.reservation.issue_identifier}))
    return hold


def _install_inert_guards(owner, ids, identifiers):
    eligible, dispatch = owner._is_eligible, owner._dispatch
    schedule, retry, release = owner._schedule_retry, owner._handle_retry, owner._release_slot
    terminal = owner._observe_terminal
    claim, retain = owner._claim_slot, owner._retains_recipient_entry

    def held_claim(issue_id):
        return issue_id not in ids and claim(issue_id)

    def held_workspace(workspace_root, issue_identifier):
        return issue_identifier in identifiers or retain(workspace_root, issue_identifier)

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

    def held_terminal(issue, *args, **kwargs):
        return False if issue.id in ids else terminal(issue, *args, **kwargs)

    owner._claim_slot, owner._retains_recipient_entry = held_claim, held_workspace
    owner._is_eligible, owner._dispatch, owner._schedule_retry = held_eligible, held_dispatch, held_schedule
    owner._handle_retry, owner._release_slot, owner._observe_terminal = held_retry, held_release, held_terminal


def read_inert_unavailable_hold(owner, hold, *, resume_projects=None):
    """Observe the same unavailable slot on either side of a UIF-only resume."""
    require(type(hold) is InertUnavailableHold, "foo_isolated_hold_scope")
    if resume_projects is None:
        paused = (all(name in owner.pool.paused for name in owner.pool.per_project_caps)
                  and owner.pool.is_paused(owner.project_name))
    else:
        require(type(resume_projects) is tuple and len(resume_projects) == 6
                and all(type(name) is str and name for name in resume_projects)
                and 'UIF' in resume_projects and resume_projects == tuple(sorted(set(resume_projects)))
                and owner.project_name == 'UIF' and type(hold) is InertUnavailableHold
                and hold.direction == 'forward', 'foo_isolated_hold_resume_scope')
        roster = set(resume_projects)
        require(set(owner.pool.per_project_caps) <= roster
                and owner.pool.paused in (roster, roster - {'UIF'})
                and all(owner.pool.is_paused(name) == (name in owner.pool.paused)
                        for name in roster), 'foo_isolated_hold_resume_scope')
        paused = True
    scoped = scoped_settling_slot_ids(owner)
    expected_slots = scoped | {hold.reservation.issue_id}
    require(type(owner._slot_held) is set and owner._slot_held == expected_slots,
            "foo_isolated_hold_retained_slots")
    require(owner.pool.project_running(owner.project_name) == owner.pool.total_running() == len(expected_slots),
            "foo_isolated_hold_pool_occupancy")
    require(owner._uif_isolated_unavailable_holds == {hold.reservation.issue_id: hold}
            and hold.reservation.issue_id not in owner.running and hold.reservation.issue_id in owner.claimed
            and hold.reservation.issue_id not in owner.retry_attempts
            and not owner._retry_timers and not owner._tasks
            and paused
            and owner.claimed == set(owner.running) | {hold.reservation.issue_id}
            and all(item.status == "settling" for item in owner.running.values()),
            "foo_isolated_hold_changed")
    reservation = hold.reservation
    require(reservation.status == "failed" and reservation.session_id is None
            and type(reservation.attempt) is Unavailable and reservation.attempt.field == "attempt"
            and type(reservation.error) is Unavailable and reservation.error.field == "error",
            "foo_isolated_hold_unavailable")
    return hold
