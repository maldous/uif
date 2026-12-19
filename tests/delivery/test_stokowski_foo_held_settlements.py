import unittest

from uif.handoff_store import Hold
from uif.stokowski_foo_held_cutover import HeldReservation
from uif.stokowski_foo_held_settlements import verify_settlements


class HeldSettlementsTests(unittest.TestCase):
    def setUp(self):
        self.pins = {key: value * 64 for key, value in zip(
            ('fence_sha256', 'claim_sha256', 'journals_sha256', 'replay_fence_sha256'),
            '1234')}
        self.rows = [dict(project='UIF', issue_id='00000000-0000-4000-8000-000000000001',
            issue_identifier='UIF-1', state_name='publish', attempt=1,
            session_id='attempt-1', status='settling', settlement_sha256='5'*64, workspace_sha256='6'*64)]
        self.originals = [dict(issue_id=self.rows[0]['issue_id'], attempt_id='attempt-1', **self.pins)]
        self.reservations = [HeldReservation(**self.pins)]

    def test_exact_core_original_and_reservation_join_passes(self):
        self.assertIsNone(verify_settlements(self.rows, self.originals, self.reservations))
        self.assertIsNone(verify_settlements(tuple(self.rows), self.originals, self.reservations))

    def test_missing_or_drifted_durable_link_refuses(self):
        missing = dict(self.originals[0]); missing['attempt_id'] = 'other-attempt'
        with self.assertRaisesRegex(Hold, 'settlements_originals'):
            verify_settlements(self.rows, [missing], self.reservations)
        altered = dict(self.originals[0]); altered['journals_sha256'] = 'f' * 64
        with self.assertRaisesRegex(Hold, 'settlements_reservation'):
            verify_settlements(self.rows, [altered], self.reservations)

    def test_unordered_or_duplicate_core_identity_refuses(self):
        duplicate = dict(self.rows[0], issue_id='00000000-0000-4000-8000-000000000002')
        with self.assertRaisesRegex(Hold, 'settlements_rows'):
            verify_settlements([duplicate, self.rows[0]], self.originals, self.reservations)
        duplicate = dict(self.rows[0], issue_identifier='UIF-2')
        with self.assertRaisesRegex(Hold, 'settlements_rows'):
            verify_settlements([self.rows[0], duplicate], self.originals * 2, self.reservations)
