from contextlib import nullcontext
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_foo_writable_owner_site import (
    bind_enrolled_foo_writable_control, bind_enrolled_foo_writable_workspace_ports,
    bind_foo_writable_site_policy,
)
from uif.stokowski_foo_writable_policy import WritableIssuePolicyDirectories
from test_stokowski_control_writable_provision import ControlWritableProvisionTest

_MOD = "uif.stokowski_foo_writable_owner_site"


class FooWritableOwnerSiteTest(ControlWritableProvisionTest):
    def _material(self):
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
        return material, authority

    def test_control_mount_reuses_enrolled_material_and_durable_journal(self):
        material, authority = self._material()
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

    def test_control_observer_does_not_create_or_sync_a_missing_journal(self):
        material, _ = self._material()
        with patch(_MOD + "._transport"), patch(_MOD + ".bind_control_writable_provision") as bind:
            bind_enrolled_foo_writable_control(material=material, read_approved_plan=self.read_plan,
                pin_approved_plan=self.read_pin, observe_issue=self.observe_issue,
                observe_source=self.observe_source, observe_only=True)
        args = bind.call_args.kwargs
        self.assertIs(args["observe_only"], True)
        with patch(_MOD + ".os.geteuid", return_value=983), \
             patch(_MOD + "._handoff_directory", return_value=nullcontext(10)), \
             patch(_MOD + ".os.mkdir") as mkdir, patch(_MOD + ".os.fsync") as fsync, \
             patch(_MOD + ".os.open", side_effect=FileNotFoundError), \
             patch(_MOD + ".FixedOrdinaryGrantCaller") as fixed:
            with self.assertRaises(FileNotFoundError):
                args["grant_caller_for"](self.hint, self.approved)
        mkdir.assert_not_called()
        fsync.assert_not_called()
        fixed.assert_not_called()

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
        resolver = prepare.call_args.kwargs["resolve_reviewed"]
        self.assertIs(resolver, observer.call_args.kwargs["resolve_reviewed"])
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

    def test_root_uses_custody_and_bounded_source_not_control_evidence(self):
        import struct

        control = Mock(return_value="control")
        authorized_source = Mock(return_value="source")
        root = Mock(side_effect=lambda peer, raw, document, prior:
                    "custody" if document["schema"] == "custody" else prior(peer, raw, document))

        def ingress(**kwargs):
            read = kwargs["evidence_ingress"]
            return lambda connection: read(connection, b"request", connection.document)

        with patch(_MOD + ".bind_native_workspace_read_ingress", side_effect=ingress):
            ports = bind_enrolled_foo_writable_workspace_ports(
                native_uid=1000, control_uid=983, release_sha256="4"*64,
                journal_root=Path("/var/lib/owner/native"), workspace_roots={"UIF": self.target.parent},
                read_author_plan=self.read_plan, pin_author_plan=self.read_pin, ordinary_resolve=Mock(),
                evidence_ingress=control, root_publisher_read=True,
                publisher_source=authorized_source, root_publisher_evidence=root)
        connection=Mock()
        connection.__enter__=Mock(return_value=connection)
        connection.__exit__=Mock(return_value=False)
        connection.document={"schema": "custody"}
        connection.getsockopt.return_value=struct.pack("iII",32,0,0)
        self.assertEqual(ports["workspace-read"](connection),"custody")
        connection.document={"schema": "source"}
        self.assertEqual(ports["workspace-read"](connection),"source")
        control.assert_not_called()
        connection.document={"schema": "control"}
        connection.getsockopt.return_value=struct.pack("iII",33,983,983)
        self.assertEqual(ports["workspace-read"](connection),"control")
        self.assertEqual(root.call_count,2)
        authorized_source.assert_called_once()

    def test_native_handlers_bind_the_real_existing_dispatch_interfaces(self):
        # Do not mock the dispatch factories: an incorrect keyword previously
        # prevented the mounted Native role from starting at all.
        ports = bind_enrolled_foo_writable_workspace_ports(
            native_uid=1000, control_uid=983, release_sha256="4" * 64,
            journal_root=Path("/var/lib/owner/native"),
            workspace_roots={"UIF": self.target.parent},
            read_author_plan=self.read_plan, pin_author_plan=self.read_pin,
            ordinary_resolve=Mock(),
        )
        self.assertEqual(set(ports), {"workspace", "workspace-read"})
        self.read_plan.assert_not_called()


