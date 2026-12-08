from contextlib import nullcontext
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_writable_owner_site import (
    bind_enrolled_foo_writable_control, bind_enrolled_foo_writable_workspace_ports,
)
from test_stokowski_control_writable_provision import ControlWritableProvisionTest

_MOD = "uif.stokowski_foo_writable_owner_site"


class FooWritableOwnerSiteTest(ControlWritableProvisionTest):
    def test_control_mount_reuses_enrolled_material_and_durable_journal(self):
        material = object.__new__(FooControlMaterial)
        authority = AuthorityIdentity("authority", "1" * 64, "2" * 64, "control-session")
        for key, value in {
            "workspace_roots": {"UIF": self.target.parent}, "control_uid": 983,
            "decision_root": Path("/var/lib/owner/private"),
            "control_identity": authority, "release_binding_sha256": "3" * 64,
            "installation_sha256": self.installation,
            "native_prepare_endpoint": OwnerEndpoint(Path("/run/native/prepare.sock"), 1000),
            "native_workspace_endpoint": OwnerEndpoint(Path("/run/native/read.sock"), 1000),
        }.items():
            object.__setattr__(material, key, value)
        transport = object()
        with patch(_MOD + "._transport", return_value=transport):
            with patch(_MOD + ".bind_control_writable_provision") as bind:
                bind_enrolled_foo_writable_control(material=material, read_approved_plan=self.read_plan,
                    pin_approved_plan=self.read_pin, observe_issue=self.observe_issue, observe_source=self.observe_source)
        args = bind.call_args.kwargs
        caller = args["grant_caller_for"]
        name = "author-grant-" + digest({"installation": self.installation, "body": self.approved.grant.body()})
        self.assertEqual(args["native_prepare"], material.native_prepare_endpoint)
        self.assertEqual(args["native_workspace"], material.native_workspace_endpoint)
        with patch(_MOD + ".os.geteuid", return_value=983):
            with patch(_MOD + "._handoff_directory", return_value=nullcontext(10)):
                with patch(_MOD + ".os.mkdir") as mkdir:
                    with patch(_MOD + ".os.open", return_value=11):
                        with patch(_MOD + ".os.fstat", return_value=type("Info", (), {
                            "st_uid": 983, "st_mode": 0o700})()):
                            with patch(_MOD + ".os.fsync"), patch(_MOD + ".os.close"):
                                with patch(_MOD + ".FixedOrdinaryGrantCaller") as fixed:
                                    caller(self.hint, self.approved)
        mkdir.assert_called_once_with(name, mode=0o700, dir_fd=10)
        fixed.assert_called_once_with(transport, control_identity=authority,
            installation_sha256=self.installation, original_directory=material.decision_root / name)

    def test_native_workspace_handlers_use_exact_plan_and_fail_closed(self):
        ordinary = Mock(return_value=self.checkout)
        kwargs = {"native_uid": 1000, "control_uid": 983, "release_sha256": "4" * 64,
                  "journal_root": Path("/var/lib/owner/native"), "workspace_roots": {
                      "UIF": self.target.parent},
                  "read_author_plan": self.read_plan, "pin_author_plan": self.read_pin,
                  "ordinary_resolve": ordinary}
        with patch(_MOD + ".mount_workspace_intake") as prepare:
            with patch(_MOD + ".mount_workspace_observer") as observer:
                with patch(_MOD + ".bind_native_workspace_read_ingress") as read:
                    ports = bind_enrolled_foo_writable_workspace_ports(**kwargs)
        self.assertEqual(set(ports), {"workspace", "workspace-read"})
        resolver = prepare.call_args.kwargs["resolve_reviewed_workspace"]
        self.assertIs(resolver, observer.call_args.kwargs["resolve_reviewed_workspace"])
        self.assertIs(resolver, read.call_args.kwargs["resolve_reviewed"])
        self.assertEqual(resolver(self.hint), self.checkout)
        ordinary.assert_not_called()
        self.read_pin.return_value = None
        with self.assertRaises(Hold):
            resolver(self.hint)
        ordinary.assert_not_called()
        self.read_plan.return_value = None
        self.assertEqual(resolver(self.hint), self.checkout)
        ordinary.assert_called_once_with(self.hint)
