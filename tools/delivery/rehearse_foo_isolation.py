"""Offline counterexamples for the proposed one-time recovery sequence.

All values are hypothetical. This module cannot authenticate owners, issue
receipts, acquire exclusion, select a release or authorize an action. A valid
trace ends with every lane paused. Production never imports this model.
"""
from dataclasses import dataclass
from hashlib import sha256
import re

from tools.delivery.foo_isolation_inventory import Inventory, inventory_bytes, validate_inventory


# Each boundary needs its own closed admission and stop-surviving reader.
BOUNDARIES = (
    "native", "probe", "feed-accounting", "control", "authority",
    "workspace", "provider", "review", "source", "publisher", "tracker", "destination",
)
LANES = ("ANQR", "CIX", "CQ", "Cloud", "OffMenu", "UIF")
PHASES = ("stop-entered", "isolated", "switch-entered", "forward-verified",
          "inverse-entered", "inverse-verified")


@dataclass(frozen=True)
class Cohort:
    selection: str
    native: str
    probe: str
    feed: str
    accounting: str
    epoch: str


@dataclass(frozen=True)
class Boundary:
    role: str
    owner: str
    seal: str
    surviving_reader: str
    history: str
    pending: tuple[str, ...]


@dataclass(frozen=True)
class Artifact:
    direction: str
    selection: str
    predecessor: str
    source: str
    release: str
    manifest: str
    reviewed_closure: str
    qualification: str
    preserves_held_slot: bool


@dataclass(frozen=True)
class HypotheticalGrant:
    """A test input describing a future approval. It cannot grant access."""
    scope: str
    operation: str
    writer: str
    review: str
    forward: Artifact
    inverse: Artifact
    one_use: bool
    evidence: str


@dataclass(frozen=True)
class Plan:
    # Scope binds the exact source, selector, manifest, predecessor terminal
    # and this operation's command identity. No mutable release aliases.
    scope: str
    operation: str
    writer: str
    independent_review: str
    execution_authority: HypotheticalGrant
    predecessor: Cohort
    forward: Artifact
    inverse: Artifact
    rehearsal: str
    inventory: Inventory
    barriers: tuple[Boundary, ...]
    # Non-claim operations, such as an unacknowledged accounting ingest.
    other_originals: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Context:
    plan: Plan
    phase: str
    entry: str
    active: Cohort | None


@dataclass(frozen=True)
class Readback:
    context: Context
    outcome: str
    evidence: str


@dataclass(frozen=True)
class Resolution:
    original: str
    disposition: str
    can_progress: bool
    replayable: bool
    evidence: str


@dataclass(frozen=True)
class Drain:
    context: Context
    role: str
    owner: str
    seal: str
    reader: str
    history: str
    observation: str
    unaccounted: int
    in_flight: int
    results: tuple[Resolution, ...]


@dataclass(frozen=True)
class Frame:
    context: Context
    subject: str
    invocation: str
    epoch: str
    inventory_sha256: str
    evidence: str


@dataclass(frozen=True)
class Start:
    cohort: Cohort
    native: Frame
    probe: Frame
    lost: int
    pending: int
    model_calls: int
    writes: int
    restored: Inventory


@dataclass(frozen=True)
class Step:
    phase: str
    plan: Plan
    # Same private entry before the action and on same-original readback.
    entry: str
    readback: Readback | None
    active: Cohort | None
    inventory: Inventory
    paused: tuple[str, ...]
    workers: int
    exclusive: bool
    continuous: bool
    admission_closed: bool
    old_processes: int | None
    drains: tuple[Drain, ...]
    start: Start | None


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _pin(value):
    _require(type(value) is str and re.fullmatch("[0-9a-f]{64}", value), "missing evidence pin")


def _zero(value, reason):
    _require(type(value) is int and value == 0, reason)


def _cohort(value):
    _require(type(value) is Cohort, "missing cohort")
    for pin in (value.selection, value.epoch):
        _pin(pin)
    identities = (value.native, value.probe, value.feed, value.accounting)
    _require(all(type(v) is str and re.fullmatch("[0-9a-f]{32}", v) for v in identities)
             and len(set(identities)) == len(identities), "cohort identity")
    return set(identities)


