from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from uif import stokowski_trial_hosted_worker as worker
from uif.native_model_adapter import Unavailable, UnconfirmedTurn


class HostedWorkerTests(unittest.TestCase):
    def test_review_checks_worker_identity_before_transport(self):
        with patch.object(worker.os, "geteuid", return_value=1000):
            with self.assertRaises(Unavailable):
                worker.run_readonly("review", "fixture")

    def test_review_sends_one_pinned_request_and_requires_generation(self):
        key = b"fixture"
        with TemporaryDirectory() as directory:
            (Path(directory) / "openrouter-api-key").write_bytes(key)
            with (
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": directory}),
                patch.object(worker.os, "geteuid", return_value=883),
                patch.object(worker, "KEY_SHA256", sha256(key).hexdigest()),
                patch.object(worker, "eligible", return_value=True),
                patch.object(worker, "observe"),
                patch.object(worker, "HTTPSConnection") as connect,
                patch.object(worker, "read_reviewer_generation", return_value=None) as read,
            ):
                client = connect.return_value
                client.getresponse.return_value.status = 200
                client.getresponse.return_value.read.return_value = b'{"id":"gen-fixture"}'
                with self.assertRaises(UnconfirmedTurn):
                    worker.run_readonly("review", "fixture")
                client.request.assert_called_once()
                payload = json.loads(client.request.call_args.kwargs["body"])
                self.assertEqual(payload["model"], worker.EXACT_REVIEW_MODEL)
                self.assertEqual(payload["max_tokens"], 4096)
                self.assertFalse(payload["provider"]["allow_fallbacks"])
                self.assertEqual(payload["provider"]["max_price"], {"prompt": 0, "completion": 0, "request": 0})
                read.assert_called_once_with({"id": "gen-fixture"}, key)
                client.reset_mock()
                with patch.object(worker, "read_ernie_generation", return_value=None):
                    with self.assertRaises(UnconfirmedTurn):
                        worker.run_readonly("assess", "fixture")
                    client.request.assert_called_once()
                    self.assertEqual(json.loads(client.request.call_args.kwargs["body"])["max_tokens"], 8192)
