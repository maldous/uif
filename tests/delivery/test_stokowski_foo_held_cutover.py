from dataclasses import asdict, replace
from unittest import TestCase

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_held_cutover import (
    HeldCutoverIntent, HeldReadback, HeldReservation, bind_foo_held_cutover,
    bind_foo_held_state_readback, custody_sha256,
)


class HeldCutoverTests(TestCase):
    def setUp(self):
        self.projects = ('ANQR', 'CIX', 'Cloud', 'OffMenu', 'UIF', 'cq')
        self.reservation = HeldReservation('1'*64, '2'*64, '3'*64, '4'*64)
        self.previous = HeldReadback('5'*64, '6'*64, 'prior', 1000, self.projects, 0, 0,
                                     (self.reservation,), 'a'*64, 'b'*64, 0, 0)
        self.next = replace(self.previous, release_sha256='7'*64, invocation='successor')
        self.restored = replace(self.previous, invocation='restored')
        self.intent = HeldCutoverIntent(self.previous.installation_sha256, self.previous.release_sha256,
            self.next.release_sha256, self.previous.invocation, '8'*64, custody_sha256(self.previous))
        self.current, self.excluded, self.now = self.previous, True, 1000
        self.receipts = {}
        self.before, self.after, self.before_undo, self.after_undo = bind_foo_held_cutover(
            expected_projects=self.projects, read_enrolled_state=lambda: self.current,
            observe_installer_original=lambda operation, task: self.receipts.get((operation, task)),
            verify_installer_exclusion=lambda: self.excluded, clock=lambda: self.now)

    def test_custody_without_measured_coverage_is_not_inactivity(self):
        self.current = replace(self.previous, accounting_epoch=None, accounting_baseline=None,
                               epoch_model_calls=None, epoch_live_effects=None)
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_custody'):
            self.before(self.intent)

    def retain(self, phase, invocation, **change):
        self.receipts[(self.intent.operation_sha256, phase)] = dict(
            operation_sha256=self.intent.operation_sha256, phase=phase, invocation=invocation,
            intent_sha256=digest(asdict(self.intent))) | change

    def test_join_requires_all_authority_holds_and_stable_independent_readbacks(self):
        activity = replace(self.previous, reservations=())
        r = self.reservation
        claims = ((r.fence_sha256, r.claim_sha256),)
        journals = ((r.fence_sha256, r.journals_sha256, r.replay_fence_sha256),)
        def join(samples, claim_reads, journal_reads):
            a, c, j = iter(samples), iter(claim_reads), iter(journal_reads)
            return bind_foo_held_state_readback(read_activity=lambda: next(a),
                read_authority=lambda: next(c), read_journal_inventory=lambda: next(j),
                verify_installer_exclusion=lambda: True)()
        self.assertEqual(join([activity, activity], [claims, claims], [journals, journals]), self.previous)
        with self.assertRaisesRegex(Hold, 'inventory_join'):
            join([activity], [claims], [()])
        with self.assertRaisesRegex(Hold, 'inventory_changed'):
            join([activity], [claims, ()], [journals])
        with self.assertRaisesRegex(Hold, 'activity_changed'):
            join([activity, replace(activity, active_writes=1)], [claims, claims], [journals, journals])
        # A later authenticated observation with the same projection is stable;
        # elapsed time alone is not a state transition.
        self.assertEqual(join([activity, replace(activity, observed_at=1006)], [claims, claims], [journals, journals]),
                         self.previous)

    def test_read_bound_state_allows_a_45_second_consistent_observation(self):
        samples = iter((self.previous,))
        ticks = iter((1000.1, 1045.9))
        before, *_ = bind_foo_held_cutover(
            expected_projects=self.projects, read_enrolled_state=lambda: next(samples),
            observe_installer_original=lambda *_: None,
            verify_installer_exclusion=lambda: True, clock=lambda: next(ticks))
        self.assertIs(before(self.intent), self.previous)

    def test_read_bound_state_refuses_replay_or_future_evidence(self):
        repeated = iter((replace(self.previous, observed_at=999),))
        ticks = iter((1000, 1000))
        before, *_ = bind_foo_held_cutover(
            expected_projects=self.projects, read_enrolled_state=lambda: next(repeated),
            observe_installer_original=lambda *_: None,
            verify_installer_exclusion=lambda: True, clock=lambda: next(ticks))
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_stale'):
            before(self.intent)
        future = iter((replace(self.previous, observed_at=1001),))
        ticks = iter((1000, 1000))
        before, *_ = bind_foo_held_cutover(
            expected_projects=self.projects, read_enrolled_state=lambda: next(future),
            observe_installer_original=lambda *_: None,
            verify_installer_exclusion=lambda: True, clock=lambda: next(ticks))
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_stale'):
            before(self.intent)

    def test_exact_claim_journals_and_fence_survive_both_directions(self):
        self.assertIs(self.before(self.intent), self.previous)
        self.retain('successor-started', 'successor')
        self.current = self.next
        self.assertIs(self.after(self.intent), self.next)
        self.assertIs(self.before_undo(self.intent), self.next)
        self.retain('rollback-started', 'restored')
        self.current = self.restored
        self.assertIs(self.after_undo(self.intent), self.restored)

    def test_pauses_workers_and_writes_required_at_each_boundary(self):
        self.retain('successor-started', 'successor')
        self.retain('rollback-started', 'restored')
        for read, state in ((self.before, self.previous), (self.after, self.next),
                            (self.before_undo, self.next), (self.after_undo, self.restored)):
            for change in (dict(paused_projects=()), dict(active_workers=1), dict(active_writes=1)):
                with self.subTest(boundary=read.__name__, change=change):
                    self.current = replace(state, **change)
                    with self.assertRaisesRegex(Hold, 'foo_held_cutover_custody'):
                        read(self.intent)

    def test_missing_or_changed_custody_is_not_accepted_as_idle(self):
        self.retain('successor-started', 'successor')
        self.retain('rollback-started', 'restored')
        changes = ((), *( (replace(self.reservation, **{field: '9'*64}),)
                          for field in asdict(self.reservation)))
        for read, state in ((self.before, self.previous), (self.after, self.next), (self.after_undo, self.restored)):
            for reservations in changes:
                self.current = replace(state, reservations=reservations)
                with self.assertRaisesRegex(Hold, 'foo_held_cutover_custody'):
                    read(self.intent)

    def test_bad_restart_receipt_and_wrong_release_refused(self):
        self.current = self.next
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_original'):
            self.after(self.intent)
        self.retain('successor-started', 'successor', intent_sha256='9'*64)
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_original'):
            self.after(self.intent)
        self.retain('successor-started', 'prior')
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_invocation'):
            self.after(self.intent)
        self.retain('successor-started', 'successor')
        self.current = replace(self.next, release_sha256=self.previous.release_sha256)
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_custody'):
            self.after(self.intent)
        self.retain('rollback-started', 'successor')
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_invocation'):
            self.after_undo(self.intent)

    def test_lost_lock_and_boolean_effect_counter_refused(self):
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_readback'):
            replace(self.current, active_writes=False)
        self.excluded = False
        with self.assertRaisesRegex(Hold, 'foo_held_cutover_exclusion'):
            self.before(self.intent)
