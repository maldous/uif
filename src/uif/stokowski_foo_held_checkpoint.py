"""Read-only checkpointing of an excluded Native failed projection."""
from dataclasses import dataclass
import re
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import require

_CUSTODY = frozenset(("claim_sha256", "fence_sha256", "journal_sha256",
                      "replay_fence_sha256", "owner_sha256", "workspace_sha256",
                      "original_sha256"))
_FIELDS = ("issue_id", "issue_identifier", "attempt", "state_name", "status", "session_id", "error")


def _pins(value):
    require(type(value) is dict and set(value) == _CUSTODY, "foo_held_checkpoint_custody")
    return {key: pinned_sha(value[key]) for key in _CUSTODY}


def _same(left, right):
    return (type(left) is dict and type(right) is dict and set(left) == set(right)
            and all(type(left[key]) is type(right[key]) and left[key] == right[key] for key in left))


@dataclass(frozen=True)
class HeldNativeFailedCheckpoint:
    row: dict

    def __post_init__(self):
        require(type(self.row) is dict and set(self.row) == set(_FIELDS) | _CUSTODY,
                "foo_held_checkpoint_row")
        require(type(self.row["issue_id"]) is str and str(UUID(self.row["issue_id"])) == self.row["issue_id"]
                and type(self.row["issue_identifier"]) is str
                and re.fullmatch(r"[A-Z][A-Z0-9]+-[1-9][0-9]*", self.row["issue_identifier"])
                and (self.row["attempt"] is None or type(self.row["attempt"]) is int and self.row["attempt"] > 0)
                and type(self.row["state_name"]) is str and re.fullmatch(r"[a-z][a-z0-9_-]{0,127}", self.row["state_name"])
                and self.row["status"] == "failed"
                and (self.row["session_id"] is None or type(self.row["session_id"]) is str)
                and (self.row["error"] is None or type(self.row["error"]) is str), "foo_held_checkpoint_row")
        _pins({key: self.row[key] for key in _CUSTODY})


def capture_foo_held_failed_checkpoint(owner, *, project, issue_id, issue_identifier,
                                       read_custody, verify_exclusion):
    """Snapshot one target without removing or reclassifying any owner row."""
    import asyncio
    from stokowski.models import RunAttempt
    from stokowski.pool import ConcurrencyPool

    require(type(project) is str and callable(read_custody) and callable(verify_exclusion)
            and verify_exclusion() is True, "foo_held_checkpoint_exclusion")

    def projection():
        pool = getattr(owner, "pool", None)
        slots = getattr(owner, "_slot_held", None)
        running = getattr(owner, "running", None)
        claimed = getattr(owner, "claimed", None)
        tasks = getattr(owner, "_tasks", None)
        timers = getattr(owner, "_retry_timers", None)
        require(type(pool) is ConcurrencyPool and owner.project_name == project and owner._running is True
                and type(running) is dict and type(claimed) is set and type(slots) is set
                and type(tasks) is dict and type(timers) is dict and pool.is_paused(project)
                and set(pool.per_project_caps) <= pool.paused
                and set(pool.running_per_project) <= pool.paused
                and issue_id in running and issue_id in claimed and slots == {issue_id}
                and claimed <= set(running) and not timers
                # A failed exit may leave its completed Core task in the map.
                # Observe it on the owner loop without clearing or joining it.
                and all(isinstance(task, asyncio.Task) and task.done()
                        and not task.cancelled() and not task.cancelling()
                        and task.get_loop() is asyncio.get_running_loop() for task in tasks.values())
                and pool.project_running(project) == pool.total_running() == 1,
                "foo_held_checkpoint_owner")
        attempt = running[issue_id]
        require(type(attempt) is RunAttempt and all(field in vars(attempt) for field in _FIELDS)
                and attempt.issue_id == issue_id and attempt.issue_identifier == issue_identifier
                and attempt.status == "failed"
                and all(candidate.status == "settling" for key, candidate in running.items() if key != issue_id),
                "foo_held_checkpoint_attempt")
        row = {field: getattr(attempt, field) for field in _FIELDS}
        shape = (tuple((key, id(candidate), candidate.status) for key, candidate in sorted(running.items())),
                 frozenset(claimed), frozenset(slots), tuple((key, id(task), task.done())
                 for key, task in sorted(tasks.items())), dict(pool.running_per_project), frozenset(pool.paused))
        return row, shape

    before, shape = projection()
    custody = _pins(read_custody())
    after, after_shape = projection()
    require(verify_exclusion() is True and _same(before, after) and shape == after_shape,
            "foo_held_checkpoint_changed")
    return HeldNativeFailedCheckpoint(before | custody)


def bind_foo_held_failed_verifier(checkpoint, *, read_custody, verify_exclusion):
    """Bind a v2 verifier to independent pin readers; it has no side effects."""
    require(type(checkpoint) is HeldNativeFailedCheckpoint and callable(read_custody)
            and callable(verify_exclusion), "foo_held_checkpoint_binding")
    expected = dict(checkpoint.row)

    def verify_failed(row):
        require(verify_exclusion() is True and _same(row, expected),
                "foo_held_checkpoint_changed")
        require(_pins(read_custody()) == {key: expected[key] for key in _CUSTODY}
                and verify_exclusion() is True, "foo_held_checkpoint_custody_changed")
        return True

    return verify_failed
