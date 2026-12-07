from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import unittest
from zipfile import ZipFile

from tools.delivery.verify_retained_cutover_checkpoint import (
    CheckpointMismatch, retained_rows, verify_checkpoint, retained_installer_preflight,
)


class RetainedCheckpointTest(unittest.TestCase):
    def setUp(self):
        self.manager = {"ActiveState": "active", "MainPID": "100", "InvocationID": "test"}
        self.id1 = "4d77dd5b-3953-471f-aecc-a0ba78deeef1"
        self.id2 = "4d77dd5b-3953-471f-aecc-a0ba78deeef2"
        self.state = {"pool": {"projects": [{"name": "UIF", "paused": True}], "global_running": 0},
            "counts": {"queued": 0}, "queued": [],
            "running": [{"issue_identifier": "UIF-1", "issue_id": self.id1,
                         "status": "settling", "session_id": "a" * 64}],
            "retrying": [{"issue_identifier": "UIF-2", "issue_id": self.id2,
                          "error": "paused", "attempt": 4}]}
        self.files = {f"UIF-1/.git/uif-original-effects/{'b' * 64}.{ext}": b"frozen"
            for ext in ("ordinary-start", "ordinary-completion-signal", "codex-intent", "codex-result")}
        for issue, iid, phase, session in (("UIF-1", self.id1, "report-unknown", "a" * 64),
                                           ("UIF-2", self.id2, "complete", None)):
            self.files[issue + "/.stokowski/settlement.json"] = json.dumps(
                {"identifier": issue, "issue_id": iid, "phase": phase, "session_id": session}).encode()

    def archive(self, files=None):
        files = self.files if files is None else files
        manifest = {"version": 1, "purpose": "retained-originals-checkpoint-not-install-admission",
                    "captured_at": "test", "manager": self.manager, "rows": retained_rows(self.state),
                    "occupancy": 0, "queued": 0, "paused": True,
                    "files": {p: sha256(b).hexdigest() for p, b in files.items()}}
        stream = BytesIO()
        with ZipFile(stream, "w") as z:
            z.writestr("manifest.json", json.dumps(manifest))
            for p, b in files.items():
                z.writestr("retained/" + p, b)
        return stream.getvalue()

    def verify(self, raw, **options):
        defaults = dict(expected_sha256=sha256(raw).hexdigest(), manager=self.manager,
                        live_state=self.state, read_live_original=self.files.__getitem__)
        return verify_checkpoint(raw, **(defaults | options))

    def test_exact_checkpoint_is_evidence_not_admission(self):
        result = self.verify(self.archive())
        self.assertFalse(result["install_admission"])
        self.assertEqual((result["settling"], result["held_retries"], result["files"]), (1, 1, 6))

    def test_live_work_or_unpaused_intake_refused(self):
        for change in ("busy", "open"):
            other = deepcopy(self.state)
            if change == "busy":
                other["pool"]["global_running"] = 1
            else:
                other["pool"]["projects"][0]["paused"] = False
            with self.assertRaisesRegex(CheckpointMismatch, "fenced and idle"):
                self.verify(self.archive(), live_state=other)

    def test_changed_retry_or_incumbent_refused(self):
        other = deepcopy(self.state)
        other["retrying"][0]["attempt"] = 5
        with self.assertRaisesRegex(CheckpointMismatch, "row set changed"):
            self.verify(self.archive(), live_state=other)
        with self.assertRaisesRegex(CheckpointMismatch, "predecessor differs"):
            self.verify(self.archive(), manager=self.manager | {"MainPID": "101"})

    def test_missing_effect_and_changed_bytes_refused(self):
        missing = dict(self.files)
        del missing[next(iter(missing))]
        with self.assertRaisesRegex(CheckpointMismatch, "missing exact original"):
            self.verify(self.archive(missing))
        with self.assertRaisesRegex(CheckpointMismatch, "bytes changed"):
            self.verify(self.archive(), read_live_original=lambda path: b"other")

    def test_pinned_archive_refuses_corruption(self):
        with self.assertRaisesRegex(CheckpointMismatch, "pin differs"):
            self.verify(self.archive(), expected_sha256="0" * 64)


    def test_retained_selection_distinguishes_holds_from_guard_work(self):
        raw = self.archive()
        pin = sha256(raw).hexdigest()
        selector = dict(schema="uif.retained-cutover-selection/1", unit="stokowski-foo.service",
                        checkpoint_sha256=pin, launcher_sha256="b" * 64,
                        runtime_sha256="c" * 64, rollback_sha256="d" * 64,
                        startup_sha256="e" * 64, prior_invocation=self.manager["InvocationID"],
                        intake_after_start="paused")
        selection = json.dumps(selector).encode()
        opts = dict(checkpoint=raw, checkpoint_pin=pin, live_before=self.state,
                    manager_before=self.manager, original_read=self.files.__getitem__,
                    selection=selection, expected_selection_pin=sha256(selection).hexdigest(),
                    guard_pool={"occupied": 0, "queued": 0})
        result = retained_installer_preflight(**opts)
        self.assertEqual(result["preflight"], "retained_checkpoint_matches")
        self.assertFalse(result["install_admission"])
        with self.assertRaisesRegex(CheckpointMismatch, "Guard Pool"):
            retained_installer_preflight(**(opts | {"guard_pool": {"occupied": 1, "queued": 0}}))
        with self.assertRaisesRegex(CheckpointMismatch, "selection pin"):
            retained_installer_preflight(**(opts | {"selection": selection + b" "}))
        other = json.dumps(selector | {"intake_after_start": "enabled"}).encode()
        with self.assertRaisesRegex(CheckpointMismatch, "selection scope"):
            retained_installer_preflight(**(opts | {"selection": other,
                                                   "expected_selection_pin": sha256(other).hexdigest()}))
