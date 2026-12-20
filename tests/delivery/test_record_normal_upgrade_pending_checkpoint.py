import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[2] / 'tools/delivery'))
import guarded_service_upgrade as guard
import record_normal_upgrade_pending_checkpoint as checkpoint


def pin(number):
    return f'{number:064x}'


class PendingCheckpointTest(unittest.TestCase):
    def build(self, **changes):
        settlements = tuple(checkpoint.RetainedSettlement(original, pin(number + 10),
            pin(number + 20), 'HistoricalClaimRequired')
            for number, original in enumerate(sorted(checkpoint._SETTLEMENT_ORIGINALS), start=1))
        admissions = tuple(checkpoint.AdmissionOnlyOriginal(original,
            checkpoint._ADMISSION_START_MARKERS[original], pin(number + 20),
            'historical-admission-only-no-provider-send', 0, None, 0, False)
            for number, original in enumerate(sorted(checkpoint._ADMISSION_ONLY_ORIGINALS), start=4))
        manager = checkpoint.ManagerInvocationObservation(
            'stokowski-foo.service', '1' * 32, pin(30), pin(52), pin(32), pin(32), 'active', 'running')
        pool = checkpoint.PoolObservation(pin(40), 0, 0)
        values = dict(upgrade_original_sha256=pin(50), staged_pair_sha256=pin(51),
                      predecessor_selector_sha256=pin(52), manager=manager, pool=pool,
                      settlements=settlements, admissions=admissions,
                      control_historical_readback_id='01a2347c-5b0f-a6cb-8ff4-d4eb3d81d604',
                      control_historical_readback_sha256=pin(54),
                      work_inventory_sha256=pin(53), active_or_unknown_originals=())
        return checkpoint.PendingCheckpointInput(**{**values, **changes})

    def test_canonical_checkpoint_records_exact_three_and_four_without_installing(self):
        value = self.build()
        raw = checkpoint.render_pending_checkpoint(value)
        body = json.loads(raw)
        self.assertEqual(body['schema'], 'uif.foo-normal-upgrade-pending-checkpoint/1')
        self.assertEqual(len(body['retained_settlements']), 3)
        self.assertEqual(len(body['historical_admission_only']), 4)
        self.assertEqual(body['control_historical_readback']['receipt_id'],
                         '01a2347c-5b0f-a6cb-8ff4-d4eb3d81d604')
        self.assertEqual(body['active_or_unknown_originals'], [])
        self.assertTrue(body['planned_stop_condition']['safe_to_plan_stop'])
        self.assertFalse(body['planned_stop_condition']['safe_to_install'])
        self.assertIn('effective_normal_stopped_same_original_observation',
                      body['not_independently_proven'])
        self.assertEqual(raw, checkpoint.render_pending_checkpoint(self.build(
            settlements=value.settlements[::-1], admissions=value.admissions[::-1])))
        self.assertEqual(checkpoint.verify_pending_checkpoint(raw, guard.digest(raw)), value)

    def test_readback_requires_exact_pin_and_canonical_facts(self):
        raw = checkpoint.render_pending_checkpoint(self.build())
        with self.assertRaisesRegex(guard.Held, 'checkpoint_pin'):
            checkpoint.verify_pending_checkpoint(raw, pin(99))
        body = json.loads(raw)
        body['planned_stop_condition']['safe_to_install'] = True
        altered = guard.encode(body)
        with self.assertRaisesRegex(guard.Held, 'not_canonical'):
            checkpoint.verify_pending_checkpoint(altered, guard.digest(altered))

    def test_rejects_any_extra_unknown_or_active_work_and_nonzero_pool(self):
        value = self.build()
        with self.assertRaisesRegex(guard.Held, 'input_shape'):
            self.build(active_or_unknown_originals=(pin(60),))
        with self.assertRaisesRegex(guard.Held, 'pool_not_empty'):
            self.build(pool=checkpoint.PoolObservation(pin(40), 1, 0))
        with self.assertRaisesRegex(guard.Held, 'input_shape'):
            self.build(predecessor_selector_sha256=pin(59))
        with self.assertRaisesRegex(guard.Held, 'original_overlap'):
            self.build(admissions=(value.admissions[0], value.admissions[1], value.admissions[2],
                                   value.admissions[0]))

    def test_rejects_provider_send_claim_and_changed_manager_sample(self):
        value = self.build()
        with self.assertRaisesRegex(guard.Held, 'admission_provider_send'):
            checkpoint.AdmissionOnlyOriginal(next(iter(checkpoint._ADMISSION_ONLY_ORIGINALS)), pin(5), pin(6),
                'historical-admission-only-no-provider-send', 1, None, 0, False)
        with self.assertRaisesRegex(guard.Held, 'manager_changed'):
            checkpoint.ManagerInvocationObservation('stokowski-foo.service', '1' * 32,
                pin(30), pin(52), pin(32), pin(33), 'active', 'running')
        self.assertEqual(value.manager.unit, 'stokowski-foo.service')


if __name__ == '__main__':
    unittest.main()
