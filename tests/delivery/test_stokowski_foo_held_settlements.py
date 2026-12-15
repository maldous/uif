import unittest

from uif.handoff_store import Hold
from uif.stokowski_foo_held_cutover import HeldReservation
from uif.stokowski_foo_held_settlements import scoped_settlement_original, verify_settlements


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

    def test_scoped_pre_session_author_row_joins_its_authority_attempt(self):
        marker = dict(attempt_id='a' * 64, scope_sha256='b' * 64, workspace_sha256='c' * 64)
        row = dict(self.rows[0], state_name='investigate', session_id=None,
                   scoped_author_original=marker, slot_held=True)
        original = dict(self.originals[0], attempt_id=marker['attempt_id'])
        self.assertIsNone(verify_settlements([row], [original], self.reservations))
        for bad in (False, None, 1):
            with self.assertRaises(Hold):
                verify_settlements([dict(row, slot_held=bad)], [original], self.reservations)
        del row['slot_held']
        with self.assertRaises(Hold):
            verify_settlements([row], [original], self.reservations)

    def test_scoped_pre_session_author_row_rejects_marker_or_original_drift(self):
        marker = dict(attempt_id='a' * 64, scope_sha256='b' * 64, workspace_sha256='c' * 64)
        row = dict(self.rows[0], state_name='investigate', session_id=None,
                   scoped_author_original=marker, slot_held=True)
        with self.assertRaisesRegex(Hold, 'foo_held_settlements_scoped_original'):
            verify_settlements([dict(row, scoped_author_original={**marker, 'extra': 'd' * 64})],
                               [dict(self.originals[0], attempt_id=marker['attempt_id'])], self.reservations)
        with self.assertRaisesRegex(Hold, 'settlements_originals'):
            verify_settlements([row], self.originals, self.reservations)

    def test_scoped_settlement_original_requires_exact_opaque_failed_record(self):
        marker = dict(attempt_id='a' * 64, scope_sha256='b' * 64, workspace_sha256='c' * 64)
        record = dict(issue_id=self.rows[0]['issue_id'], identifier='UIF-1', state='investigate',
                      kind='worker', phase='report-unknown', original_status='failed', session_id=None,
                      scoped_author_delivery=True, scoped_author_original=marker,
                      scope_sha256=marker['scope_sha256'], report_posted=False, report=None,
                      result_text='', publication_event=None, event=None, target=None)
        self.assertEqual(scoped_settlement_original(record), marker)
        with self.assertRaises(Hold):
            scoped_settlement_original({k: v for k, v in record.items() if k != 'session_id'})
        with self.assertRaises(Hold):
            scoped_settlement_original(dict(record, scoped_author_no_start=True))
        for name, value in (
            ('session_id', 'invented-session'),
            ('provider_receipt', {}),
            ('publication_event', 'complete'),
            ('scope_sha256', 'd' * 64),
        ):
            with self.subTest(name=name), self.assertRaises(Hold):
                scoped_settlement_original({**record, name: value})
