import json
import sys
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from test_ops_history import append, event, source

from uif.ops_admin import DEFINITIONS, Capability, Owner
from uif.ops_archive import ArchiveRequests
from uif.ops_controls import Controls
from uif.ops_history import History
from uif.ops_requests import Inbox, main


class ArchiveRequestsTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.operations = self.root / ".local/state/uif-operations"
        self.project = str(uuid4())
        self.revision = "a" * 40
        self.inbox = Inbox(Controls(self.operations / "receipts"))
        now = datetime.now(UTC)
        self.history = History(self.operations / "history", clock=lambda: now)
        journal = self.root / "coordinator.db"
        source(journal)
        append(journal, event(1, at=now - timedelta(days=91)))
        self.history.sync(journal)
        self.segment = self.history.summary()["archives"][0]
        self.history.record_receipt(str(uuid4()), "request_reconciliation", "completed")
        self.verifier = ArchiveRequests(
            self.inbox, self.history.root, self.project, self.revision
        )

    def request(self, *, qualification=False, digest=None):
        return self.inbox.submit(
            "morgan",
            self.project,
            self.revision,
            DEFINITIONS[Capability.ARCHIVE_VERIFY],
            {
                "request_id": str(uuid4()),
                "qualification_only": qualification,
                "segment": self.segment["name"],
                "archive_sha256": self.segment["sha256"] if digest is None else digest,
            },
        )

    def review(self, ref):
        self.inbox.report(
            ref, "requested", "reviewing", Owner.HISTORY, "owner-review-1"
        )

    def test_explicit_confirmation_and_verified_readback(self):
        ref = self.request()
        self.assertEqual(
            self.inbox.status("morgan", self.project, ref)["state"], "requested"
        )
        with self.assertRaises(PermissionError):
            self.verifier.preview(ref)
        self.review(ref)
        preview = self.verifier.preview(ref)
        with self.assertRaises(PermissionError):
            self.verifier.verify(ref, "different confirmation")
        verified = self.verifier.verify(ref, preview["confirmation"])
        self.assertEqual(verified["state"], "verified")
        self.assertEqual(verified["evidence"]["events"], 1)
        self.assertEqual(
            verified["evidence"]["administrative_receipt_store"], "present"
        )
        self.assertEqual(self.history.summary()["archives"][0], self.segment)
        status = self.inbox.status("morgan", self.project, ref)
        self.assertEqual(status["source"], "owner_archive_readback")
        self.assertNotIn("evidence", status)
        self.assertFalse(status["execution_authority"])
        self.assertEqual(
            [report["state"] for report in self.inbox.inspect(ref)["reports"]],
            ["reviewing", "submitted", "verified"],
        )
        with self.assertRaises(PermissionError):
            self.verifier.verify(ref, preview["confirmation"])

    def test_qualification_scope_wrong_digest_and_stale_approval(self):
        inert = self.request(qualification=True)
        with self.assertRaises(PermissionError):
            self.verifier.preview(inert)
        with self.assertRaises(PermissionError):
            self.verifier.reconcile(inert)
        ref = self.request(digest="f" * 64)
        self.review(ref)
        with self.assertRaises(ValueError):
            self.verifier.preview(ref)
        valid = self.request()
        self.inbox.report(
            valid, "requested", "reviewing", Owner.HISTORY, "owner-review-2"
        )
        for project, revision, clock in (
            (str(uuid4()), self.revision, time),
            (self.project, "b" * 40, time),
            (self.project, self.revision, lambda: time() + 301),
        ):
            with self.subTest(project=project, revision=revision, clock=clock):
                verifier = ArchiveRequests(
                    self.inbox, self.history.root, project, revision, clock=clock
                )
                with self.assertRaises(PermissionError):
                    verifier.preview(valid)

    def test_process_interruption_recovers_original_without_new_submission(self):
        ref = self.request()
        self.review(ref)
        preview = self.verifier.preview(ref)
        with (
            patch("uif.ops_archive.verify_segment", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.verifier.verify(ref, preview["confirmation"])
        self.assertEqual(self.inbox.inspect(ref)["state"], "submitted")
        with patch("uif.ops_archive.verify_segment", side_effect=PermissionError):
            self.assertEqual(self.verifier.reconcile(ref)["state"], "uncertain")
            self.assertEqual(self.verifier.reconcile(ref)["state"], "uncertain")
        restored = ArchiveRequests(
            Inbox(Controls(self.operations / "receipts")),
            self.history.root,
            self.project,
            self.revision,
        )
        self.assertEqual(restored.reconcile(ref)["state"], "verified")
        self.assertEqual(
            restored.reconcile(ref), {"reference": ref, "state": "verified"}
        )
        self.assertEqual(
            [report["state"] for report in self.inbox.inspect(ref)["reports"]],
            ["reviewing", "submitted", "uncertain", "verified"],
        )

    def test_corrupt_segment_never_yields_verified(self):
        ref = self.request()
        self.review(ref)
        path = self.history.archive / self.segment["name"]
        path.write_bytes(b"corrupt")
        failed = self.verifier.verify(ref, self.verifier.preview(ref)["confirmation"])
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(
            failed["evidence"], {"result": "failed", "reason": "checksum_mismatch"}
        )
        self.assertFalse(self.inbox.inspect())

    def test_uncertain_corrupt_readback_settles_only_archive_observation(self):
        ref = self.request()
        self.review(ref)
        preview = self.verifier.preview(ref)
        with patch("uif.ops_archive.verify_segment", side_effect=PermissionError):
            report = self.verifier.verify(ref, preview["confirmation"])
        self.assertEqual(report["state"], "uncertain")
        with self.assertRaises(ValueError):
            self.inbox.report(
                ref, "uncertain", "failed", Owner.HISTORY, "manual-failure"
            )

        original = self.history.archive / self.segment["name"]
        original.write_bytes(b"corrupt")
        failed = self.verifier.reconcile(ref)
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["evidence"]["reason"], "checksum_mismatch")
        self.assertEqual(self.verifier.reconcile(ref)["state"], "failed")
        self.assertEqual(
            [report["state"] for report in self.inbox.inspect(ref)["reports"]],
            ["reviewing", "submitted", "uncertain", "failed"],
        )

        other = self.inbox.submit(
            "morgan",
            self.project,
            self.revision,
            DEFINITIONS[Capability.RESTART],
            {"request_id": str(uuid4())},
        )
        owner = self.inbox.inspect(other)["owner"]
        self.inbox.report(other, "requested", "reviewing", owner, "restart-review")
        self.inbox.report(other, "reviewing", "submitted", owner, "restart-submitted")
        with self.inbox.controls._db(write=True) as db, self.assertRaises(ValueError):
            self.inbox._record(
                db,
                other,
                "submitted",
                "failed",
                owner,
                "restart-failed",
                archive_evidence={"result": "failed", "reason": "checksum_mismatch"},
            )
        self.assertEqual(self.inbox.inspect(other)["state"], "submitted")

    def test_owner_cli_checks_installed_binding_before_readback(self):
        ref = self.request()
        self.review(ref)
        config = self.root / "config"
        config.mkdir(mode=0o700)
        local_options = {
            "release": self.revision,
            "manifest": "b" * 64,
            "port": 8555,
            "origins": ["http://localhost:8555"],
            "read_only": True,
        }
        for name, data in (
            ("binding.json", {"project_id": self.project}),
            ("operations.json", local_options),
        ):
            path = config / name
            path.write_text(json.dumps(data))
            path.chmod(0o600)

        def invoke(command, project, revision, *extra):
            output = StringIO()
            argv = [
                "ops_requests",
                command,
                ref,
                "--project-id",
                project,
                "--release",
                revision,
            ]
            with patch.object(sys, "argv", argv + list(extra)), redirect_stdout(output):
                main()
            return json.loads(output.getvalue())

        with (
            patch("uif.service.CONFIG", config),
            patch("uif.ops_requests.Path.home", return_value=self.root),
            patch("uif.ops_requests.os.umask"),
            patch.dict(
                sys.modules,
                {"uif.revision": SimpleNamespace(SOURCE={"commit": self.revision})},
            ),
        ):
            with self.assertRaises(PermissionError):
                invoke("preview-archive", str(uuid4()), self.revision)
            with self.assertRaises(PermissionError):
                invoke("preview-archive", self.project, "c" * 40)
            preview = invoke("preview-archive", self.project, self.revision)
            result = invoke(
                "verify-archive",
                self.project,
                self.revision,
                "--confirmation",
                preview["confirmation"],
            )
            self.assertEqual(result["state"], "verified")
