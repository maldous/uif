from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly
from uif.stokowski_foo_normal_owner_configuration import (
    build_foo_configured_admission_publisher, build_foo_configured_native_workspace,
    build_foo_configured_normal_control, read_foo_normal_owner_configuration,
)

MODULE = "uif.stokowski_foo_normal_owner_configuration"


class FooNormalOwnerConfigurationTest(TestCase):
    def setUp(self):
        self.record = {"schema": "uif.foo-normal-owner-configuration/1",
            "installation_sha256": "a"*64, "release_sha256": "b"*64,
            **{name: "/protected/" + name for name in ("workspace_root", "plan_heads", "plan_records",
                                                        "stage_policies", "admission_leaves", "publisher_journal")},
            "publisher_endpoint": {"uid": 0, "path": "/protected/notifications.sock"},
            "control_endpoint": {"uid": 983, "path": "/protected/control.sock"},
            "native_workspace_endpoint": {"uid": 1000, "path": "/protected/native.sock"},
            "control_unit": "foo-control.service"}
        self.path = Path("/protected/config.json")
        with patch(MODULE + ".protected_record", return_value=self.record):
            self.config = read_foo_normal_owner_configuration(self.path, digest(self.record))

    def test_requires_exact_pin_and_separate_roots(self):
        with patch(MODULE + ".protected_record", return_value=self.record):
            with self.assertRaisesRegex(Hold, "configuration_pin"):
                read_foo_normal_owner_configuration(self.path, "c"*64)
        changed = self.record | {"plan_heads": self.record["admission_leaves"] + "/wrong"}
        with patch(MODULE + ".protected_record", return_value=changed):
            with self.assertRaisesRegex(Hold, "overlapping_roots"):
                read_foo_normal_owner_configuration(self.path, digest(changed))

    def test_native_control_and_publisher_use_the_same_selected_configuration(self):
        c = self.config
        native = EnrolledAssembly("native", 1000, 1000, c.release_sha256, c.installation_sha256,
            (("workspace-read", c.native_workspace_endpoint),), peer_uids=(("workspace-read", 983),))
        control = EnrolledAssembly("control", 983, 983, c.release_sha256, c.installation_sha256,
            (("completion", c.control_endpoint),))
        material = object.__new__(FooControlMaterial)
        for key, val in dict(control_uid=983, native_workspace_endpoint=c.native_workspace_endpoint,
            installation_sha256=c.installation_sha256, release_binding_sha256=c.release_sha256,
            workspace_roots={"UIF": c.workspace_root}).items():
            object.__setattr__(material, key, val)
        workspace = Mock()
        kwargs = {name: Mock() for name in ("observe_issue", "resolve_delivery_policy_pin", "observe_candidate",
                                            "clock", "read_retained_plan", "pin_retained_plan", "observe_retained_source")}
        read_source = Mock()
        with patch(MODULE + ".bind_foo_writable_site_policy", return_value={"native": workspace}) as site, patch(
                MODULE + ".bind_foo_normal_control_package") as cp, patch(
                MODULE + ".mount_foo_normal_control_completion") as complete, patch(
                MODULE + ".bind_foo_publisher_notify") as notify, patch(
                MODULE + ".mount_foo_normal_control_admission") as intake, patch(
                MODULE + ".bind_foo_admission_publisher_service") as publisher:
            build_foo_configured_native_workspace(config=c, assembly=native, observe_source=read_source,
                journal_root=Path("/protected/native-journal"), workspace_roots=material.workspace_roots,
                ordinary_resolve=Mock(), evidence_ingress=Mock())
            build_foo_configured_normal_control(config=c, assembly=control, material=material,
                binding=Mock(), observe_source=read_source, **kwargs)
            build_foo_configured_admission_publisher(config=c, observe_source=read_source)
            with self.assertRaisesRegex(Hold, "selection"):
                build_foo_configured_normal_control(config=c, assembly=replace(control, release_sha256="e"*64),
                    material=material, binding=Mock(), observe_source=read_source, **kwargs)
            self.assertEqual(site.call_count, 3)
            self.assertTrue(all(call == site.call_args for call in site.call_args_list))
            self.assertTrue(workspace.call_args.kwargs["root_publisher_read"])
            self.assertEqual(cp.call_args.kwargs["normal_context"]["admission_root"], c.admission_leaves)
            self.assertEqual(publisher.call_args.kwargs["admission_root"], c.admission_leaves)
            self.assertEqual(notify.call_args.kwargs["publisher_endpoint"], c.publisher_endpoint)
            self.assertIs(intake.call_args.kwargs["binding"], complete.return_value)
