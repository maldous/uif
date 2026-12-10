from dataclasses import asdict, replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity, Scope, SourcePin
from uif.handoff_store import digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_writable_native_admission import (
    WritableNativeAuthorAdmission, bind_native_author_admission,
)


class WritableNativeAdmissionTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.issue = "00000000-0000-4000-8000-000000000042"
        project = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
        workspace_id = "670a0a00-5534-469a-86d8-ed1077cd0000"
        source = SourcePin("maldous/uif", "develop", "a" * 40, "b" * 40, "c" * 40)
        self.assignment = NativeAssignment(
            Scope("1447590493", LinearKey(workspace_id, project, self.issue)),
            source, "d" * 64, "e" * 64, 4, ("opaque-native-attempt",),
            expected_grant_sha256="f" * 64,
        )
        self.workspace = self.root / "UIF-42"
        self.workspace.mkdir(mode=0o700)
        identity = AuthorityIdentity("authority", "0" * 64, "1" * 64, "native-owner")
        st = self.workspace.stat()
        self.observed = {"path": str(self.workspace), "device": st.st_dev, "inode": st.st_ino,
                         "git_config_sha256": "2" * 64, "prepared_tree_sha256": "3" * 64}
        self.receipt = {"workspace": self.observed, "workspace_receipt_sha256": digest(self.observed)}
        self.record = WritableNativeAuthorAdmission("UIF", "UIF-42", self.assignment, self.workspace,
                         (st.st_dev, st.st_ino), ("src/owned.py",), self.receipt["workspace_receipt_sha256"])
        self.grant = {"authority": asdict(identity), "installation_sha256": "4" * 64,
                      "coordinator_epoch": 4, "state": "unclaimed"}
        self.control = Mock(return_value=self.record)
        self.observe_grant = Mock(return_value=self.grant)
        self.observe_workspace = Mock(return_value=self.receipt)
        uid_context = patch("uif.stokowski_writable_native_admission.os.geteuid", return_value=123)
        self.addCleanup(uid_context.stop)
        uid_context.start()
        # Production requires the actual enrolled non-root UID. Mock only
        # effective UID when running under a root-only test environment.
        actual_uid = self.root.stat().st_uid
        if actual_uid > 0:
            os.geteuid.return_value = actual_uid
        else:
            def owner_check(record, workspace_root, native_uid, receipt):
                # Check production validation using the actual fixture owner.
                self.original_placement(record, workspace_root, 0, receipt)
            from uif import stokowski_writable_native_admission as module
            self.original_placement = module._placement
            context = patch.object(module, "_placement", side_effect=owner_check)
            context.start()
            self.addCleanup(context.stop)
        self.read = bind_native_author_admission(
            workspace_root=self.root, native_uid=actual_uid or 123, native_identity=identity,
            installation_sha256="4" * 64, read_control_decision=self.control,
            observe_grant=self.observe_grant, observe_workspace=self.observe_workspace,
        )

    def obtain(self):
        return self.read("UIF", self.issue, self.assignment.scope_sha256)

    def test_current_verified_grant_and_placement_are_both_required(self):
        self.assertEqual(self.obtain(), self.record)
        self.observe_grant.assert_called_once_with(self.assignment, self.assignment.attempts[0])
        self.observe_workspace.assert_called_once_with(self.record)
        self.assertEqual(self.control.call_count, 2)

    def test_wrong_scope_and_unpinned_grant_stay_inert(self):
        self.assertIsNone(self.read("OffMenu", self.issue, self.assignment.scope_sha256))
        self.assertIsNone(self.read("UIF", "UIF-42", self.assignment.scope_sha256))
        self.control.assert_not_called()
        self.control.return_value = replace(self.record, assignment=replace(self.assignment, expected_grant_sha256=None))
        self.assertIsNone(self.obtain())
        self.observe_grant.assert_not_called()

    def test_existing_claim_does_not_authorize_replay(self):
        self.observe_grant.return_value = self.grant | {"state": "owned"}
        self.assertIsNone(self.obtain())
        self.observe_workspace.assert_not_called()

    def test_current_control_withdrawal_and_mismatched_workspace_refused(self):
        self.control.side_effect = (self.record, None)
        self.assertIsNone(self.obtain())
        self.control.side_effect = None
        self.workspace.rename(self.root / "incumbent-old")
        self.workspace.mkdir(mode=0o700)
        self.assertIsNone(self.obtain())

    def test_no_synthetic_placement_receipt_or_control_path_scope(self):
        self.observe_workspace.return_value = {"workspace": self.observed, "workspace_receipt_sha256": "a" * 64}
        self.assertIsNone(self.obtain())
        self.observe_workspace.return_value = self.receipt
        self.control.return_value = replace(self.record, approved_paths=("src/../outside",))
        self.assertIsNone(self.obtain())
