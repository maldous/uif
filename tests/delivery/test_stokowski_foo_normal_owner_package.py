from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_foo_normal_owner_package import (
    bind_foo_normal_admission_publisher, bind_foo_normal_control_package,
)
from uif.stokowski_foo_writable_policy import (
    WritableAdmissionLeaves, WritablePolicyLookup, select_foo_writable_candidates,
)
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission


class FooNormalOwnerPackageTest(TestCase):
    def setUp(self):
        self.hints = tuple(OrdinaryAdmissionCandidate("UIF", str(uuid4()), "b"*64) for _ in range(3))
        self.ready = set(self.hints[1:])
        policy = WritablePolicyLookup(Mock(), lambda hint: "a"*64 if hint in self.ready else None)
        self.select = Mock(side_effect=lambda hints: select_foo_writable_candidates(policy, hints))
        self.rows = {
            hint: WritableNativeAuthorAdmission("UIF", f"FIX-{i}",
                NS(scope=NS(key=NS(issue_id=hint.issue_id)), scope_sha256=hint.scope_sha256),
                Path("/workspace") / f"FIX-{i}", (1, i+1), ("fixture.md",), "f"*64)
            for i, hint in enumerate(self.hints)
        }
        self.fresh = Mock(side_effect=self.rows.__getitem__)
        self.observe = Mock(side_effect=lambda hint, reviewed: self.rows[hint])
        self.continue_delivery = Mock()
        self.continue_delivery.read_original = Mock()
        self.publish = Mock(side_effect=self.rows.__getitem__)
        self.site = {"control": Mock(side_effect=lambda **kwargs:
                        self.observe if kwargs.get("observe_only") else self.fresh),
                     "normal_control": Mock(return_value=self.continue_delivery),
                     "publisher": Mock(return_value=WritableAdmissionLeaves(Mock(), self.publish)),
                     "select_fresh_candidates": self.select}
        self.context = {name: Mock() for name in
                        ("read_retained_plan", "pin_retained_plan", "observe_retained_source")}

    def test_control_and_root_publisher_share_dynamic_selection_and_isolate_a_hold(self):
        control = bind_foo_normal_control_package(site=self.site, material=object(),
            observe_issue=Mock(), normal_context=self.context)
        publisher = bind_foo_normal_admission_publisher(site=self.site, admission_root=Path("/root/leaf"),
            native_uid=1000, read_control_original=control.read_original, observe_native_placement=Mock())

        def prepare(hint):
            if hint == self.hints[1]:
                raise Hold("placement is uncertain")
            return self.rows[hint]

        self.fresh.side_effect = prepare
        self.assertEqual(control.prepare_batch(self.hints), (None, None, self.rows[self.hints[2]]))
        self.ready = {self.hints[2]}
        self.assertEqual(publisher.publish_batch(self.hints), (None, None, self.rows[self.hints[2]]))
        self.publish.assert_called_once_with(self.hints[2])
        self.assertIs(self.site["publisher"].call_args.kwargs["read_control_original"], control.read_original)
        self.assertIs(control.read_continuation, self.continue_delivery.read_original)

    def test_original_read_never_reprepares_and_foreign_locator_is_refused(self):
        control = bind_foo_normal_control_package(site=self.site, material=object(),
            observe_issue=Mock(), normal_context=self.context)
        hint = self.hints[1]
        self.assertEqual(control.read_original(hint, "original-plan"), self.rows[hint])
        self.observe.assert_called_once_with(hint, reviewed="original-plan")
        self.fresh.assert_not_called()
        self.select.assert_not_called()
        with self.assertRaises(Hold):
            control.prepare(OrdinaryAdmissionCandidate("OffMenu", hint.issue_id, hint.scope_sha256))
        self.fresh.assert_not_called()
