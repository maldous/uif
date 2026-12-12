from contextlib import nullcontext
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import Scope, SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_admission_evidence import ApprovedOrdinaryAdmission, CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
from uif.stokowski_cloudflare.ordinary_provisioning import OrdinaryPlan
from uif.stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_control_writable_provision import ReviewedWritableControlPlan
from uif.stokowski_foo_writable_policy import (
    bind_foo_writable_policy_reader, bind_foo_writable_admission_leaves,
    bind_retained_foo_writable_policy_reader, bind_retained_foo_writable_admission_reader,
    bind_foo_writable_admission_reader, select_foo_writable_candidates,
    bind_retained_foo_issue_policy_reader,
    render_foo_control_writable_plan_head, select_foo_writable_policy, WritableIssuePolicyDirectories,
)
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission

_MOD = "uif.stokowski_foo_writable_policy"


class FooWritablePolicyTest(unittest.TestCase):
    def setUp(self):
        key = LinearKey("670a0a00-5534-469a-86d8-ed1077cd0000",
                        "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", "00000000-0000-4000-8000-000000000042")
        scope = Scope("1447590493", key)
        source = SourcePin("maldous/uif", "develop", "a" * 40, "a" * 40, "b" * 40)
        self.installation = "c" * 64
        self.root = Path("/var/lib/native/uif")
        self.leaf_root = Path("/var/lib/native/admissions")
        self.assignment = NativeAssignment(scope, source, "d" * 64, "e" * 64, 4, ("native-attempt",))
        self.hint = OrdinaryAdmissionCandidate("UIF", key.issue_id, self.assignment.scope_sha256)
        plan = OrdinaryPlan("UIF", "UIF-42", "investigate", self.assignment)
        checkout = ReviewedOrdinaryWorkspace(plan, Path("/protected/uif.bundle"), "f" * 64, "0" * 64)
        checkout = replace(checkout, approved_workspace_sha256=digest(checkout.preimage()))
        grant = FirstOrdinaryGrant("original", scope, source, "native-session", "native-attempt",
                                   self.assignment.reconstruction_sha256, 2000, "1" * 64, 4096)
        self.approved = ReviewedWritableControlPlan(checkout, grant, ("src/owned.py",))
        raw = ApprovedOrdinaryAdmission(plan, grant, self.root, checkout.approved_workspace_sha256,
                                        self.installation)
        self.envelope = {"schema": "uif.foo-writable-author-policy/1",
            "installation_sha256": self.installation, "entries": [
                {"ordinary": asdict(raw) | {"workspace_root": str(self.root)},
                 "approved_paths": ["src/owned.py"], "decision_sha256": digest(self.approved.proof())},
            ]}
        self.source = Mock(return_value=CurrentOrdinarySource(source, source.base,
                                                            checkout.bundle, checkout.bundle_sha256))
        self.policy = bind_foo_writable_policy_reader(policy_path=Path("/etc/uif/writable.json"),
            policy_sha256=digest(self.envelope), installation_sha256=self.installation,
            workspace_root=self.root, observe_source=self.source)
        self.admission = WritableNativeAuthorAdmission("UIF", plan.issue_identifier, replace(self.assignment,
            expected_grant_sha256=digest(grant.body()["grant"])), self.root / plan.issue_identifier,
            (1, 2), self.approved.approved_paths, "a" * 64)
        self.read_control = Mock(return_value=self.admission)
        self.observe_placement = Mock(return_value={})
        self.leaf = bind_foo_writable_admission_leaves(root=self.leaf_root,
            installation_sha256=self.installation, workspace_root=self.root, native_uid=1000,
            policy=self.policy, read_control_original=self.read_control,
            observe_native_placement=self.observe_placement)

    def read_leaf(self):
        return self.leaf.read(self.hint.project, self.hint.issue_id, self.hint.scope_sha256)

    def test_policy_proves_exact_plan_and_returns_separately_pinned_digest(self):
        with patch(_MOD + ".protected_record", return_value=self.envelope):
            self.assertEqual(self.policy.read_plan(self.hint), self.approved)
            self.assertEqual(self.policy.read_pin(self.hint), digest(self.approved.proof()))

    def test_ordinary_policy_or_unpinned_path_decision_never_authorizes(self):
        for values in ({"schema": "uif.ordinary-approved-plans/1"}, {"entries": []}):
            with patch(_MOD + ".protected_record", return_value=self.envelope | values):
                with self.assertRaises(Hold):
                    self.policy.read_plan(self.hint)
        self.source.assert_not_called()

    def test_leaf_publication_and_read_use_exact_control_and_native_observations(self):
        with patch(_MOD + ".protected_record", return_value=self.envelope):
            with patch(_MOD + "._protected_directory", return_value=nullcontext(10)):
                with patch(_MOD + ".os.getresuid", return_value=(0, 0, 0)):
                    with patch(_MOD + "._placement") as placement:
                        with patch(_MOD + "._publish_at") as publish:
                            self.assertEqual(self.leaf.publish(self.hint), self.admission)
                placement.assert_called_once_with(self.admission, self.root, 1000, {})
                fd, name, raw, uid = publish.call_args.args
                self.assertEqual((fd, name, uid), (10, self.hint.issue_id + ".json", 0))
                with patch(_MOD + "._read_record_at", return_value=raw) as read:
                    self.assertEqual(self.read_leaf(), self.admission)
                read.assert_called_once_with(10, self.hint.issue_id + ".json", 0)

    def test_root_cannot_publish_without_current_enrolled_control_original(self):
        self.read_control.return_value = None
        with patch(_MOD + ".protected_record", return_value=self.envelope):
            with patch(_MOD + ".os.getresuid", return_value=(0, 0, 0)):
                with patch(_MOD + "._publish_at") as write:
                    with self.assertRaises(Hold):
                        self.leaf.publish(self.hint)
        write.assert_not_called()
        self.observe_placement.assert_not_called()

    def retained_policy(self):
        return bind_retained_foo_writable_policy_reader(
            policy_path=Path("/etc/uif/writable.json"), policy_sha256=digest(self.envelope),
            installation_sha256=self.installation, workspace_root=self.root,
            observe_retained_source=self.source,
        )

    def test_retained_policy_reobserves_original_after_develop_moves_without_fresh_admission(self):
        retained = self.retained_policy()
        original = self.source.return_value
        for current in ("9" * 40, None):
            self.source.return_value = replace(original, current_develop=current)
            with patch(_MOD + ".protected_record", return_value=self.envelope):
                with self.assertRaisesRegex(Hold, "foo_writable_policy_source"):
                    self.policy.read_plan(self.hint)
                self.assertEqual(retained.read_plan(self.hint), self.approved)
                self.assertEqual(retained.read_pin(self.hint), digest(self.approved.proof()))
        for wrong in (replace(original, bundle_sha256="8" * 64),
                      replace(original, source=replace(original.source, base="9" * 40))):
            self.source.return_value = wrong
            with patch(_MOD + ".protected_record", return_value=self.envelope), self.assertRaises(Hold):
                retained.read_plan(self.hint)

    def test_retained_lookup_cannot_bind_a_fresh_reader_or_publisher(self):
        retained = self.retained_policy()
        with self.assertRaises(Hold):
            bind_foo_writable_admission_reader(
                root=self.leaf_root, installation_sha256=self.installation,
                workspace_root=self.root, native_uid=1000, policy=retained,
            )
        with self.assertRaises(Hold):
            bind_foo_writable_admission_leaves(
                root=self.leaf_root, installation_sha256=self.installation,
                workspace_root=self.root, native_uid=1000, policy=retained,
                read_control_original=self.read_control, observe_native_placement=self.observe_placement,
            )

    def test_retained_leaf_requires_original_bytes_decision_and_real_prepared_directory(self):
        with TemporaryDirectory() as temporary:
            self.root = Path(temporary) / "native"
            self.root.mkdir(mode=0o700)
            workspace = self.root / "UIF-42"
            workspace.mkdir(mode=0o700)
            info = workspace.stat()
            receipt = {"path": str(workspace), "device": info.st_dev, "inode": info.st_ino,
                       "git_config_sha256": "6" * 64, "prepared_tree_sha256": "7" * 64}
            placement = {"workspace": receipt, "workspace_receipt_sha256": digest(receipt)}
            self.admission = replace(self.admission, workspace=workspace,
                                     workspace_directory=(info.st_dev, info.st_ino),
                                     placement_sha256=digest(receipt))
            self.envelope["entries"][0]["ordinary"]["workspace_root"] = str(self.root)
            self.source.return_value = replace(self.source.return_value, current_develop="9" * 40)
            retained = self.retained_policy()
            observe = Mock(return_value=placement)
            read = bind_retained_foo_writable_admission_reader(
                root=self.leaf_root, installation_sha256=self.installation,
                workspace_root=self.root, native_uid=info.st_uid, policy=retained,
                observe_retained_workspace=observe,
            )
            row = {"schema": "uif.foo-writable-native-admission/1",
                   "installation_sha256": self.installation,
                   "decision_sha256": digest(self.approved.proof()),
                   "admission": asdict(self.admission) | {"workspace": str(workspace)}}
            raw = wire(row)
            with (patch(_MOD + ".protected_record", return_value=self.envelope),
                  patch(_MOD + "._protected_directory", return_value=nullcontext(10)),
                  patch(_MOD + "._read_record_at", return_value=raw) as leaf,
                  patch(_MOD + "._publish_at") as publish):
                self.assertEqual(read("UIF", self.hint.issue_id, self.hint.scope_sha256), self.admission)
                observe.assert_called_once_with(self.admission)
                publish.assert_not_called()
                leaf.side_effect = [raw, wire(row | {"decision_sha256": "9" * 64})]
                self.assertIsNone(read("UIF", self.hint.issue_id, self.hint.scope_sha256))
                leaf.side_effect = None
                observe.return_value = {"workspace": receipt | {"inode": info.st_ino + 1},
                                        "workspace_receipt_sha256": digest(receipt)}
                self.assertIsNone(read("UIF", self.hint.issue_id, self.hint.scope_sha256))
                publish.assert_not_called()

    def issue_head(self):
        roots = WritableIssuePolicyDirectories(Path("/var/lib/ui/heads"), Path("/var/lib/ui/policies"))
        pin = digest(self.envelope)
        head = {"schema": "uif.foo-control-writable-plan-head/1", "installation_sha256": self.installation,
                "issue_id": self.hint.issue_id,
                "scope_sha256": self.hint.scope_sha256, "policy_sha256": pin,
                "policy_path": str(roots.policies / ("policy-" + pin + ".json"))}
        lookup = select_foo_writable_policy(policy_path=None, policy_sha256=None,
            installation_sha256=self.installation, workspace_root=self.root,
            observe_source=self.source, issue_policies=roots)
        return head, lookup

    def test_dynamic_leaf_retains_the_exact_reviewed_envelope_after_head_moves(self):
        head, fresh = self.issue_head()
        roots = WritableIssuePolicyDirectories(Path("/var/lib/ui/heads"), Path("/var/lib/ui/policies"))
        retained = bind_retained_foo_issue_policy_reader(
            admission_root=self.leaf_root, issue_policies=roots, installation_sha256=self.installation,
            workspace_root=self.root, observe_retained_source=self.source)
        shelf = {}
        def read(fd, name, uid):
            if fd == roots.heads:
                return wire(head)
            self.assertEqual(fd, self.leaf_root)
            return shelf.get(name)
        def publish(fd, name, data, uid):
            self.assertEqual(fd, self.leaf_root)
            self.assertNotIn(name, shelf)
            shelf[name] = data
        leaf = bind_foo_writable_admission_leaves(
            root=self.leaf_root, installation_sha256=self.installation, workspace_root=self.root,
            native_uid=1000, policy=fresh, read_control_original=self.read_control,
            observe_native_placement=self.observe_placement)
        recovered = bind_retained_foo_writable_admission_reader(
            root=self.leaf_root, installation_sha256=self.installation, workspace_root=self.root,
            native_uid=1000, policy=retained, observe_retained_workspace=lambda _: {})
        with (patch(_MOD + "._protected_directory", side_effect=lambda path, _: nullcontext(path)),
              patch(_MOD + "._read_record_at", side_effect=read),
              patch(_MOD + "._publish_at", side_effect=publish),
              patch(_MOD + ".protected_record", return_value=self.envelope) as record,
              patch(_MOD + ".os.getresuid", return_value=(0, 0, 0)),
              patch(_MOD + "._placement")):
            self.assertEqual(leaf.publish(self.hint), self.admission)
            self.assertEqual(leaf.read("UIF", self.hint.issue_id, self.hint.scope_sha256), self.admission)
            head["policy_sha256"] = "2"*64
            self.source.return_value = replace(self.source.return_value, current_develop="9"*40)
            self.assertEqual(recovered("UIF", self.hint.issue_id, self.hint.scope_sha256), self.admission)
            record.assert_called_with(Path(head["policy_path"]))
            old = shelf[self.hint.issue_id + ".json"]
            shelf[self.hint.issue_id + ".json"] = old.replace(
                digest(self.envelope).encode(), b"3"*64)
            self.assertIsNone(recovered("UIF", self.hint.issue_id, self.hint.scope_sha256))

    def test_issue_head_selects_current_approved_plan_for_each_consumer(self):
        head, lookup = self.issue_head()
        with patch(_MOD + "._protected_directory", return_value=nullcontext(10)), \
             patch(_MOD + "._read_record_at", return_value=wire(head)) as read, \
             patch(_MOD + ".protected_record", return_value=self.envelope) as record:
            self.assertEqual(lookup.read_plan(self.hint), self.approved)
            self.assertEqual(lookup.read_pin(self.hint), digest(self.approved.proof()))
            self.assertEqual(read.call_count, 4)
            read.assert_called_with(10, self.hint.issue_id + ".json", 0)
            record.assert_called_with(Path(head["policy_path"]))

    def test_issue_head_cannot_borrow_another_scope_or_read_arbitrary_path(self):
        head, lookup = self.issue_head()
        for changes, expected in (
            ({"issue_id": "00000000-0000-4000-8000-000000000098"}, "policy_head"),
            ({"scope_sha256": "7" * 64}, "policy_head"),
            ({"schema": "uif.canary-writable-policy-head/1"}, "policy_head"),
            ({"installation_sha256": "7" * 64}, "policy_head"),
            ({"policy_path": "/var/lib/other/policy.json"}, "policy_location"),
        ):
            with patch(_MOD + "._protected_directory", return_value=nullcontext(10)), \
                 patch(_MOD + "._read_record_at", return_value=wire(head | changes)), \
                 patch(_MOD + ".protected_record") as record:
                with self.assertRaisesRegex(Hold, expected):
                    lookup.read_plan(self.hint)
                record.assert_not_called()

    def test_issue_head_missing_or_replaced_does_not_fall_back(self):
        head, lookup = self.issue_head()
        with patch(_MOD + "._protected_directory", return_value=nullcontext(10)), \
             patch(_MOD + "._read_record_at", return_value=None), \
             patch(_MOD + ".protected_record") as record:
            self.assertIsNone(lookup.read_plan(self.hint))
            record.assert_not_called()
        with patch(_MOD + "._protected_directory", return_value=nullcontext(10)), \
             patch(_MOD + "._read_record_at", side_effect=[wire(head), None]), \
             patch(_MOD + ".protected_record", return_value=self.envelope):
            with self.assertRaisesRegex(Hold, "policy_changed"):
                lookup.read_pin(self.hint)

    def test_issue_head_does_not_accept_stale_develop_or_changed_policy(self):
        head, lookup = self.issue_head()
        self.source.return_value = replace(self.source.return_value, current_develop="9" * 40)
        with patch(_MOD + "._protected_directory", return_value=nullcontext(10)), \
             patch(_MOD + "._read_record_at", return_value=wire(head)), \
             patch(_MOD + ".protected_record", return_value=self.envelope):
            with self.assertRaisesRegex(Hold, "policy_source"):
                lookup.read_plan(self.hint)
        with patch(_MOD + "._protected_directory", return_value=nullcontext(10)), \
             patch(_MOD + "._read_record_at", return_value=wire(head)), \
             patch(_MOD + ".protected_record", return_value=self.envelope | {"entries": []}):
            with self.assertRaisesRegex(Hold, "policy_pin"):
                lookup.read_plan(self.hint)


    def test_discover_reads_protected_current_plan_not_tracker_strings(self):
        head, lookup = self.issue_head()
        with patch(_MOD + "._protected_directory", return_value=nullcontext(10)) as root, \
             patch(_MOD + "._read_record_at", return_value=wire(head)) as read, \
             patch(_MOD + ".protected_record", return_value=self.envelope):
            self.assertIsNone(lookup.read_hint("OffMenu", self.hint.issue_id))
            root.assert_not_called()
            with self.assertRaises(Hold):
                lookup.read_hint("UIF", "../policy")
            read.assert_not_called()
            self.assertEqual(lookup.read_hint("UIF", self.hint.issue_id), self.hint)
            with self.assertRaisesRegex(Hold, "policy_head"):
                lookup.read_hint("UIF", "00000000-0000-4000-8000-000000000098")

    def test_fresh_metadata_refill_without_issue_pair_or_stale_source_reuse(self):
        first_head, lookup = self.issue_head()
        first = self.approved.checkout.plan.attempt
        second_key = replace(first.scope.key, issue_id="00000000-0000-4000-8000-000000001750")
        second_scope = replace(first.scope, key=second_key)
        updated_source = replace(first.source, base="8" * 40, head="8" * 40, tree="9" * 40)
        second = replace(first, scope=second_scope, source=updated_source, scope_sha256="6" * 64,
                         attempts=("unrelated-attempt",))
        second_plan = replace(self.approved.checkout.plan, attempt=second, issue_identifier="UIF-1750")
        second_checkout = replace(self.approved.checkout, plan=second_plan, bundle_sha256="7" * 64)
        second_checkout = replace(second_checkout, approved_workspace_sha256=digest(second_checkout.preimage()))
        second_grant = replace(self.approved.grant, scope=second.scope, source=second.source,
                               attempt_id=second.attempts[0])
        approved = ReviewedWritableControlPlan(second_checkout, second_grant, ("docs/other.md",))
        record = ApprovedOrdinaryAdmission(second_plan, second_grant, self.root,
                                          second_checkout.approved_workspace_sha256, self.installation)
        second_envelope = self.envelope | {"entries": [
            {"ordinary": asdict(record) | {"workspace_root": str(self.root)},
             "approved_paths": list(approved.approved_paths), "decision_sha256": digest(approved.proof())},
        ]}
        pin = digest(second_envelope)
        second_head = first_head | {"issue_id": second_key.issue_id, "scope_sha256": second.scope_sha256,
                                    "policy_sha256": pin, "policy_path": "/var/lib/ui/policies/policy-" + pin + ".json"}
        second_hint = OrdinaryAdmissionCandidate("UIF", second_key.issue_id, second.scope_sha256)
        heads = {self.hint.issue_id + ".json": wire(first_head)}
        records = {Path(first_head["policy_path"]): self.envelope}
        current = [first.source.base]

        def observed(source):
            if source == first.source:
                return CurrentOrdinarySource(source, current[0], self.approved.checkout.bundle,
                                             self.approved.checkout.bundle_sha256)
            return CurrentOrdinarySource(source, current[0], second_checkout.bundle, second_checkout.bundle_sha256)

        self.source.side_effect = observed
        ordered = (self.hint, second_hint)
        with patch(_MOD + "._protected_directory", return_value=nullcontext(10)), \
             patch(_MOD + "._read_record_at", side_effect=lambda fd, name, uid: heads.get(name)), \
             patch(_MOD + ".protected_record", side_effect=records.__getitem__):
            result = select_foo_writable_candidates(lookup, ordered)
            self.assertEqual((result.ready, result.held), ((self.hint,), (second_hint,)))

            # Simulate the enrolled owner publishing independently approved
            # metadata after the branch moves, not a code or restart event.
            current[0] = updated_source.base
            heads[second_hint.issue_id + ".json"] = wire(second_head)
            records[Path(second_head["policy_path"])] = second_envelope
            result = select_foo_writable_candidates(lookup, ordered)
            self.assertEqual((result.ready, result.held), ((second_hint,), (self.hint,)))
            self.assertEqual(lookup.read_plan(second_hint), approved)
            self.assertEqual(lookup.read_hint("UIF", second_hint.issue_id), second_hint)

    def test_render_head_verifies_independent_plan_pin_without_any_publication(self):
        head, _ = self.issue_head()
        args = dict(hint=self.hint, policy_sha256=head["policy_sha256"],
                    installation_sha256=self.installation, workspace_root=self.root, observe_source=self.source,
                    issue_policies=WritableIssuePolicyDirectories(
                        Path("/var/lib/ui/heads"), Path("/var/lib/ui/policies")))
        with patch(_MOD + ".protected_record", return_value=self.envelope), \
             patch(_MOD + "._publish_at") as publish:
            self.assertEqual(render_foo_control_writable_plan_head(**args), wire(head))
            with self.assertRaisesRegex(Hold, "policy_pin"):
                render_foo_control_writable_plan_head(**(args | {"policy_sha256": "2" * 64}))
            self.source.return_value = replace(self.source.return_value, current_develop="3" * 40)
            with self.assertRaisesRegex(Hold, "policy_source"):
                render_foo_control_writable_plan_head(**args)
            publish.assert_not_called()

    def test_first_plan_publisher_is_create_only_and_uses_the_verified_head(self):
        from uif.stokowski_foo_writable_policy import bind_foo_control_initial_plan_publisher

        head, _ = self.issue_head()
        publisher = bind_foo_control_initial_plan_publisher(
            installation_sha256=self.installation, workspace_root=self.root, observe_source=self.source,
            issue_policies=WritableIssuePolicyDirectories(Path('/var/lib/ui/heads'), Path('/var/lib/ui/policies')))
        with patch(_MOD + ".os.getresuid", return_value=(0, 0, 0)), \
             patch(_MOD + "._protected_directory", return_value=nullcontext(19)), \
             patch(_MOD + ".protected_record", return_value=self.envelope), \
             patch(_MOD + "._publish_at", return_value=True) as publish, \
             patch(_MOD + "._read_record_at", return_value=wire(head)) as read:
            pin = head["policy_sha256"]
            self.assertTrue(publisher(self.hint, pin)["created"])
            publish.assert_called_once_with(19, self.hint.issue_id + ".json", wire(head), 0)
            publish.return_value = False
            self.assertFalse(publisher(self.hint, pin)["created"])
            read.return_value = b'conflict'
            with self.assertRaisesRegex(Hold, 'initial_plan_readback'):
                publisher(self.hint, pin)
            read.return_value = wire(head)
            self.source.return_value = replace(self.source.return_value, current_develop="3" * 40)
            publish.reset_mock()
            with self.assertRaisesRegex(Hold, "policy_source"):
                publisher(self.hint, pin)
            publish.assert_not_called()
        with patch(_MOD + ".os.getresuid", return_value=(983, 983, 983)):
            with self.assertRaisesRegex(Hold, "initial_plan_publisher_role"):
                publisher(self.hint, head["policy_sha256"])

    def test_approved_source_is_published_before_the_head_and_drives_control_lookup(self):
        from uif.stokowski_foo_writable_policy import bind_foo_control_initial_plan_source

        head, _ = self.issue_head()
        pin = head["policy_sha256"]
        roots = WritableIssuePolicyDirectories(Path('/var/lib/ui/heads'), Path('/var/lib/ui/policies'))
        opts = dict(installation_sha256=self.installation, workspace_root=self.root,
                    observe_source=self.source, issue_policies=roots)
        publish = bind_foo_control_initial_plan_source(**opts)
        lookup = select_foo_writable_policy(policy_path=None, policy_sha256=None, **opts)
        files = {}
        events = []

        def put(fd, name, raw, uid):
            key = (fd, name)
            events.append(key)
            if fd == 11 and not files:
                raise AssertionError("head before policy")
            old = files.setdefault(key, raw)
            self.assertEqual(old, raw)
            return True

        with patch(_MOD + ".os.getresuid", return_value=(0, 0, 0)), \
             patch(_MOD + "._protected_directory", side_effect=lambda p, uid:
                   nullcontext(11 if p == roots.heads else 22)), \
             patch(_MOD + "._publish_at", side_effect=put), \
             patch(_MOD + "._read_record_at", side_effect=lambda fd, n, uid: files.get((fd, n))), \
             patch(_MOD + ".protected_record", side_effect=lambda p: self.envelope):
            with self.assertRaisesRegex(Hold, "policy_pin"):
                publish(self.hint, reviewed_record=self.envelope, independently_approved_sha256="9" * 64)
            self.assertEqual(events, [])
            self.assertTrue(publish(self.hint, reviewed_record=self.envelope,
                                    independently_approved_sha256=pin)["created"])
            self.assertEqual(events, [(22, "policy-" + pin + ".json"),
                                      (11, self.hint.issue_id + ".json")])
            self.assertEqual(lookup.read_plan(self.hint), self.approved)
