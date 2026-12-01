from dataclasses import replace
from unittest.mock import Mock, patch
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


    def test_enrolled_receiver_joins_policy_and_retained_workspace_before_publishing(self):
        from uif.stokowski_cloudflare import ordinary_owner_runtime as runtime
        prepare = Mock()
        options = dict(evidence=self.evidence, observe_native=self.native,
            read_policy_approval=self.policy, prepare_workspace=prepare,
            release_binding_sha256='3'*64, native_uid=1000,
            root=self.case.fixture.journal,
            workspace_roots={self.case.hint.project: self.case.ports['authorization'].return_value.workspace_root},
            workspace_uid=1000, identity=Mock(), transport=Mock(), control_identity=Mock(),
            installation_sha256='5'*64)
        with patch.object(runtime, 'owner_ingress', side_effect=lambda **kw:kw['receive']), \
             patch.object(runtime, 'mount_provisioning_intake') as publish:
            receive = runtime.bind_enrolled_reconciling_admission(**options)
            approval = self.policy.return_value
            self.policy.return_value = None
            with self.assertRaisesRegex(Hold, 'workspace_unresolved'):
                receive(self.case.hint)
            publish.assert_not_called()
            self.policy.return_value = approval
            self.assertIs(receive(self.case.hint), publish.return_value.return_value)
            checked = publish.call_args.kwargs['resolve_reviewed'](self.case.hint)
            self.assertEqual(checked.verified()[1], self.case.fixture.observed)
            prepare.assert_not_called()


class ControlWorkspaceDecisionTest(WorkspaceApprovalTest):
    def setUp(self):
        super().setUp()
        import os
        from uif.stokowski_cloudflare.ordinary_workspace_approval import bind_control_workspace_decision
        from uif.stokowski_cloudflare.remote_authority import AccessTransport

        self.root = self.case.fixture.journal / 'placement'
        self.root.mkdir(mode=0o700)
        self.transport = AccessTransport('https://authority.example.com', '/private/never-read')
        self.transport.request = Mock(side_effect=self.case.fixture.request)
        self.arguments = dict(resolve_authorized_plan=self.evidence.authorized_plan,
            observe_native=self.native, root=self.root, control_identity=self.case.fixture.control,
            native_uid=os.geteuid() + 1, control_uid=os.geteuid(),
            installation_sha256=self.case.fixture.realm, transport=self.transport)
        self.bind = bind_control_workspace_decision
        self.decide = self.bind(**self.arguments)

    def test_retains_exact_decision_through_restart_without_grant(self):
        approved = self.decide(self.case.hint, self.input)
        self.assertEqual(approved, self.case.receipt)
        files = list(self.root.glob('*.placement-decision'))
        self.assertEqual(len(files), 1)
        before = files[0].read_bytes()
        self.assertEqual(self.bind(**self.arguments)(self.case.hint, self.input), approved)
        self.assertEqual(files[0].read_bytes(), before)
        self.assertEqual(self.case.fixture.calls, ['/v1/status', '/v1/status'])
        changed = {**self.native.return_value['workspace'], 'inode': 88}
        self.native.return_value = {'workspace': changed, 'workspace_receipt_sha256': digest(changed)}
        with self.assertRaises(Hold):
            self.decide(self.case.hint, self.input)
        self.assertEqual(files[0].read_bytes(), before)

    def test_no_decision_on_missing_policy_identity_or_native_evidence(self):
        self.case.ports['authorization'].return_value = None
        with self.assertRaises(Hold):
            self.decide(self.case.hint, self.input)
        self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaises(Hold):
            self.bind(**{**self.arguments, 'native_uid': self.arguments['control_uid']})

    def test_wrong_live_control_cannot_mint_decision(self):
        self.transport.request.side_effect = None
        self.transport.request.return_value = {'role': 'native'}
        with self.assertRaises(Hold):
            self.decide(self.case.hint, self.input)
        self.assertEqual(list(self.root.iterdir()), [])
