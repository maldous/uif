from unittest import TestCase
from unittest.mock import Mock

from tools.delivery.foo_retained_manager import RetainedFooManager
from tools.delivery.plan_retained_unit_configuration import DROPINS, UNIT_FILE, _pin


class FooRetainedManagerTest(TestCase):
    def setUp(self):
        self.argv = ("/opt/exact/bin/python", "-I", "/opt/exact/launch.py")
        self.files = {UNIT_FILE: (0o644, b"[Service]"),
                      DROPINS + "/zz.conf": (0o444, b"launch")}
        self.host = RetainedFooManager(Mock(), custody_held=lambda: True)
        self.host.disk.snapshot.return_value = self.files
        self.host._current = Mock(return_value=dict(
            NeedDaemonReload=False, FragmentPath=UNIT_FILE,
            DropInPaths=DROPINS + "/zz.conf",
            ExecStart=[(self.argv[0], list(self.argv), False)],
            ActiveState="active", SubState="running", MainPID=10, Job=[0, "/"]))
        self.host._effect = Mock()

    def test_effective_readback_requires_command_and_all_inputs(self):
        self.assertEqual(self.host.effective_pin(self.argv), _pin(self.files)[1])
        with self.assertRaisesRegex(ValueError, "complete pinned unit"):
            self.host.effective_pin(("/opt/foreign/exec",))
        self.host._current.return_value["DropInPaths"] = ""
        with self.assertRaisesRegex(ValueError, "complete pinned unit"):
            self.host.effective_pin(self.argv)

    def test_stop_rejects_different_manager(self):
        with self.assertRaisesRegex(ValueError, "moved before stop"):
            self.host.stop_exact(self.host._current.return_value | {"MainPID": 20})
        self.host._effect.assert_not_called()

    def test_start_refuses_loaded_shadow(self):
        self.host.stopped_original = Mock()
        self.host.effective_pin = Mock(return_value="unexpected")
        with self.assertRaisesRegex(ValueError, "changed before start"):
            self.host.start_exact({}, argv=self.argv, expected_pin="wanted")
        self.host._effect.assert_not_called()

    def test_observes_one_failed_start_without_a_second_start(self):
        prior = dict(BootID="same", ExecMainStartTimestampMonotonic=100,
                     ControlGroup="/system.slice/stokowski-foo.service")
        failed = dict(BootID="same", ExecMainStartTimestampMonotonic=101, NRestarts=0,
                      ActiveState="failed", SubState="failed", Restart="no", ControlGroup="")
        self.host._current.return_value = failed
        self.host.effective_pin = Mock(return_value="candidate")
        self.host.stopped_original = Mock()
        witness = self.host.observe_failed_start(prior, argv=self.argv, expected_pin="candidate")
        self.assertEqual(witness["ControlGroup"], prior["ControlGroup"])
        self.host._effect.assert_not_called()
        failed["Restart"] = "on-failure"
        with self.assertRaisesRegex(ValueError, "not reconciled"):
            self.host.observe_failed_start(prior, argv=self.argv, expected_pin="candidate")
