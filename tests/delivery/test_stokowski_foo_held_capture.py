from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_checkpoint import HeldNativeFailedCheckpoint
from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReadback
from uif.stokowski_foo_held_transport import HeldObservation, HeldReadBinding


class HeldCaptureTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.operation = self.root / "capture-op"
        self.operation.mkdir(mode=0o700)
        operation = sha256(self.operation.name.encode()).hexdigest()
        self.intent = HeldOverlayIntent("1" * 64, "2" * 64, "3" * 64, "a" * 32, operation, "5" * 64, "6" * 64)
        pins = {key: char * 64 for key, char in zip(
            ("claim_sha256", "fence_sha256", "journal_sha256", "replay_fence_sha256",
             "owner_sha256", "workspace_sha256", "original_sha256"), "1234567")}
        self.failed = HeldNativeFailedCheckpoint(dict(
            issue_id="4d77dd5b-3953-471f-aecc-a0ba78deeef1", issue_identifier="UIF-1",
            attempt=None, state_name="investigate", status="failed", session_id=None,
            error="unknown", **pins))
        self.retrying = (dict(issue_id="04c15ed4-5893-4561-a2f0-61970af302dd", issue_identifier="UIF-43",
                              attempt=1, session_id=None, state_name=None, status=None, error="paused"),)
        self.activity = HeldReadback("1" * 64, "2" * 64, "a" * 32, 10, ("Other", "UIF"),
                                     0, 0, (), "9" * 64, "a" * 64, 0, 0, None, digest([]))
        self.observation = HeldObservation(self.activity, self.failed, self.retrying)
        self.checkpoint = self.root / "checkpoint"
        self.selection = self.root / "selection"
        self.record = dict(schema="uif.foo-held-startup-checkpoint/2", operation_sha256=operation,
            predecessor_invocation="a" * 32, native_unit="native.service", native_uid=1000,
            installer_unit="installer.service", socket=str(self.root / "socket"), project="UIF",
            failed_sha256=digest([self.failed.row]), retrying_sha256=digest(self.retrying),
            settlements_sha256=digest([]), settlements=[], settlement_originals=[])
        self.intent_record = dict(operation=self.operation.name, manifest="7" * 64, held_intent_sha256=digest(asdict(self.intent)))
        self.locked = True
        self.predecessor = object.__new__(HeldReadBinding)
        self.predecessor.row = dict(operation_sha256=operation, installation_sha256="1" * 64,
                                    release_sha256="2" * 64, selection_sha256=digest({"selected": "old"}))
        self.predecessor.path = self.root / "enrollment"
        self.predecessor.pin = digest(self.predecessor.row)
        self.predecessor.units, self.predecessor.uids = ("native.service", "probe.service", "installer.service"), (1000, 0, 0)
        self.predecessor.destination = SimpleNamespace(selection_path=self.selection)
        self.predecessor.verify = lambda: self.locked
        self.predecessor.current = Mock(return_value=(ControlProcessIdentity(11, "a" * 32), object(), object()))

    def bind(self, samples=None, custody=None, selection=None):
        from uif import stokowski_foo_held_capture as subject
        samples = list(samples or (self.observation, replace(self.observation, activity=replace(self.activity, observed_at=11))))
        custody = dict(custody or {key: self.failed.row[key] for key in self.failed.row if key.endswith("_sha256")})
        docs = {self.operation / "intent.json": self.intent_record, self.selection: selection or {"selected": "old"},
                self.predecessor.path: self.predecessor.row, self.checkpoint: self.record}
        def observe(): return samples.pop(0)
        self.enterContext(patch.object(subject, "protected_record", side_effect=docs.__getitem__))
        self.enterContext(patch("uif.stokowski_foo_held_startup.protected_record", side_effect=docs.__getitem__))
        self.enterContext(patch.object(subject, "bind_installer_held_read", return_value=observe))
        return subject.bind_foo_held_capture(
            predecessor=self.predecessor, intent=self.intent, operation_directory=self.operation,
            manifest_sha256="7" * 64, checkpoint_path=self.checkpoint, checkpoint_sha256=digest(self.record),
            expected_projects=("Other", "UIF"), read_custody=lambda _: dict(custody))

    def test_reconcile_refuses_exclusion_loss_or_changed_predecessor_binding(self):
        capture = self.bind()
        capture.capture()
        self.locked = False
        with self.assertRaisesRegex(Hold, "exclusion"):
            capture.reconcile()
        self.locked = True
        self.predecessor.row["release_sha256"] = "0" * 64
        with self.assertRaisesRegex(Hold, "exclusion"):
            capture.reconcile()

    def test_capture_persists_one_authenticated_original_and_survives_owner_restart(self):
        capture = self.bind()
        self.assertIsNone(capture.capture())
        self.assertTrue((self.operation / "held-capture.json").is_file())
        self.predecessor.current.side_effect = AssertionError("read must use capture")
        self.assertEqual(capture.owners.read_captures(self.intent.predecessor_invocation), (self.failed,))
        with self.assertRaises(Hold): capture.capture()

    def test_capture_accepts_stable_event_evidence_after_forty_five_seconds(self):
        later = replace(self.observation, activity=replace(self.activity, observed_at=self.activity.observed_at + 45))
        capture = self.bind(samples=(self.observation, later))
        self.assertIsNone(capture.capture())
        self.assertEqual(capture.reconcile(), self.observation)

    def test_lost_reply_keeps_original_but_refuses_replay_or_changed_bytes(self):
        from uif import stokowski_foo_held_capture as subject
        capture = self.bind()
        publish = subject._publish_private_original
        def lose_reply(*args, **kwargs):
            publish(*args, **kwargs)
            raise TimeoutError("lost after fsync")
        self.enterContext(patch.object(subject, "_publish_private_original", side_effect=lose_reply))
        with self.assertRaises(TimeoutError):
            capture.capture()
        path = self.operation / "held-capture.json"
        self.assertTrue(path.is_file())
        before = self.predecessor.current.call_count
        self.assertEqual(capture.reconcile(), self.observation)
        self.assertEqual(self.predecessor.current.call_count, before)
        self.assertEqual(capture.owners.read_captures(self.intent.predecessor_invocation), (self.failed,))
        with self.assertRaises(Hold):
            capture.capture()
        path.write_bytes(path.read_bytes().replace(b"unknown", b"changed"))
        with self.assertRaises(Hold):
            capture.owners.read_captures(self.intent.predecessor_invocation)

    def test_capture_refuses_replay_late_apply_and_all_observed_drift(self):
        with self.assertRaises(Hold): self.bind(samples=(self.observation, replace(self.observation, retrying=()))).capture()
        (self.operation / "held-apply.json").write_bytes(b"late")
        with self.assertRaises(Hold): self.bind().capture()
        (self.operation / "held-apply.json").unlink()
        bad = {key: self.failed.row[key] for key in self.failed.row if key.endswith("_sha256")}
        bad["owner_sha256"] = "0" * 64
        with self.assertRaises(Hold): self.bind(custody=bad).capture()
        for field in ("accounting_epoch", "settlements_sha256", "accounting_baseline"):
            changed = replace(self.observation, activity=replace(self.activity, **{field: "0" * 64}))
            with self.subTest(field=field), self.assertRaises(Hold):
                self.bind(samples=(self.observation, changed)).capture()
            self.assertFalse((self.operation / "held-capture.json").exists())
        changed = HeldObservation(self.activity, HeldNativeFailedCheckpoint(dict(self.failed.row, error="changed")), self.retrying)
        with self.assertRaises(Hold): self.bind(samples=(self.observation, changed)).capture()
        changed = replace(self.observation, activity=replace(self.activity, active_writes=1, observed_at=self.activity.observed_at + 45))
        with self.assertRaises(Hold): self.bind(samples=(self.observation, changed)).capture()
        with self.assertRaises(Hold): self.bind(selection={"selected": "changed"}).capture()
