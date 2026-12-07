from unittest import TestCase
from unittest.mock import Mock

from tools.delivery.install_retained_foo_cutover import InstalledRetainedOwner


class InstalledRetainedOwnerTest(TestCase):
    def setUp(self):
        self.protection = Mock()
        self.protection.verify_paused_scheduler.return_value = True
        self.owner = InstalledRetainedOwner(self.protection)
        self.owner.manager = Mock()
        self.owner.disk = Mock()
        self.owner.before = {"InvocationID": "incumbent"}
        self.owner.prior = ("prior", ("old-launch",))
        self.owner.stage = ("target", ("new-launch",))
        self.owner.recovered = ("recovery", ("old-launch-wrapper",))
        self.owner.forward = {"name": "forward", "candidate": {"/etc/systemd/system/stokowski-foo.service.d/90-uif-commissioned-normal.conf": (0o444, b"new")}, "rollback": {}}
        self.owner.reverse = {"name": "reverse", "candidate": {"rollback-final": "unit"}}

    def test_rollback_restores_old_files_before_loading_checkpoint_wrapper(self):
        self.protection.read_intent.return_value = {"schema": "existing"}
        owner = self.owner
        owner.started = {"InvocationID": "candidate", "MainPID": 10, "BootID": "boot", "ControlGroup": "group",
                         "ExecMainStartTimestampMonotonic": 2, "NRestarts": 0}
        owner.disk.snapshot.return_value = {}
        log = Mock()
        log.attach_mock(owner.disk.apply, "apply")
        log.attach_mock(owner.manager.stop_exact, "stop")
        log.attach_mock(owner.manager.reload_stopped, "reload")
        log.attach_mock(owner.manager.start_exact, "start")
        owner.rollback_configuration("original", "target", "prior", "recovery")
        self.assertEqual([x[0] for x in log.mock_calls], ["stop", "apply", "apply", "reload", "start"])
        self.assertEqual(owner.disk.apply.call_args_list[0].kwargs,
                         {"prior_pin": "prior", "target_pin": "target", "rollback": True})
        self.assertEqual(owner.manager.start_exact.call_args.kwargs["expected_pin"], "recovery")

    def test_guard_pool_and_guard_source_must_both_answer_for_fresh_pid(self):
        owner = self.owner
        owner.started = {"MainPID": 200, "InvocationID": "candidate"}
        owner.manager._current.return_value = owner.started
        self.protection.read_enrolled_native_listeners.return_value = {
            "guard_source": "exact_absent", "review_pool": "exact_retained_preparation", "native_pid": 200, "request_sha256": "pin"}
        self.assertEqual(owner.verify_paused_candidate("original", {"native_read_request_sha256": "pin"}), "candidate")
        self.protection.read_enrolled_native_listeners.return_value["native_pid"] = 199
        with self.assertRaisesRegex(ValueError, "listeners unverified"):
            owner.verify_paused_candidate("original", {"native_read_request_sha256": "pin"})

    def test_unknown_unit_edit_never_reverses_selector(self):
        self.protection.read_intent.return_value = {"schema": "existing"}
        self.owner.disk.snapshot.return_value = {"other": "foreign"}
        with self.assertRaisesRegex(ValueError, "foreign unit"):
            self.owner.rollback_configuration("original", "target", "prior", "recovery")
        self.protection.select_commissioned_selector.assert_not_called()

    def test_same_stopped_witness_can_complete_unissued_rollback_start(self):
        self.owner.manager._current.return_value = {"ActiveState": "inactive"}
        self.owner.manager.effective_pin.return_value = "recovery"
        self.protection.phase_record.return_value = {"witness": {"stamp": 3}}
        self.protection.phase.return_value = False
        self.owner.reconcile_rollback_start()
        self.owner.manager.stopped_original.assert_called_once_with({"stamp": 3})
        self.protection.record_phase_once.assert_called_once_with("rollback-resume", witness={"stamp": 3})
        self.owner.manager.start_exact.assert_called_once()
        self.protection.phase.return_value = True
        with self.assertRaisesRegex(ValueError, "already requested"):
            self.owner.reconcile_rollback_start()
        self.owner.manager.start_exact.assert_called_once()

    def test_unknown_control_binding_blocks_local_rollback(self):
        intent = {"schema": "existing"}
        self.protection.read_intent.return_value = intent
        self.protection.control_disposition.return_value = {"outcome": "prior_with_unresolved_original"}
        self.assertFalse(self.owner.reconcile_for_rollback("original", intent))
        self.owner.manager._current.assert_not_called()
        self.owner.disk.apply.assert_not_called()

    def test_local_parked_with_confirmed_new_control_is_not_paired_rollback(self):
        self.owner.control_outcome = "replacement_bound"
        self.assertEqual(self.owner.rollback_disposition(), "local_parked_control_retained")
