"""Exercise the selected Source entrypoint's protected maintenance binding."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import stat

from tools.delivery import run_foo_normal_source_owner as launcher
from uif import stokowski_foo_source_maintenance as maintenance
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_standing_source import SourceAuthority


class ConfiguredSourceMaintenance(TestCase):
    def setUp(self):
        self.profile = {key:"/protected/" + key for key in (
            "source_root", "publication_journal", "refresh_journal", "approval_root")}
        self.config = SimpleNamespace(installation_sha256="a"*64, release_sha256="b"*64,
            native_workspace_endpoint=SimpleNamespace(uid=1001))
        self.enrollment = dict(schema="uif.foo-source-maintenance-enrollment/1",
            profile_sha256=digest(self.profile), installation_sha256="a"*64, release_sha256="b"*64,
            project="Example", repository="example/project", action="verify",
            approval_path="/protected/approval.json", approval_sha256="c"*64,
            journal_root="/protected/private-maintenance")
        self.read = self.enterContext(patch.object(launcher, "protected_record",
            side_effect=lambda path: deepcopy(self.enrollment)))
        self.owner_check = Mock(return_value=True)
        self.verify = Mock(return_value={"status":"verified_only"})
        self.apply = Mock(return_value={"status":"applied"})
        self.bind = self.enterContext(patch.object(maintenance, "bind_source_maintenance",
            return_value=(self.verify, self.apply)))

    def selected(self, pin=None):
        return launcher.bind_configured_maintenance(config=self.config, profile=self.profile,
            profile_sha256=digest(self.profile), enrollment_path=Path("/approved/enrollment.json"),
            enrollment_sha256=pin or digest(self.enrollment),
            verify_owner_configuration=self.owner_check, observe_native=Mock(),
            project="Example", authority=SourceAuthority("example/project"),
            release_events=Path("/protected/release-events"))

    def test_verify_only_cannot_apply_and_uses_fixed_owner_paths(self):
        self.assertEqual(self.selected()(), {"status":"verified_only"})
        self.apply.assert_not_called()
        kwargs = self.bind.call_args.kwargs
        self.assertEqual(kwargs["project"], "Example")
        self.assertEqual(kwargs["native_uid"], 1001)
        self.assertEqual(kwargs["authority"].repository, "example/project")
        self.assertEqual(kwargs["approval_path"], Path("/protected/approval.json"))

    def test_apply_requires_separate_pinned_envelope_and_runs_verify_first(self):
        verify_pin = digest(self.enrollment)
        self.enrollment["action"] = "apply"
        with self.assertRaisesRegex(Hold, "maintenance_enrollment"):
            self.selected(verify_pin)
        steps = Mock()
        steps.attach_mock(self.verify, "verify")
        steps.attach_mock(self.apply, "apply")
        self.assertEqual(self.selected()(), {"status":"applied"})
        self.assertEqual([c[0] for c in steps.mock_calls], ["verify", "apply"])

    def test_mismatched_release_or_journal_overlap_fail_before_binding(self):
        self.enrollment["release_sha256"] = "f"*64
        with self.assertRaisesRegex(Hold, "maintenance_enrollment"):
            self.selected()
        self.enrollment["release_sha256"] = "b"*64
        self.enrollment["journal_root"] = self.profile["publication_journal"]
        with self.assertRaisesRegex(Hold, "maintenance_enrollment_paths"):
            self.selected()
        self.bind.assert_not_called()

    def test_changed_pinned_enrollment_holds_on_readback(self):
        self.selected()
        configuration = self.bind.call_args.kwargs["verify_configuration"]
        self.enrollment["action"] = "apply"
        with self.assertRaisesRegex(Hold, "maintenance_enrollment_changed"):
            configuration()

    def test_outbox_uses_pinned_native_uid_and_private_mode(self):
        root = Path("/protected/events")
        good = SimpleNamespace(st_uid=1001, st_mode=stat.S_IFDIR | 0o700)
        with patch.object(maintenance.os, "open", return_value=55), \
             patch.object(maintenance.os, "close") as close, \
             patch.object(maintenance.os, "fstat", return_value=good), \
             patch.object(maintenance.os, "listdir", return_value=["notice"]) as names, \
             patch.object(Path, "resolve", return_value=root), \
             patch.object(Path, "lstat", return_value=good):
            self.assertEqual(maintenance._event_names(root, 1001), ["notice"])
            names.assert_called_once_with(55)
            with self.assertRaisesRegex(Hold, "maintenance_events_custody"):
                maintenance._event_names(root, 1002)
            self.assertEqual(close.call_count, 2)
