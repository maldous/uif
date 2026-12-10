from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import Scope, SourcePin
from uif.handoff_store import Hold, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_admission_reconcile import WorkspaceAbsent
from uif.stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant, FixedOrdinaryGrantCaller
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_provisioning import OrdinaryPlan
from uif.stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_control_writable_provision import ReviewedWritableControlPlan, bind_control_writable_provision

_MOD = "uif.stokowski_control_writable_provision"


class ControlWritableProvisionTest(unittest.TestCase):
    def setUp(self):
        issue = "00000000-0000-4000-8000-000000000042"
        key = LinearKey("670a0a00-5534-469a-86d8-ed1077cd0000",
                        "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", issue)
        scope = Scope("1447590493", key)
        source = SourcePin("maldous/uif", "develop", "a" * 40, "a" * 40, "b" * 40)
        self.installation = "c" * 64
        self.assignment = NativeAssignment(scope, source, "d" * 64, "e" * 64, 4, ("native-attempt",))
        self.hint = OrdinaryAdmissionCandidate("UIF", issue, self.assignment.scope_sha256)
        plan = OrdinaryPlan("UIF", "UIF-42", "investigate", self.assignment)
        checkout = ReviewedOrdinaryWorkspace(plan, Path("/protected/uif.bundle"), "f" * 64, "0" * 64)
        self.checkout = replace(checkout, approved_workspace_sha256=digest(checkout.preimage()))
        grant = FirstOrdinaryGrant("original", scope, source, "native-session", "native-attempt",
                                   self.assignment.reconstruction_sha256, 2000, "1" * 64, 4096)
        self.approved = ReviewedWritableControlPlan(self.checkout, grant, ("src/owned.py",))
        self.read_plan = Mock(return_value=self.approved)
        self.read_pin = Mock(return_value=digest(self.approved.proof()))
        self.observe_issue = Mock(return_value=CurrentOrdinaryIssue("UIF", scope, "UIF-42",
            self.assignment.scope_sha256, True, "claim_absent", 4, self.installation))
        self.observe_source = Mock(return_value=CurrentOrdinarySource(source, source.base,
            self.checkout.bundle, self.checkout.bundle_sha256))
        self.target = Path("/var/lib/stokowski/uif/UIF-42")
        placement = {"path": str(self.target), "device": 1, "inode": 123, "git_config_sha256": "2" * 64,
                     "prepared_tree_sha256": "3" * 64}
        self.receipt = {"workspace": placement, "workspace_receipt_sha256": digest(placement)}
        self.read_native = Mock(return_value=self.receipt)
        self.grant_result = {"grant_sha256": digest(grant.body()["grant"])}
        self.grant_factory = Mock()
        caller = object.__new__(FixedOrdinaryGrantCaller)
        self.grant_factory.return_value = caller
        for member, value in [("verify_enrolled_project", None), ("__call__", self.grant_result),
                              ("observe_retained", self.grant_result)]:
            context = patch.object(FixedOrdinaryGrantCaller, member, return_value=value)
            self.addCleanup(context.stop)
            setattr(self, "grant" + member, context.start())
        self.provision = self.bind()

    def bind(self, **kwargs):
        with patch(_MOD + ".bind_native_workspace_read_client", return_value=self.read_native):
            return bind_control_writable_provision(control_uid=983,
                 native_prepare=OwnerEndpoint(Path("/run/native/prepare.sock"), 1000),
                 native_workspace=OwnerEndpoint(Path("/run/native/workspace-read.sock"), 1000),
                 release_sha256="4" * 64, installation_sha256=self.installation, workspace_root=self.target.parent,
                 read_approved_plan=self.read_plan, pin_approved_plan=self.read_pin, observe_issue=self.observe_issue,
                 observe_source=self.observe_source, grant_caller_for=self.grant_factory, **kwargs)

    def run_action(self, status=983):
        with patch(_MOD + ".os.geteuid", return_value=status):
            with patch(_MOD + "._notify") as notify:
                self.notify = notify
                return self.provision(self.hint)

    def test_authenticates_existing_workspace_and_issues_only_matching_control_original(self):
        admission = self.run_action()
        self.notify.assert_not_called()
        self.assertEqual(admission.workspace, self.target)
        self.assertEqual(admission.approved_paths, self.approved.approved_paths)
        self.assertEqual(admission.assignment.expected_grant_sha256, self.grant_result["grant_sha256"])
        self.grant__call__.assert_called_once_with(self.approved.grant)
        self.grantobserve_retained.assert_called_once()

    def test_exact_absence_allows_native_prepare_but_ack_is_not_placement(self):
        self.read_native.side_effect = (
            WorkspaceAbsent(self.hint, self.checkout.approved_workspace_sha256), None,
        )
        with self.assertRaises(Hold):
            self.run_action()
        self.notify.assert_called_once()
        self.grant__call__.assert_not_called()

    def test_does_not_replace_or_claim_when_issue_changed(self):
        issue = self.observe_issue.return_value
        self.observe_issue.side_effect = (issue, replace(issue, claim_disposition="pending"))
        with self.assertRaises(Hold):
            self.run_action()
        self.notify.assert_not_called()
        self.grant_factory.assert_not_called()

    def test_missing_pin_and_non_control_uid_cannot_prepare_or_issue(self):
        self.read_pin.return_value = None
        with self.assertRaises(Hold):
            self.run_action()
        with self.assertRaises(Hold):
            self.run_action(status=1000)
        self.read_native.assert_not_called()
        self.grant_factory.assert_not_called()


    def test_read_only_original_rechecks_exact_existing_grant_and_workspace(self):
        observe = self.bind(observe_only=True)
        with patch(_MOD + ".os.geteuid", return_value=983), patch(_MOD + "._notify") as notify:
            admission = observe(self.hint, self.approved)
        notify.assert_not_called()
        self.grant__call__.assert_not_called()
        self.grantobserve_retained.assert_called_once_with(request_id=self.approved.grant.request_id,
            expected_grant_sha256=self.grant_result["grant_sha256"])
        self.assertEqual(admission.workspace_directory, (1, 123))
        self.assertEqual(admission.approved_paths, self.approved.approved_paths)
        self.assertEqual(admission.assignment.expected_grant_sha256, self.grant_result["grant_sha256"])

    def test_read_only_original_leaves_absence_untouched(self):
        observe = self.bind(observe_only=True)
        self.read_native.return_value = WorkspaceAbsent(self.hint, self.checkout.approved_workspace_sha256)
        with patch(_MOD + ".os.geteuid", return_value=983), patch(_MOD + "._notify") as notify:
            with self.assertRaises(Hold):
                observe(self.hint, self.approved)
        notify.assert_not_called()
        self.grant_factory.assert_not_called()
        self.grant__call__.assert_not_called()

    def test_read_only_original_refuses_mismatched_plan_and_missing_grant(self):
        observe = self.bind(observe_only=True)
        with patch(_MOD + ".os.geteuid", return_value=983), patch(_MOD + "._notify") as notify:
            with self.assertRaises(Hold):
                observe(self.hint, replace(self.approved, approved_paths=("other.py",)))
            self.read_native.assert_not_called()
            self.grantobserve_retained.return_value = None
            with self.assertRaises(Hold):
                observe(self.hint, self.approved)
        notify.assert_not_called()
        self.grant__call__.assert_not_called()
