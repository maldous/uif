import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from uif import stokowski_workers_ai_free_cutoff as cutoff
from uif import stokowski_workers_ai_free_service as service
from uif import stokowski_workers_ai_model_policy as policy


class BoundedOwnerTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "bounds.json"

    def read(self):
        return policy.model_bounds(self.path, account="account", epoch="epoch", policy="free", daily_max=7_500_000)

    def test_missing_preserves_existing(self):
        self.assertEqual(self.read(), dict(policy.MODEL_RESERVATIONS))

    def test_exact_protected_manifest_can_replace_without_restart(self):
        st = policy.os.fstat
        value = {"schema": policy.SCHEMA, "account": "account", "epoch": "epoch", "policy": "free", "models": [
            {"model": "@cf/test/model", "capability": "assess-chat", "verified_rates_sha256": "f" * 64,
             "input_window": 1024, "input_millineurons": 11, "output_millineurons": 21}]}

        with patch.object(policy.os, "fstat", side_effect=lambda fd: SimpleNamespace(
                st_mode=st(fd).st_mode, st_size=st(fd).st_size, st_uid=0)):
            self.path.write_text(json.dumps(value))
            self.path.chmod(0o644)
            self.assertEqual(self.read(), {"@cf/test/model": 1024*11+policy.MAX_OUTPUT_TOKENS*21})
            value["models"] = []
            self.path.write_text(json.dumps(value))
            self.path.chmod(0o644)
            self.assertEqual(self.read(), {})
            value["epoch"] = "different"
            self.path.write_text(json.dumps(value))
            self.path.chmod(0o644)
            with self.assertRaises(ValueError):
                self.read()

    def test_model_set_only_reads_shared_budget_and_credential(self):
        db = sqlite3.connect(":memory:")
        db.execute("create table original(day text,maximum integer)")
        db.execute("create table paused(day text)")
        with patch.object(service,"token",return_value=("test-token","epoch")), patch.object(
                service,"open_db",return_value=db), patch.object(service,"_bounds",return_value={
                    "@cf/ac/model": 100}), patch.object(service,"HTTPSConnection") as net:
            result = service.model_set()
        self.assertEqual(result["credential_epoch"], "epoch")
        self.assertEqual([row["model"] for row in result["models"]], ["@cf/ac/model"])
        net.assert_not_called()


class MountTests(IsolatedAsyncioTestCase):
    async def test_uses_owner_model_set_and_retires_unusable_routes(self):
        status = {"policy":cutoff.POLICY,"credential_epoch":"epoch","model":"@cf/example/model",
                  "usable":True,"at": 100, "until":140}
        def capture(release, *, roster, enrollment, read_qualified):
            self.assertEqual(enrollment.roles, frozenset({"assess"}))
            return read_qualified
        with patch("uif.stokowski_mounted_assessment_feed.mount_dynamic_assessment_owner", side_effect=capture), patch.object(
                cutoff,"call_owner",return_value={"policy":cutoff.POLICY,"credential_epoch":"epoch",
                                                  "models":[status]}) as owner:
            reader = cutoff.mount_owner_model_set(None,roster=None,uid=980,credential_epoch="epoch",owner_sha="owner")
            row, = await reader()
            self.assertEqual(row.adapter.route.model, status["model"])
            self.assertEqual(row.adapter.route.roles, frozenset({"assess"}))
            owner.assert_called_once_with(980, {"action":"model-set"},4)
            status["usable"] = False
            self.assertEqual(await reader(), ())
            owner.return_value["credential_epoch"] = "different"
            self.assertIsNone(await reader())
