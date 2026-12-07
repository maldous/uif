from contextlib import contextmanager
from hashlib import sha256
import json
import unittest
from unittest.mock import Mock

from test_verify_retained_cutover_checkpoint import RetainedCheckpointTest as CheckpointFixture
from tools.delivery.commit_retained_cutover import UNIT, commit_retained_cutover
from tools.delivery.verify_retained_cutover_checkpoint import CheckpointMismatch


@contextmanager
def owned_lock(unit):
    assert unit == UNIT
    yield


class RetainedCutoverTest(unittest.TestCase):
    def setUp(self, fixture_type=CheckpointFixture):
        fixture = fixture_type()
        fixture.setUp()
        archive = fixture.archive()
        checkpoint = sha256(archive).hexdigest()
        self.before = fixture.manager["InvocationID"]
        self.selection = json.dumps(dict(schema="uif.retained-cutover-selection/4", unit=UNIT,
                                   checkpoint_sha256=checkpoint, launcher_sha256="1" * 64,
                                   runtime_sha256="2" * 64, rollback_sha256="3" * 64,
                                   startup_sha256="4" * 64, prior_invocation=self.before,
                                   intake_after_start="paused",
                                   prior_configuration_sha256="5" * 64,
                                   target_configuration_sha256="6" * 64,
                                   rollback_configuration_sha256="8" * 64,
                                   prior_selector_sha256="9" * 64,
                                   target_selector_sha256="a" * 64,
                                   rollback_launcher_sha256="b" * 64,
                                   native_read_request_sha256="c" * 64)).encode()
        self.pin = sha256(self.selection).hexdigest()
        self.files = fixture.files
        self.owner = Mock()
        self.owner.selector_lock.side_effect = owned_lock
        self.owner.verify_selection.return_value = True
        self.owner.read_intent.return_value = None
        self.owner.running_predecessor.return_value = fixture.manager
        self.owner.read_checkpoint.return_value = archive
        self.owner.scheduler_snapshot.return_value = fixture.state
        self.owner.read_original.side_effect = self.files.__getitem__
        self.owner.guard_pool.return_value = {"occupied": 0, "queued": 0}
        self.owner.verify_plan.return_value = ("5" * 64, "6" * 64, "8" * 64)
        self.owner.effective_configuration.side_effect = ["5" * 64, "6" * 64, "6" * 64]
        self.owner.stopped_predecessor.return_value = True
        self.owner.verify_paused_candidate.return_value = "fresh"
        self.owner.reconcile_for_rollback.return_value = True
        self.owner.verify_paused_rollback.return_value = True
        self.owner.rollback_disposition.return_value = "rolled_back"

    def commit(self):
        return commit_retained_cutover(self.owner, selection=self.selection,
                                       protected_selection_pin=self.pin)

    def test_held_rows_not_counted_as_live_dispatch(self):
        result = self.commit()
        self.assertEqual((result["disposition"], result["settling"], result["held_retries"]),
                         ("installed_paused", 1, 1))
        methods = [call[0] for call in self.owner.mock_calls]
        for before, after in zip(("create_intent", "stop_predecessor", "stopped_predecessor",
                                  "select_configuration", "start_candidate"),
                                 ("stop_predecessor", "stopped_predecessor", "select_configuration",
                                  "start_candidate", "verify_paused_candidate")):
            self.assertLess(methods.index(before), methods.index(after))
        self.owner.record_terminal.assert_called_once_with(self.pin, "installed_paused")

    def test_shadowed_launcher_rolls_back_without_starting_candidate(self):
        self.owner.effective_configuration.side_effect = ["5" * 64, "5" * 64, "8" * 64]
        with self.assertRaisesRegex(CheckpointMismatch, "exact paused rollback verified"):
            self.commit()
        self.owner.start_candidate.assert_not_called()
        self.owner.rollback_configuration.assert_called_once_with(self.pin, "6" * 64, "5" * 64, "8" * 64)
        self.owner.record_terminal.assert_called_once_with(self.pin, "rolled_back")

    def test_lost_start_ack_does_not_replay_uncertain_effects(self):
        self.owner.start_candidate.side_effect = TimeoutError
        self.owner.reconcile_for_rollback.return_value = False
        with self.assertRaisesRegex(CheckpointMismatch, "effects uncertain"):
            self.commit()
        self.owner.start_candidate.assert_called_once()
        self.owner.rollback_configuration.assert_not_called()
        self.owner.record_terminal.assert_not_called()

    def test_poststop_evidence_drift_does_not_select(self):
        old = self.files.copy()
        leaf = next(iter(self.files))
        self.owner.stop_predecessor.side_effect = lambda _: self.files.update({leaf: b"changed"})
        self.owner.reconcile_for_rollback.return_value = False
        with self.assertRaisesRegex(CheckpointMismatch, "effects uncertain"):
            self.commit()
        self.owner.select_configuration.assert_not_called()
        self.owner.start_candidate.assert_not_called()
        self.assertNotEqual(self.files, old)

    def test_durable_intent_is_not_an_instruction_to_replay(self):
        self.owner.read_intent.return_value = {"state": "uncertain"}
        with self.assertRaisesRegex(CheckpointMismatch, "instead of replay"):
            self.commit()
        self.owner.stop_predecessor.assert_not_called()

    def test_missing_enrolled_selection_refuses_before_effect(self):
        self.owner.verify_selection.return_value = False
        with self.assertRaisesRegex(CheckpointMismatch, "selection unavailable"):
            self.commit()
        self.owner.create_intent.assert_not_called()

    def test_different_effective_target_is_not_selected(self):
        self.owner.verify_plan.return_value = ("5" * 64, "7" * 64, "8" * 64)
        with self.assertRaisesRegex(CheckpointMismatch, "configuration differs"):
            self.commit()
        self.owner.stop_predecessor.assert_not_called()

    def test_guard_still_occupied_refuses_before_effect(self):
        self.owner.guard_pool.return_value = {"occupied": 1, "queued": 0}
        with self.assertRaisesRegex(CheckpointMismatch, "Guard Pool"):
            self.commit()
        self.owner.stop_predecessor.assert_not_called()


del CheckpointFixture
