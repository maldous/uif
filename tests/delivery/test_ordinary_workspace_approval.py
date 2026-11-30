from dataclasses import replace
from unittest.mock import Mock
import unittest

import test_ordinary_admission_evidence as fixture
from uif.handoff_store import Hold, decode, digest
from uif.stokowski_cloudflare.ordinary_admission_evidence import OrdinaryAdmissionEvidence
from uif.stokowski_cloudflare.ordinary_admission_reconcile import WorkspaceAbsent
from uif.stokowski_cloudflare.ordinary_workspace_approval import (
    ApprovedPlacedWorkspace, bind_workspace_approval,
)


class WorkspaceApprovalTest(unittest.TestCase):
    def setUp(self):
        self.case = fixture.OrdinaryAdmissionEvidenceTest()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.evidence = OrdinaryAdmissionEvidence(**self.case.ports)
        self.input = self.evidence.workspace(self.case.hint)
        receipt = self.case.receipt
        self.native = Mock(return_value={'workspace': decode(receipt.workspace),
                                        'workspace_receipt_sha256': receipt.workspace_receipt_sha256})
        self.policy = Mock(return_value=ApprovedPlacedWorkspace(receipt.workspace_receipt_sha256,
                                                                receipt.approved_provisioning_sha256))
        self.observe = bind_workspace_approval(resolve_authorized_plan=self.case.ports['authorization'],
                                               observe_native=self.native, read_policy_approval=self.policy)

    def test_exact_post_placement_approval_consumed_by_existing_resolver(self):
        observed = self.observe(self.case.hint, self.input)
        self.assertEqual(observed, self.case.receipt)
        self.assertEqual(self.evidence.provisioning_from_observation(self.case.hint, observed).verified()[1],
                         self.case.fixture.observed)
        self.assertEqual(self.case.fixture.calls, [])

    def test_missing_either_side_does_not_manufacture_approval(self):
        native = self.native.return_value
        self.native.return_value = None
        self.assertIsNone(self.observe(self.case.hint, self.input))
        self.policy.assert_not_called()
        self.native.return_value = native
        self.policy.return_value = None
        self.assertIsNone(self.observe(self.case.hint, self.input))

    def test_novel_only_if_exact_owner_absence(self):
        absence = WorkspaceAbsent(self.case.hint, self.input.approved_workspace_sha256)
        self.native.return_value = absence
        self.assertEqual(self.observe(self.case.hint, self.input), absence)
        self.policy.assert_not_called()
        self.native.return_value = replace(absence, approved_workspace_sha256='9'*64)
        with self.assertRaises(Hold):
            self.observe(self.case.hint, self.input)

    def test_changed_inode_with_valid_native_digest_requires_new_exact_policy_evidence(self):
        new = dict(self.native.return_value['workspace'], inode=37)
        self.native.return_value = {'workspace': new, 'workspace_receipt_sha256': digest(new)}
        with self.assertRaises(Hold):
            self.observe(self.case.hint, self.input)
        self.policy.return_value = replace(self.policy.return_value, workspace_receipt_sha256=digest(new))
        with self.assertRaises(Hold):
            self.observe(self.case.hint, self.input)
