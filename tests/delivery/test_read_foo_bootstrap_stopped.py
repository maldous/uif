from dataclasses import asdict
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import importlib.util

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_stop_owner import NativeUnitState
from uif.stokowski_foo_writer_barrier import WriterBarrier


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("bootstrap_stopped", ROOT / "tools/delivery/read_foo_bootstrap_stopped.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class BootstrapStoppedTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.operation = self.base / "operation"
        self.operation.mkdir()
        self.operation.chmod(0o700)
        self.intent = HeldOverlayIntent("1" * 64, "2" * 64, "3" * 64, "a" * 32,
                                        sha256(b"operation").hexdigest(), "5" * 64, "6" * 64)
        self.enterContext(patch.object(WriterBarrier, "sealed", return_value=True))
        self.enterContext(patch.object(WriterBarrier, "successor_entered", return_value=False))
        self.manifest = "7" * 64
        self.barrier = WriterBarrier(self.base / "barrier", 1, 2,
                                     self.intent.installation_sha256, self.intent.operation_sha256)
        self.original = dict(operation="operation", manifest=self.manifest,
                             held_intent_sha256=digest(asdict(self.intent)),
                             writer_barrier_sha256=self.barrier.pin)
        self.entry = self.held("apply", self.intent.predecessor_invocation, None)
        self.profile = self.enrollment({"forward": {"invocation": self.intent.predecessor_invocation}})
        self.records = {self.operation / "intent.json": self.original,
                        self.base / "stop-enrollment.json": self.profile}
        self.write("held-apply.json", self.entry)
        self.write_stop("forward", self.entry, self.intent.predecessor_invocation)

    def held(self, phase, invocation, epoch):
        return dict(schema="uif.foo-isolation-intent/1", direction=phase, manifest_sha256=self.manifest,
                    intent=asdict(self.intent), original_sha256=digest(self.original),
                    writer_barrier_sha256=self.barrier.pin, capture_sha256="8" * 64,
                    accounting_epoch=epoch, accounting_baseline=None if epoch is None else "9" * 64,
                    accounting_gap_sha256="c" * 64 if epoch is None else None,
                    direct_evidence_sha256="d" * 64, predecessor_invocation=invocation,
                    release_sha256=self.intent.predecessor_release_sha256 if phase == "apply"
                    else self.intent.successor_release_sha256)

    def enrollment(self, directions):
        return dict(schema="uif.foo-isolation-native-stop/1", role="native",
                    installation_sha256=self.intent.installation_sha256,
                    operation_sha256=self.intent.operation_sha256,
                    intent_sha256=digest(asdict(self.intent)), original_sha256=digest(self.original),
                    manifest_sha256=self.manifest, writer_barrier_sha256=self.barrier.pin,
                    native_unit="native.service", control_group="/system.slice/native.service",
                    projects=["ANQR", "CIX", "CQ", "Cloud", "OffMenu", "UIF"], directions=directions)

    def write(self, name, row):
        path = self.operation / name
        path.write_bytes(wire(row))
        path.chmod(0o600)

    def write_stop(self, direction, entry, invocation):
        policy = dict(kill_mode="control-group", send_sigkill=True, restart="no", timeout_stop_usec=1000000)
        manager = dict(policy=policy, main_pid=42, processes=[42])
        action = dict(schema="uif.foo-isolation-native-stop-action/2",
                      operation_sha256=self.intent.operation_sha256, direction=direction,
                      entry_sha256=digest(entry), invocation=invocation,
                      enrollment_sha256=digest(self.profile), unit="native.service",
                      control_group="/system.slice/native.service", manager=manager)
        receipt = dict(operation_sha256=self.intent.operation_sha256, direction=direction,
                       entry_sha256=digest(entry), stopped=True, custody_sha256=self.intent.custody_sha256,
                       predecessor_invocation=invocation)
        self.write("native-stop-" + direction + ".json", action)
        self.write("native-stopped-" + direction + ".json",
                   dict(schema="uif.foo-isolation-native-stopped/1", action_sha256=digest(action), receipt=receipt))
        return receipt

    def manager(self, unit, group):
        return NativeUnitState(unit, "", "inactive", "dead", 0, 0, "", (),
                               "control-group", True, "no", 1000000, "")

    def bind(self, **kwargs):
        values = dict(intent=self.intent, manifest_sha256=self.manifest, operation_directory=self.operation,
                      enrollment_path=self.base / "stop-enrollment.json", enrollment_sha256=digest(self.profile),
                      barrier=self.barrier, verify_persistent_exclusion=lambda intent, manifest, entry: True,
                      read_manager=self.manager)
        with patch.object(M, "protected_record", side_effect=self.records.__getitem__):
            return M.bind_read_stop_receipt(**(values | kwargs))

    def test_forward_stop_receipt_is_exact_and_manager_bound(self):
        read = self.bind()
        with patch.object(M, "protected_record", side_effect=self.records.__getitem__):
            receipt = read()
        self.assertEqual(receipt["direction"], "forward")
        self.assertEqual(receipt["predecessor_invocation"], self.intent.predecessor_invocation)

    def test_rollback_supersedes_forward_and_uses_forward_start_identity(self):
        forward_switch = dict(schema="uif.foo-isolation-switch/1", direction="forward",
                              operation_sha256=self.intent.operation_sha256, original_sha256=digest(self.original),
                              intent_sha256=digest(asdict(self.intent)), manifest_sha256=self.manifest)
        self.write("held-switch-forward.json", forward_switch)
        self.write("native-started-forward.json", dict(schema="uif.foo-isolation-native-started/1",
                   action_sha256="e" * 64, receipt=dict(operation_sha256=self.intent.operation_sha256,
                   direction="forward", entry_sha256=digest(forward_switch), invocation="b" * 32)))
        rollback = self.held("rollback", "b" * 32, "a" * 64)
        self.write("held-rollback.json", rollback)
        self.profile = self.enrollment({"forward": {"invocation": self.intent.predecessor_invocation},
                                        "rollback": {"invocation_source": "forward-start-original"}})
        self.records[self.base / "stop-enrollment.json"] = self.profile
        expected = self.write_stop("rollback", rollback, "b" * 32)
        read = self.bind()
        with patch.object(M, "protected_record", side_effect=self.records.__getitem__):
            self.assertEqual(read(), expected)

    def test_changed_terminal_manager_or_exclusion_refuses(self):
        read = self.bind(verify_persistent_exclusion=lambda *args: False)
        with patch.object(M, "protected_record", side_effect=self.records.__getitem__):
            with self.assertRaisesRegex(Hold, "changed"):
                read()
        def active(unit, group):
            return NativeUnitState(unit, "a" * 32, "active", "running", 42, 0, group, (42,),
                                   "control-group", True, "no", 1000000, "")
        read = self.bind(read_manager=active)
        with patch.object(M, "protected_record", side_effect=self.records.__getitem__):
            with self.assertRaisesRegex(Hold, "manager"):
                read()
