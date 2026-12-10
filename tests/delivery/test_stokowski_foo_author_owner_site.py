from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_foo_author_owner_site import build_foo_author_attempt_inputs
from uif.stokowski_foo_writable_policy import bind_foo_writable_admission_reader
from test_stokowski_foo_writable_policy import FooWritablePolicyTest

_MOD = "uif.stokowski_foo_author_owner_site"
_POLICY = "uif.stokowski_foo_writable_policy"


class AuthorAttemptInputsTest(FooWritablePolicyTest):
    def build(self):
        self.observer = Mock(return_value={"retained": "receipt"})
        with patch(_MOD + ".compose_foo_author_sender_ports") as senders, \
             patch(_MOD + ".bind_foo_writable_policy_reader", return_value=self.policy), \
             patch(_MOD + ".mount_workspace_observer", return_value=self.observer) as observer:
            ports = build_foo_author_attempt_inputs(
                policy_path=Path("/etc/uif/writable.json"), policy_sha256="a" * 64,
                installation_sha256=self.installation, admission_root=self.leaf_root,
                workspace_root=self.root, journal_root=Path("/var/lib/native/journal"),
                native_uid=1000, observe_source=self.source, senders=("protected-owner",),
            )
        senders.assert_called_once_with(("protected-owner",))
        self.resolve = observer.call_args.kwargs["resolve_reviewed"]
        return ports

    def test_factory_binds_real_readers_without_reading_or_publishing(self):
        with patch(_POLICY + ".protected_record") as policy_read, \
             patch(_POLICY + "._protected_directory") as leaves, \
             patch(_POLICY + "._publish_at") as publish:
            ports = self.build()
        self.assertEqual(set(ports), {"read_control_decision", "observe_workspace", "senders"})
        policy_read.assert_not_called()
        leaves.assert_not_called()
        publish.assert_not_called()
        self.observer.assert_not_called()

    def test_native_read_port_exposes_no_writer_or_privileged_callbacks(self):
        with patch(_POLICY + ".bind_foo_writable_admission_leaves") as binder:
            bind_foo_writable_admission_reader(root=self.leaf_root,
                installation_sha256=self.installation, workspace_root=self.root,
                native_uid=1000, policy=self.policy)
        self.assertEqual(set(binder.call_args.kwargs), {
            "root", "installation_sha256", "workspace_root", "native_uid", "policy", "read_only"})
        self.assertIs(binder.call_args.kwargs["read_only"], True)

    def test_absent_admission_cannot_open_workspace_original(self):
        ports = self.build()
        with patch(_POLICY + "._protected_directory", side_effect=FileNotFoundError):
            self.assertIsNone(ports["read_control_decision"](
                self.hint.project, self.hint.issue_id, self.hint.scope_sha256))
            with self.assertRaises(Hold):
                ports["observe_workspace"](self.admission)
        self.observer.assert_not_called()

    def test_workspace_observation_rechecks_the_exact_published_decision(self):
        read = Mock(return_value=self.admission)
        with patch(_MOD + ".bind_foo_writable_admission_reader", return_value=read):
            ports = self.build()
        with patch(_POLICY + ".protected_record", return_value=self.envelope):
            self.assertEqual(ports["observe_workspace"](self.admission), {"retained": "receipt"})
        self.observer.assert_called_once_with(self.hint,
            expected_workspace_sha256=self.approved.checkout.approved_workspace_sha256)
        self.assertEqual(read.call_count, 2)
        read.side_effect = [self.admission, replace(self.admission, placement_sha256="b" * 64)]
        with patch(_POLICY + ".protected_record", return_value=self.envelope):
            with self.assertRaises(Hold):
                ports["observe_workspace"](self.admission)


if __name__ == "__main__":
    unittest.main()
