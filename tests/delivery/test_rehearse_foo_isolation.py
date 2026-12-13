"""Counterexamples use invented inputs only. There is no runtime transport."""
from dataclasses import replace
from hashlib import sha256
from unittest import TestCase

from test_foo_isolation_inventory import make_inventory
from tools.delivery.foo_isolation_inventory import inventory_bytes
from tools.delivery.rehearse_foo_isolation import (
    BOUNDARIES, LANES, PHASES, Artifact, Boundary, Cohort, Context, Drain, Plan, Readback, Resolution,
    Frame, HypotheticalGrant, Start, Step, rehearse,
)


def pin(name):
    return sha256(name.encode()).hexdigest()


def cohort(name):
    return Cohort(pin(name), *(pin(name + role)[:32] for role in ("native", "probe", "feed", "accounting")),
                  pin(name + "epoch"))


def fixture():
    inventory = make_inventory()
    before, after, inverse = tuple(map(cohort, ("old", "new", "inverse")))
    other = tuple((role, pin(role + "-last-request")) for role in BOUNDARIES)
    pending = {role: [original] for role, original in other}
    for claim in inventory.reservations:
        for role in claim.boundaries:
            pending[role].append(claim.unknown_outcome_hold_sha256)
    barriers = tuple(Boundary(role, pin(role), pin(role + "-seal"), pin(role + "-reader"),
                              pin(role + "-history"), tuple(sorted(pending[role])))
                     for role in BOUNDARIES)
    forward = Artifact("forward", after.selection, before.selection, pin("source-a"), pin("release-a"),
                       pin("manifest-a"), pin("closure-a"), pin("test-a"), True)
    rollback = Artifact("inverse", inverse.selection, before.selection, pin("source-b"), pin("release-b"),
                        pin("manifest-b"), pin("closure-b"), pin("test-b"), True)
    grant = HypotheticalGrant(pin("scope"), pin("operation"), pin("writer"), pin("review"),
                              forward, rollback, True, pin("fixture-only"))
    plan = Plan(pin("scope"), pin("operation"), pin("writer"), pin("review"), grant,
                before, forward, rollback, pin("offline-both-ways"), inventory, barriers, other)
    return plan, trace_for(plan, after, inverse)


def trace_for(plan, after, inverse):
    inventory = plan.inventory
    steps = []
    for i, active in enumerate((plan.predecessor, None, None, after, after, inverse)):
        ctx = Context(plan, PHASES[i], pin(PHASES[i - i % 2]), active)
        drains = tuple(Drain(ctx, b.role, b.owner, b.seal, b.surviving_reader, b.history,
                             pin(b.role + ctx.phase), 0, 0,
                             tuple(Resolution(o, "unknown-inactive", False, False, pin(o + "-fenced"))
                                   for o in b.pending)) for b in plan.barriers)
        readback = Readback(ctx, "verified", pin(ctx.phase)) if i % 2 else None
        start = None
        if i in (3, 5):
            snapshot = sha256(inventory_bytes(inventory)).hexdigest()
            native = Frame(ctx, "native", active.native, active.epoch, snapshot, pin(ctx.phase + "-native"))
            probe = Frame(ctx, "probe", active.probe, active.epoch, snapshot, pin(ctx.phase + "-probe"))
            start = Start(active, native, probe, 0, 0, 0, 0, inventory)
        steps.append(Step(PHASES[i], plan, ctx.entry, readback,
                          active, inventory, LANES, 0, True, True, True, 0 if i else None,
                          drains if i else (), start))
    return tuple(steps)