_OWNER = "uif.stokowski_foo_writable_owner_site"
_POLICY = "uif.stokowski_foo_writable_policy"


class FooWritableSitePolicyCompositionTest(unittest.TestCase):
    def setUp(self):
        self.installation = "a" * 64
        self.root = Path("/var/lib/native/uif")
        self.envelope = {
            "schema": "uif.foo-writable-author-policy/1",
            "installation_sha256": self.installation, "entries": [],
        }
        self.source = Mock()
        self.site = bind_foo_writable_site_policy(
            policy_path=Path("/etc/uif/writable.json"), policy_sha256=digest(self.envelope),
            installation_sha256=self.installation, workspace_root=self.root,
            observe_source=self.source,
        )
        self.material = object.__new__(FooControlMaterial)
        object.__setattr__(self.material, "installation_sha256", self.installation)
        object.__setattr__(self.material, "workspace_roots", {"UIF": self.root})
        self.hint = OrdinaryAdmissionCandidate("UIF", "00000000-0000-4000-8000-000000000042", "b" * 64)

    def native(self, roots):
        return self.site["native"](
            native_uid=1000, control_uid=1001, release_sha256="c" * 64,
            journal_root=Path("/var/lib/native/journal"), workspace_roots=roots,
            ordinary_resolve=Mock(),
        )

    def test_three_roles_share_pinned_readers_without_issue_effects(self):
        issue = Mock()
        with patch(_OWNER + ".bind_enrolled_foo_writable_control") as control, \
             patch(_OWNER + ".bind_enrolled_foo_writable_workspace_ports") as native, \
             patch(_OWNER + ".bind_foo_writable_admission_leaves") as installer, \
             patch(_OWNER + ".bind_foo_writable_admission_reader") as admission, \
             patch("uif.stokowski_control_normal_delivery.bind_normal_delivery_plan_reader") as continuation, \
             patch(_POLICY + ".protected_record", return_value=self.envelope) as record:
            self.site["control"](material=self.material, observe_issue=issue)
            self.native({"UIF": self.root})
            self.assertIs(self.site["publisher"], self.site["installer"])
            self.site["publisher"](root=Path("/var/lib/native/admissions"), native_uid=1000,
                read_control_original=Mock(), observe_native_placement=Mock())
            self.site["continuation"](delivery_policy_path=Path("/etc/uif/delivery.json"),
                delivery_policy_sha256="d" * 64,
                admission_root=Path("/var/lib/native/admissions"), native_uid=1000)
            record.assert_not_called()
            kwargs = control.call_args.kwargs
            policy = installer.call_args.kwargs["policy"]
            self.assertIs(admission.call_args.kwargs["policy"], policy)
            self.assertIs(continuation.call_args.kwargs["read_writable_plan"], policy.read_plan)
            self.assertIs(continuation.call_args.kwargs["read_admission"], admission.return_value)
            self.assertIs(kwargs["read_approved_plan"], policy.read_plan)
            self.assertIs(native.call_args.kwargs["read_author_plan"], policy.read_plan)
            self.assertIs(kwargs["pin_approved_plan"], policy.read_pin)
            self.assertIs(native.call_args.kwargs["pin_author_plan"], policy.read_pin)
            self.assertIsNone(policy.read_plan(self.hint))
            self.assertIsNone(policy.read_pin(self.hint))
            record.return_value = self.envelope | {"entries": [{}]}
            with self.assertRaises(Hold):
                policy.read_plan(self.hint)
        self.source.assert_not_called()
        issue.assert_not_called()


    def test_dynamic_site_reads_control_head_before_any_publisher_output_exists(self):
        roots = WritableIssuePolicyDirectories(Path("/etc/uif/control/heads"),
                                               Path("/etc/uif/control/policies"))
        self.site = bind_foo_writable_site_policy(
            policy_path=None, policy_sha256=None, installation_sha256=self.installation,
            workspace_root=self.root, observe_source=self.source, issue_policies=roots,
        )
        pin = digest(self.envelope)
        head = {"schema": "uif.foo-control-writable-plan-head/1",
                "installation_sha256": self.installation, "issue_id": self.hint.issue_id,
                "scope_sha256": self.hint.scope_sha256, "policy_sha256": pin,
                "policy_path": str(roots.policies / ("policy-" + pin + ".json"))}
        original, placement = Mock(), Mock()
        with patch(_OWNER + ".bind_enrolled_foo_writable_control") as control, \
             patch(_OWNER + ".bind_enrolled_foo_writable_workspace_ports") as native, \
             patch(_OWNER + ".bind_foo_writable_admission_leaves") as publisher, \
             patch(_POLICY + "._protected_directory", return_value=nullcontext(10)) as directory, \
             patch(_POLICY + "._read_record_at", return_value=wire(head)) as read, \
             patch(_POLICY + ".protected_record", return_value=self.envelope) as record:
            self.site["control"](material=self.material, observe_issue=Mock())
            self.native({"UIF": self.root})
            control_reader = control.call_args.kwargs["read_approved_plan"]
            self.assertIs(native.call_args.kwargs["read_author_plan"], control_reader)
            # An empty approved policy is not a grant, but exercising the
            # bound lookup must not consult a downstream admission sink.
            self.assertIsNone(control_reader(self.hint))
            directory.assert_called_once_with(roots.heads, 0)
            read.assert_called_with(10, self.hint.issue_id + ".json", 0)
            record.assert_called_once_with(Path(head["policy_path"]))
            publisher.assert_not_called()
            self.site["publisher"](root=Path("/var/lib/native/admissions"), native_uid=1000,
                read_control_original=original, observe_native_placement=placement)
            self.assertIs(publisher.call_args.kwargs["policy"].read_plan, control_reader)
            for output in (roots.heads, roots.heads.parent, roots.policies / "leaves"):
                with self.assertRaisesRegex(Hold, "policy_output"):
                    self.site["publisher"](root=output, native_uid=1000,
                        read_control_original=original, observe_native_placement=placement)
            publisher.assert_called_once()
            original.assert_not_called()
            placement.assert_not_called()

    def test_normal_control_uses_the_same_fresh_policy_and_distinct_retained_inputs(self):
        roots = WritableIssuePolicyDirectories(Path("/etc/uif/control/heads"),
                                               Path("/etc/uif/control/policies"))
        site = bind_foo_writable_site_policy(
            policy_path=None, policy_sha256=None, installation_sha256=self.installation,
            workspace_root=self.root, observe_source=self.source, issue_policies=roots,
        )
        fresh, pin, retained, retained_pin, retained_source = (Mock() for _ in range(5))
        prefix = "uif.stokowski_control_normal_delivery."
        with patch(_OWNER + ".bind_enrolled_foo_writable_control") as control, patch(
                _OWNER + ".bind_foo_writable_admission_reader") as admission, patch(
                prefix + "bind_per_issue_normal_delivery_plan_reader", return_value=(fresh, pin)) as reader, patch(
                prefix + "bind_enrolled_foo_normal_delivery_control") as normal:
            site["control"](material=self.material, observe_issue=Mock())
            result = site["normal_control"](material=self.material,
                delivery_policy_root=Path("/etc/uif/control/stage-policies"),
                resolve_delivery_policy_pin=Mock(), admission_root=Path("/var/lib/native/admissions"),
                native_uid=1000, observe_candidate=Mock(), clock=Mock(),
                read_retained_plan=retained, pin_retained_plan=retained_pin,
                observe_retained_source=retained_source)
            self.assertIs(result, normal.return_value)
            self.assertIs(reader.call_args.kwargs["read_writable_plan"],
                          control.call_args.kwargs["read_approved_plan"])
            self.assertIs(reader.call_args.kwargs["read_admission"], admission.return_value)
            self.assertIs(normal.call_args.kwargs["read_approved_plan"], fresh)
            self.assertIs(normal.call_args.kwargs["pin_approved_plan"], pin)
            self.assertIs(normal.call_args.kwargs["read_retained_plan"], retained)
            self.assertIs(normal.call_args.kwargs["pin_retained_plan"], retained_pin)
            self.assertIs(normal.call_args.kwargs["observe_retained_source"], retained_source)
            retained.assert_not_called()
            fresh.assert_not_called()

    def test_owner_cannot_attach_another_installation_or_workspace(self):
        object.__setattr__(self.material, "installation_sha256", "d" * 64)
        with patch(_OWNER + ".bind_enrolled_foo_writable_control") as control:
            with self.assertRaises(Hold):
                self.site["control"](material=self.material, observe_issue=Mock())
            control.assert_not_called()
        with patch(_OWNER + ".bind_enrolled_foo_writable_workspace_ports") as native:
            with self.assertRaises(Hold):
                self.native({"UIF": Path("/var/lib/wrong")})
            native.assert_not_called()
