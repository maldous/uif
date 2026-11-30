"""Read-only projection of observations already collected by runtime owners."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class PollResult(str, Enum):
    EMPTY = "empty"
    WORK_SEEN = "work_seen"
    FAILING = "failing"
    HELD = "held"


_SUCCESSFUL_RESULTS = frozenset({PollResult.EMPTY, PollResult.WORK_SEEN})


class ProjectState(str, Enum):
    DISABLED = "disabled"
    UNOBSERVED = "unobserved"
    EMPTY = "empty"
    WORK_SEEN = "work_seen"
    FAILING = "failing"
    HELD = "held"


def _require_time(value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("an observed timestamp must be timezone-aware")


@dataclass(frozen=True)
class PollObservation:
    at: datetime
    result: PollResult
    detail: str | None = None

    def __post_init__(self):
        _require_time(self.at)
        if not isinstance(self.result, PollResult):
            raise TypeError("poll result must be a PollResult")


@dataclass(frozen=True)
class PendingOriginal:
    original_id: str
    since: datetime
    next_readback: str
    hold_reason: str | None = None

    def __post_init__(self):
        _require_time(self.since)
        if not self.original_id.strip() or not self.next_readback.strip():
            raise ValueError("pending original needs its identity and existing readback")


@dataclass(frozen=True)
class DistinctPickup:
    issue_id: str
    original_id: str
    at: datetime

    def __post_init__(self):
        _require_time(self.at)
        if not self.issue_id.strip() or not self.original_id.strip():
            raise ValueError("distinct pickup needs an observed issue and original")


@dataclass(frozen=True)
class ProjectObservation:
    project: str
    active: bool
    last_poll: PollObservation | None = None
    # None means pending-original coverage was not observed; () means observed empty.
    pending_originals: tuple[PendingOriginal, ...] | None = None
    # An owner-confirmed distinct pickup, not a scheduled turn or replay.
    last_distinct_pickup: DistinctPickup | None = None
    project_hold: str | None = None
    last_successful_poll: PollObservation | None = None

    def __post_init__(self):
        if not self.project.strip() or type(self.active) is not bool:
            raise ValueError("configured project and explicit active flag are required")
        success = self.last_successful_poll
        if success is not None:
            if success.result not in _SUCCESSFUL_RESULTS:
                raise ValueError("last successful poll must be a successful observation")
            poll = self.last_poll
            if poll is None or success.at > poll.at or (success.at == poll.at and success != poll):
                raise ValueError("last successful poll contradicts latest poll")


@dataclass(frozen=True)
class ProjectStatus:
    project: str
    active: bool
    state: ProjectState
    last_poll: PollObservation | None
    pending_observed: bool
    oldest_pending_original: PendingOriginal | None
    last_distinct_pickup: DistinctPickup | None
    project_hold: str | None
    last_successful_poll: PollObservation | None = None


def summarize_projects(observations: tuple[ProjectObservation, ...]) -> tuple[ProjectStatus, ...]:
    """Summarize configured projects without polling or treating status as admission.

    A project hold affects its own state. An individual held original remains
    visible without implying the project is unable to process other work.
    """
    seen = set()
    summaries = []
    for observation in observations:
        if observation.project in seen:
            raise ValueError("duplicate configured project observation")
        seen.add(observation.project)
        poll = observation.last_poll
        if not observation.active:
            state = ProjectState.DISABLED
        elif observation.project_hold:
            state = ProjectState.HELD
        elif poll is None:
            state = ProjectState.UNOBSERVED
        else:
            state = ProjectState(poll.result.value)
        success = poll if poll is not None and poll.result in _SUCCESSFUL_RESULTS else observation.last_successful_poll
        pending = observation.pending_originals
        oldest = min(pending or (), key=lambda item: (item.since, item.original_id), default=None)
        summaries.append(ProjectStatus(
            observation.project, observation.active, state, poll,
            pending is not None, oldest, observation.last_distinct_pickup, observation.project_hold,
            success,
        ))
    return tuple(summaries)
