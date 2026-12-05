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
                self.assertNotIn("response_format", payload)
                self.assertFalse(payload["provider"]["allow_fallbacks"])
                self.assertEqual(payload["provider"]["max_price"], {"prompt": 0, "completion": 0, "request": 0})
                read.assert_called_once_with({"id": "gen-fixture"}, key)
                client.reset_mock()
                with patch.object(worker, "read_ernie_generation", return_value=None):
                    with self.assertRaises(UnconfirmedTurn):
                        worker.run_readonly("assess", "fixture")
                    client.request.assert_called_once()
                    assessment = json.loads(client.request.call_args.kwargs["body"])
                    self.assertEqual(assessment["max_tokens"], 8192)
                    self.assertEqual(assessment["reasoning"], {"enabled": False})
                    fmt = assessment["response_format"]
                    schema = fmt["json_schema"]["schema"]["properties"]
                    self.assertEqual(fmt["type"], "json_schema")
                    self.assertTrue(fmt["json_schema"]["strict"])
                    self.assertEqual(schema["claims"]["items"]["properties"]["source"], {"type": "string"})
                    self.assertIn("blocked", schema["verdict"]["enum"])
                    self.assertIn({"type": "null"}, schema["routing"]["properties"]["working_source"]["anyOf"])
                    self.assertTrue(assessment["provider"]["require_parameters"])


    def test_generation_lookup_only_repeats_same_get_when_indexing_lags(self):
        from uif import stokowski_trial_openrouter_readback as readback

        key = b"fixture"
        response = {"id": "gen-fixture", "model": readback.EXACT_MODEL,
                    "provider": "Baidu", "usage": {"cost": 0}}
        receipt = {"id": "gen-fixture", "model": readback.EXACT_MODEL,
                   "provider_name": "Baidu", "total_cost": 0}
        with (patch.object(readback, "KEY_SHA256", sha256(key).hexdigest()),
              patch.object(readback, "_get", side_effect=[readback.MetadataStatus(404), receipt]) as get,
              patch.object(readback.time, "sleep") as delay):
            self.assertEqual(readback.read_ernie_generation(response, key), receipt)
            self.assertEqual(get.call_args_list[0], get.call_args_list[1])
            delay.assert_called_once_with(2)
        with (patch.object(readback, "KEY_SHA256", sha256(key).hexdigest()),
              patch.object(readback, "_get", side_effect=readback.MetadataStatus(403)) as get,
              patch.object(readback.time, "sleep") as delay):
            self.assertIsNone(readback.read_ernie_generation(response, key))
            get.assert_called_once()
            delay.assert_not_called()
