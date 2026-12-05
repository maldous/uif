from hashlib import sha256
import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from uif.stokowski_trial_unknown_recovery import ISSUE_ID, OPERATION, SCOPE_SHA256, retain_unknown_trial_assessment


class TrialUnknownRecoveryTests(unittest.TestCase):
    def test_archive_is_exact_idempotent_and_leaves_original_held_after_interruption(self):
        row = {"issue_id": ISSUE_ID, "scope_sha256": SCOPE_SHA256, "run": 6, "state": "assess", "phase": "report-unknown",
               "report_posted": False, "provider_intent": {"invocation": OPERATION}}
        raw = json.dumps(row, indent=3).encode() + b"\n"
        expected = sha256(raw).hexdigest()
        with TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            record = workspace / "settlement.json"
            record.write_bytes(raw)
            archived = {}

            def retain(*args, context, **kwargs):
                encoded = json.dumps(context, sort_keys=True).encode()
                pin = sha256(encoded).hexdigest()
                archived.setdefault(pin, encoded)
                return pin

            publication = SimpleNamespace(
                _open_scoped_directory=lambda *_: os.open(workspace, os.O_RDONLY),
                _read_regular_bytes=lambda *_a, **_kw: record.read_bytes(),
                retain_stage_evidence=retain,
            )
            owner = Mock(side_effect=[None, None, RuntimeError("owner changed after archive")])
            with self.assertRaisesRegex(RuntimeError, "owner changed"):
                retain_unknown_trial_assessment(publication, workspace, expected, owner)
            self.assertEqual(len(archived), 1)
            pin = retain_unknown_trial_assessment(publication, workspace, expected, Mock())
            self.assertEqual(list(archived), [pin])
            self.assertEqual(record.read_bytes(), raw)
            self.assertEqual(base64.b64decode(json.loads(archived[pin])["settlement_base64"]), raw)
            record.write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "digest changed"):
                retain_unknown_trial_assessment(publication, workspace, expected, Mock())
            self.assertEqual(len(archived), 1)
