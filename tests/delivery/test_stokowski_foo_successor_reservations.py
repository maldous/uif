from unittest import TestCase

from uif.handoff_store import Hold
from uif.stokowski_foo_successor_reservations import (
    SuccessorReservation, bind_foo_successor_reservation_reader,
)


def pin(number):
    return f'{number:064x}'


class SuccessorReservationReaderTests(TestCase):
    def setUp(self):
        self.locked = True
        self.authority = ((pin(1), pin(11)), (pin(2), pin(12)))
        self.journals = ((pin(1), pin(21), pin(31)),
                         (pin(2), pin(22), pin(32)))
        self.successors = ()

    def bind(self):
        return bind_foo_successor_reservation_reader(
            project='UIF', read_authority=lambda: self.authority,
            read_journal_inventory=lambda: self.journals,
            read_authenticated_successors=lambda: self.successors,
            verify_installer_exclusion=lambda: self.locked)

    def successor(self):
        return SuccessorReservation('UIF', 'issue-1', 'normal-1',
                                    pin(3), pin(13), pin(23), pin(33))

    def test_retains_exact_predecessors_and_reads_authenticated_successor(self):
        read = self.bind()
        self.authority += ((pin(3), pin(13)),)
        self.journals += ((pin(3), pin(23), pin(33)),)
        self.successors = (self.successor(),)
        original, successors = read()
        self.assertEqual(tuple(row.fence_sha256 for row in original), (pin(1), pin(2)))
        self.assertEqual(successors, (self.successor(),))

    def test_changed_predecessor_or_extra_unattested_claim_refuses(self):
        read = self.bind()
        self.authority = ((pin(1), pin(99)), (pin(2), pin(12)))
        with self.assertRaisesRegex(Hold, 'predecessor_changed'):
            read()

        self.authority = ((pin(1), pin(11)), (pin(2), pin(12)), (pin(3), pin(13)))
        self.journals += ((pin(3), pin(23), pin(33)),)
        with self.assertRaisesRegex(Hold, 'successor_mismatch'):
            read()

        self.authority = ((pin(1), pin(11)), (pin(2), pin(12)))
        self.journals = ((pin(1), pin(21), pin(31)), (pin(2), pin(22), pin(99)))
        with self.assertRaisesRegex(Hold, 'predecessor_changed'):
            read()

    def test_wrong_project_duplicate_identity_and_journal_drift_refuse(self):
        read = self.bind()
        self.authority += ((pin(3), pin(13)),)
        self.journals += ((pin(3), pin(23), pin(33)),)
        wrong = self.successor()
        self.successors = (SuccessorReservation('OTHER', wrong.issue_id, wrong.operation_id,
                                                wrong.fence_sha256, wrong.claim_sha256,
                                                wrong.journals_sha256, wrong.replay_fence_sha256),)
        with self.assertRaisesRegex(Hold, 'authenticated'):
            read()
        self.successors = (self.successor(), self.successor())
        with self.assertRaisesRegex(Hold, 'authenticated'):
            read()
        self.successors = (self.successor(),)
        self.journals = self.journals[:-1] + ((pin(3), pin(24), pin(33)),)
        with self.assertRaisesRegex(Hold, 'successor_mismatch'):
            read()

    def test_later_reads_do_not_rebaseline_predecessors(self):
        read = self.bind()
        self.authority += ((pin(3), pin(13)),)
        self.journals += ((pin(3), pin(23), pin(33)),)
        self.successors = (self.successor(),)
        read()
        self.authority = ((pin(1), pin(99)),) + self.authority[1:]
        with self.assertRaisesRegex(Hold, 'predecessor_changed'):
            read()

    def test_binding_and_mid_read_changes_refuse(self):
        self.locked = False
        with self.assertRaisesRegex(Hold, 'exclusion'):
            self.bind()
        self.locked = True
        calls = 0
        def authority():
            nonlocal calls
            calls += 1
            return self.authority if calls == 1 else self.authority[:-1]
        with self.assertRaisesRegex(Hold, 'changed'):
            bind_foo_successor_reservation_reader(
                project='UIF', read_authority=authority,
                read_journal_inventory=lambda: self.journals,
                read_authenticated_successors=lambda: (),
                verify_installer_exclusion=lambda: True)