def _plan(plan):
    _require(type(plan) is Plan, "missing scope")
    for value in (plan.scope, plan.operation, plan.writer, plan.independent_review,
                  plan.rehearsal):
        _pin(value)
    grant = plan.execution_authority
    _require(type(grant) is HypotheticalGrant and grant.one_use is True
             and (grant.scope, grant.operation, grant.writer, grant.review, grant.forward, grant.inverse)
             == (plan.scope, plan.operation, plan.writer, plan.independent_review, plan.forward, plan.inverse),
             "missing one-use authority for exact artifacts")
    _pin(grant.evidence)
    _require(len({plan.writer, plan.independent_review, grant.evidence}) == 3,
             "review and execution authority must be separate")
    _cohort(plan.predecessor)
    for direction, artifact in (("forward", plan.forward), ("inverse", plan.inverse)):
        _require(type(artifact) is Artifact and artifact.direction == direction
                 and artifact.predecessor == plan.predecessor.selection
                 and artifact.preserves_held_slot is True, "missing held artifact qualification")
        for value in (artifact.selection, artifact.source, artifact.release, artifact.manifest,
                      artifact.reviewed_closure, artifact.qualification):
            _pin(value)
    _require(plan.forward.qualification != plan.inverse.qualification
             and plan.forward.reviewed_closure != plan.inverse.reviewed_closure
             and plan.forward.manifest != plan.inverse.manifest
             and plan.forward.release != plan.inverse.release
             and len({plan.predecessor.selection, plan.forward.selection, plan.inverse.selection}) == 3,
             "bare predecessor or unqualified inverse")
    validate_inventory(plan.inventory)
    _require(type(plan.barriers) is tuple and all(type(b) is Boundary for b in plan.barriers)
             and tuple(b.role for b in plan.barriers) == BOUNDARIES, "incomplete barrier coverage")
    # The same service may cover multiple roles, but every role has a
    # distinct enrollment, barrier acknowledgement and surviving reader pin.
    for key in ("owner", "surviving_reader", "seal", "history"):
        _require(len({getattr(b, key) for b in plan.barriers}) == len(BOUNDARIES),
                 "aliased owner coverage")
    expected = {role: set() for role in BOUNDARIES}
    for claim in plan.inventory.reservations:
        for role in claim.boundaries:
            _require(role in expected, "unknown owner boundary")
            expected[role].add(claim.unknown_outcome_hold_sha256)
    _require(type(plan.other_originals) is tuple, "unbound ancillary work")
    for item in plan.other_originals:
        _require(type(item) is tuple and len(item) == 2 and item[0] in expected, "bad ancillary original")
        role, original = item
        _pin(original)
        _require(original not in expected[role], "duplicate original")
        expected[role].add(original)
    for b in plan.barriers:
        for value in (b.owner, b.seal, b.surviving_reader, b.history):
            _pin(value)
        _require(type(b.pending) is tuple and b.pending == tuple(sorted(expected[b.role])),
                 "pending inventory")
        for original in b.pending:
            _pin(original)


def _drained(barriers, drains, context, observations):
    _require(type(drains) is tuple and len(drains) == len(barriers), "missing owner reconciliation")
    for b, d in zip(barriers, drains, strict=True):
        _require(type(d) is Drain and (d.role, d.owner, d.seal, d.reader, d.history) ==
                 (b.role, b.owner, b.seal, b.surviving_reader, b.history), "owner or seal drift")
        _pin(d.observation)
        _require(d.context == context and d.observation not in observations, "stale drain")
        observations.add(d.observation)
        _zero(d.unaccounted, "uncovered owner history")
        _zero(d.in_flight, "operation can still progress")
        _require(type(d.results) is tuple and all(type(r) is Resolution for r in d.results)
                 and tuple(r.original for r in d.results) == b.pending, "missing original")
        for r in d.results:
            _require(r.disposition in ("terminal", "permanently-fenced", "unknown-inactive")
                     and r.can_progress is False and r.replayable is False, "unresolved external write")
            _pin(r.evidence)


def rehearse(plan, trace):
    """Check one complete paused forward or forward-and-inverse trace.

    Missing readbacks are holds. A lost response may only be resolved by
    observing the same operation entry. There is no retry or resume event.
    """
    _plan(plan)
    _require(type(trace) is tuple and len(trace) in (4, 6)
             and all(type(s) is Step for s in trace)
             and tuple(s.phase for s in trace) == PHASES[:len(trace)], "incomplete or replayed sequence")
    active = plan.predecessor
    identities, epochs = _cohort(active), {active.epoch}
    observations = set()
    inventory_pin = sha256(inventory_bytes(plan.inventory)).hexdigest()
    for index, step in enumerate(trace):
        _require(step.plan == plan and step.exclusive is True and step.continuous is True
                 and step.paused == LANES and step.admission_closed is True, "exclusion or scope changed")
        _zero(step.workers, "workers active or unknown")
        validate_inventory(step.inventory)
        _require(step.inventory == plan.inventory, "custody changed")
        _pin(step.entry)
        context = Context(plan, step.phase, step.entry, step.active)
        if index % 2 == 0:
            _require(step.entry not in observations and step.readback is None
                     and step.start is None and step.active == active, "action entry drift")
            observations.add(step.entry)
        else:
            receipt = step.readback
            _require(type(receipt) is Readback and receipt.context == context
                     and receipt.outcome == "verified", "missing same-original readback")
            _pin(receipt.evidence)
            _require(step.entry == trace[index - 1].entry and receipt.evidence not in observations,
                     "wrong original or repeated receipt")
            observations.add(receipt.evidence)
        if index == 0:
            _require(step.old_processes is None and step.drains == (), "pre-stop gap concealed")
            continue
        _zero(step.old_processes, "partial isolation")
        _drained(plan.barriers, step.drains, context, observations)
        if index == 1:
            _require(step.active is None and step.start is None, "predecessor still selected for execution")
            active = None
        elif index in (3, 5):
            start = step.start
            _require(type(start) is Start and step.active == start.cohort, "missing start readback")
            active = start.cohort
            peers = _cohort(active)
            _require(active.selection == (plan.forward.selection if index == 3 else plan.inverse.selection)
                     and peers.isdisjoint(identities) and active.epoch not in epochs,
                     "stale or unpaired epoch")
            for role, frame in (("native", start.native), ("probe", start.probe)):
                _require(type(frame) is Frame and frame.context == context and frame.subject == role
                         and frame.invocation == getattr(active, role) and frame.epoch == active.epoch
                         and frame.inventory_sha256 == inventory_pin, "wrong startup frame")
                _pin(frame.evidence)
                _require(frame.evidence not in observations, "reused startup evidence")
                observations.add(frame.evidence)
            identities.update(peers)
            epochs.add(active.epoch)
            for count in (start.lost, start.pending, start.model_calls, start.writes):
                _zero(count, "startup activity or coverage loss")
            validate_inventory(start.restored)
            _require(start.restored == plan.inventory, "restored custody differs")
