"""Pure, offline custody inventory for review rehearsal only."""
from dataclasses import asdict, dataclass
from enum import Enum
import json
import re
from uuid import UUID


class Missing(Enum):
    UNAVAILABLE = "unavailable"


UNAVAILABLE = Missing.UNAVAILABLE
_SHA = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class Reservation:
    ordinal: int
    issue_id: object
    fence_sha256: str
    claim_sha256: str
    journal_sha256: str
    replay_sha256: str
    owner_binding_sha256: str
    unknown_outcome_hold_sha256: str
    generation_sha256: str
    authority_attempt_sha256: str
    # Owner roles whose pending-operation index covers this held outcome.
    boundaries: tuple[str, ...]
    project: str
    kind: str
    scope_sha256: str


@dataclass(frozen=True)
class SettlementLink:
    issue_id: str
    fence_sha256: str
    claim_sha256: str
    journal_sha256: str
    replay_sha256: str
    continuation_sha256: str
    workspace_sha256: str
    settlement_sha256: str
    authority_attempt_sha256: str


@dataclass(frozen=True)
class PausedRetry:
    issue_id: str
    identifier: str
    attempt: int
    error: str
    session_id: object
    state_name: object
    status: object
    timer_present: bool


@dataclass(frozen=True)
class FailedHold:
    issue_id: str
    claim_sha256: str
    workspace_sha256: str
    admission_sha256: str
    attempt: object
    error: object
    session_id: object
    status: str
    occupied: bool
    unresolved_outcome: object
    state_name: str
    active_task: bool
    timer_present: bool


@dataclass(frozen=True)
class HistoricalEvidence:
    reference: str
    sha256: str


@dataclass(frozen=True)
class Inventory:
    reservations: tuple[Reservation, ...]
    settlements: tuple[SettlementLink, ...]
    paused_retries: tuple[PausedRetry, ...]
    failed_hold: FailedHold
    historical_evidence: HistoricalEvidence


def _require(value, message):
    if not value:
        raise ValueError(message)


def _sha(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def _issue(value):
    return type(value) is str and str(UUID(value)) == value


def validate_inventory(inventory):
    """Validate one complete immutable review input; never infer missing data."""
    _require(type(inventory) is Inventory, "inventory type")
    reservations = inventory.reservations
    _require(type(reservations) is tuple and len(reservations) == 17
             and all(type(row) is Reservation for row in reservations), "17 ordered reservations")
    # These are lower bounds for the incident exercise. The actual owners
    # have to enumerate additional boundaries and external originals.
    kinds = {"settling": 7, "author-admission": 2, "ordinary-start": 5,
             "receiving": 1, "canceled-missing-workspace": 1, "opaque": 1}
    for kind, count in kinds.items():
        _require(sum(row.kind == kind for row in reservations) == count, "wrong custody group")
    for ordinal, row in enumerate(reservations, 1):
        required = {"authority"}
        if row.kind == "opaque":
            _require(row.project == "opaque" and row.issue_id is UNAVAILABLE, "unrelated scope")
        else:
            _require(row.project == "UIF" and _issue(row.issue_id), "expected UIF identity")
            required.update(("native", "control", "workspace"))
            if row.kind != "canceled-missing-workspace":
                required.add("provider")
            if row.kind in ("receiving", "settling"):
                required.add("review")
        _require(type(row.boundaries) is tuple and row.boundaries
                 and all(type(r) is str and r for r in row.boundaries)
                 and required.issubset(row.boundaries)
                 and len(set(row.boundaries)) == len(row.boundaries), "reservation owner coverage")
        _require(type(row.ordinal) is int and row.ordinal == ordinal and _sha(row.scope_sha256)
                 and all(_sha(value) for value in (row.fence_sha256, row.claim_sha256,
                     row.journal_sha256, row.replay_sha256, row.owner_binding_sha256,
                     row.unknown_outcome_hold_sha256, row.generation_sha256,
                     row.authority_attempt_sha256)), "reservation fields")
    _require(sum(row.issue_id is UNAVAILABLE for row in reservations) == 1
             and sum(type(row.issue_id) is str for row in reservations) == 16,
             "opaque reservation")
    for name in ("fence_sha256", "claim_sha256", "authority_attempt_sha256", "unknown_outcome_hold_sha256"):
        _require(len({getattr(row, name) for row in reservations}) == len(reservations),
                 "unique reservation custody")
    by_issue = {row.issue_id: row for row in reservations if type(row.issue_id) is str}
    _require(len(by_issue) == 16, "unique reservation custody")

    settlements = inventory.settlements
    _require(type(settlements) is tuple and len(settlements) == 7
             and all(type(row) is SettlementLink for row in settlements), "seven settlement links")
    _require(len({row.issue_id for row in settlements}) == len(settlements), "unique settlement links")
    _require(len({row.settlement_sha256 for row in settlements}) == len(settlements),
             "unique settlement links")
    for row in settlements:
        original = by_issue.get(row.issue_id)
        _require(original is not None and original.kind == "settling"
                 and (row.fence_sha256, row.claim_sha256, row.journal_sha256,
                 row.replay_sha256) == (original.fence_sha256, original.claim_sha256,
                 original.journal_sha256, original.replay_sha256)
                 and _sha(row.continuation_sha256) and _sha(row.workspace_sha256)
                 and _sha(row.settlement_sha256)
                 and row.authority_attempt_sha256 == original.authority_attempt_sha256,
                 "settlement custody link")

    retries = inventory.paused_retries
    _require(type(retries) is tuple and len(retries) == 2 and all(type(row) is PausedRetry for row in retries),
             "two paused retries")
    _require(len({row.issue_id for row in retries}) == 2
             and len({row.identifier for row in retries}) == 2
             and all(_issue(row.issue_id) and type(row.identifier) is str and row.identifier
                     and type(row.attempt) is int and row.attempt > 0 and row.error == "paused"
                     and row.session_id is None and row.state_name is None and row.status is None
                     and row.timer_present is False for row in retries)
             and not {row.issue_id for row in retries} & set(by_issue), "paused retries")
    failed = inventory.failed_hold
    _require(type(failed) is FailedHold and _issue(failed.issue_id)
             and failed.attempt is UNAVAILABLE and failed.error is UNAVAILABLE
             and failed.session_id is None and failed.status == "failed" and failed.occupied is True
             and failed.state_name == "investigate"
             and failed.active_task is False and failed.timer_present is False
             and failed.unresolved_outcome is UNAVAILABLE
             and all(_sha(value) for value in (failed.claim_sha256, failed.workspace_sha256,
                                                failed.admission_sha256))
             and failed.issue_id not in {row.issue_id for row in retries}, "failed hold unknowns")
    original = by_issue.get(failed.issue_id)
    _require(original is not None and original.kind == "author-admission"
             and original.claim_sha256 == failed.claim_sha256, "failed hold claim binding")
    _require(failed.issue_id not in {row.issue_id for row in settlements}, "failed hold not settling")

    evidence = inventory.historical_evidence
    _require(type(evidence) is HistoricalEvidence and type(evidence.reference) is str
             and evidence.reference and _sha(evidence.sha256), "historical evidence")


def inventory_bytes(inventory):
    """Canonical fixture encoding. Unknown is a tagged value, never JSON null."""
    validate_inventory(inventory)

    def tagged(value):
        _require(value is UNAVAILABLE, "unsupported inventory value")
        return {"evidence": value.value}

    return json.dumps(asdict(inventory), default=tagged, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")