class IsolationRehearsalTests(TestCase):
    def setUp(self):
        self.plan, self.trace = fixture()

    def refuse(self, i, **changes):
        steps = list(self.trace)
        steps[i] = replace(steps[i], **changes)
        with self.assertRaises(ValueError):
            rehearse(self.plan, tuple(steps))

    def test_only_complete_paused_paths(self):
        for end in (4, 6):
            self.assertIsNone(rehearse(self.plan, self.trace[:end]))
        for end in (0, 1, 2, 3, 5):
            with self.subTest(end=end), self.assertRaises(ValueError):
                rehearse(self.plan, self.trace[:end])

    def test_preparation_has_no_execution_authority(self):
        for key in ("scope", "independent_review", "execution_authority", "rehearsal"):
            plan = replace(self.plan, **{key: None})
            with self.subTest(key=key), self.assertRaises(ValueError):
                rehearse(plan, trace_for(plan, self.trace[3].active, self.trace[5].active))

    def test_no_unscoped_or_reusable_grant(self):
        for change in (dict(one_use=False), dict(scope=pin("other scope")),
                       dict(writer=pin("another writer")), dict(operation=pin("another operation")),
                       dict(inverse=self.plan.forward), dict(review=pin("another review"))):
            grant = replace(self.plan.execution_authority, **change)
            plan = replace(self.plan, execution_authority=grant)
            with self.subTest(change=change), self.assertRaises(ValueError):
                rehearse(plan, trace_for(plan, self.trace[3].active, self.trace[5].active))

    def test_loss_or_partial_effect_never_permits_resubmission(self):
        for i in (0, 2, 4):
            sequence = self.trace[:i + 1]
            with self.subTest(phase=i):
                for partial in (sequence, sequence + self.trace[i:]):
                    with self.assertRaises(ValueError):
                        rehearse(self.plan, partial)
                self.refuse(i + 1, readback=None)
                self.refuse(i + 1, entry=pin("replacement"))
                self.refuse(i + 1, old_processes=1)
                # Readback of the original can resolve a lost response.
                self.assertIsNone(rehearse(self.plan, sequence + self.trace[i + 1:]))
        self.refuse(2, entry=self.trace[0].entry)
        self.refuse(5, readback=self.trace[3].readback)

    def test_all_boundaries_are_required_before_stop(self):
        for i, b in enumerate(self.plan.barriers):
            with self.subTest(role=b.role):
                short = self.plan.barriers[:i] + self.plan.barriers[i + 1:]
                changed = short[:i] + (replace(b, surviving_reader=None),) + short[i:]
                for barriers in (short, changed):
                    plan = replace(self.plan, barriers=barriers)
                    with self.assertRaises(ValueError):
                        rehearse(plan, trace_for(plan, self.trace[3].active, self.trace[5].active))

    def test_unknown_is_safe_only_if_fenced_and_inactive(self):
        for i, d in enumerate(self.trace[1].drains):
            with self.subTest(role=d.role):
                for change in (dict(in_flight=1), dict(unaccounted=1), dict(owner=pin("other")),
                               dict(results=()), dict(history=pin("newer")), dict(observation=None),
                               dict(results=(replace(d.results[0], can_progress=True),)),
                               dict(results=(replace(d.results[0], replayable=True),)),
                               dict(results=(replace(d.results[0], disposition="timed-out"),))):
                    drains = list(self.trace[1].drains)
                    drains[i] = replace(d, **change)
                    self.refuse(1, drains=tuple(drains))

    def test_relabelled_or_unrelated_pending_originals_are_rejected(self):
        barriers = self.plan.barriers
        for bad in (tuple(replace(b, pending=(pin(b.role + "unrelated"),)) for b in barriers),
                    tuple(replace(b, surviving_reader=pin("common")) for b in barriers),
                    tuple(replace(b, owner=pin("one owner")) for b in barriers)):
            plan = replace(self.plan, barriers=bad)
            with self.assertRaises(ValueError):
                rehearse(plan, trace_for(plan, self.trace[3].active, self.trace[5].active))

    def test_disallow_reused_drain_and_unrelated_readbacks(self):
        older = self.trace[1].drains
        current = self.trace[2].drains
        self.refuse(2, drains=older)
        self.refuse(2, drains=(replace(current[0], observation=older[0].observation), *current[1:]))
        receipt = self.trace[3].readback
        self.refuse(3, readback=pin("unbound"))
        self.refuse(3, readback=replace(receipt, outcome="uncertain"))
        self.refuse(3, readback=replace(receipt, context=replace(receipt.context, entry=pin("unrelated"))))

    def test_distinct_inverse_bytes_alone_are_insufficient(self):
        for change in (dict(preserves_held_slot=False), dict(qualification=None),
                       dict(selection=self.plan.predecessor.selection),
                       dict(qualification=self.plan.forward.qualification)):
            inverse = replace(self.plan.inverse, **change)
            grant = replace(self.plan.execution_authority, inverse=inverse)
            plan = replace(self.plan, inverse=inverse, execution_authority=grant)
            with self.assertRaises(ValueError):
                rehearse(plan, trace_for(plan, self.trace[3].active, self.trace[5].active))

    def test_continuous_exclusion_and_custody(self):
        inventory = self.plan.inventory
        changed = replace(inventory, historical_evidence=replace(
            inventory.historical_evidence, sha256=pin("other history")))
        for i in range(len(self.trace)):
            with self.subTest(phase=i):
                for change in (dict(paused=LANES[:-1]), dict(paused=LANES[1:]),
                               dict(workers=1), dict(workers=False), dict(workers=None),
                               dict(exclusive=False), dict(continuous=False),
                               dict(admission_closed=False), dict(inventory=changed),
                               dict(plan=replace(self.plan, writer=pin("second writer")))):
                    self.refuse(i, **change)

    def test_frames_must_be_distinct_fresh_and_tied_to_the_inventory(self):
        for i in (3, 5):
            s = self.trace[i].start
            for change in (dict(inventory_sha256=pin("another inventory")), dict(subject="native"),
                           dict(invocation=s.cohort.native), dict(epoch=pin("old epoch")),
                           dict(evidence=s.native.evidence), dict(evidence=self.trace[i].readback.evidence),
                           dict(context=replace(s.probe.context, entry=pin("other entry")))):
                self.refuse(i, start=replace(s, probe=replace(s.probe, **change)))

    def test_no_bare_rollback_or_unpaired_replacement(self):
        for i in (3, 5):
            s = self.trace[i].start
            previous = self.trace[0 if i == 3 else 3].active
            for key in ("lost", "pending", "model_calls", "writes"):
                self.refuse(i, start=replace(s, **{key: 1}))
            for key in ("native", "probe"):
                self.refuse(i, start=replace(s, **{key: None}))
            for key in ("native", "probe", "feed", "accounting", "epoch", "selection"):
                stale = replace(s.cohort, **{key: getattr(previous, key)})
                after = stale if i == 3 else self.trace[3].active
                inverse = stale if i == 5 else self.trace[5].active
                with self.subTest(i=i, key=key), self.assertRaises(ValueError):
                    rehearse(self.plan, trace_for(self.plan, after, inverse))
        self.refuse(5, active=self.plan.predecessor, start=replace(self.trace[5].start,
                                                                 cohort=self.plan.predecessor))
