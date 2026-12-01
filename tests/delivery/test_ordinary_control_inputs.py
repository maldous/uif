from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock, patch
import unittest

import test_ordinary_admission_evidence as fixture
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.ordinary_admission_reconcile import WorkspaceAbsent
from uif.stokowski_cloudflare.ordinary_control_inputs import bind_approved_policy_reader, bind_control_inputs


class OrdinaryControlInputsTest(unittest.TestCase):
    def setUp(self):
        self.case = fixture.OrdinaryAdmissionEvidenceTest()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        expected = self.case.approved
        self.record = {'schema': 'uif.ordinary-approved-plans/1',
                       'installation_sha256': expected.installation_sha256,
                       'entries': [decode(wire({**asdict(expected), 'workspace_root': str(expected.workspace_root)}))]}
        self.policy = Mock(return_value=self.record)
        p = patch('uif.stokowski_cloudflare.ordinary_control_inputs.protected_record', self.policy)
        p.start()
        self.addCleanup(p.stop)
        self.kwargs = {'policy_path': Path('/protected/approved.json'), 'policy_sha256': digest(self.record),
                       'installation_sha256': expected.installation_sha256}

    def test_only_exact_pinned_policy_supplies_plan(self):
        read = bind_approved_policy_reader(**self.kwargs)
        self.assertEqual(read(self.case.hint), self.case.approved)
        self.policy.assert_called_once_with(self.kwargs['policy_path'])
        self.assertIsNone(read(replace(self.case.hint, project='Other')))
        with self.assertRaises(Hold):
            read(replace(self.case.hint, scope_sha256='9'*64))
        self.policy.return_value = {**self.record, 'entries': []}
        with self.assertRaises(Hold):
            read(self.case.hint)

    def test_pinned_but_duplicate_policy_rows_are_not_normalized(self):
        self.record['entries'] *= 2
        read = bind_approved_policy_reader(**{**self.kwargs, 'policy_sha256': digest(self.record)})
        with self.assertRaises(Hold):
            read(self.case.hint)

    def test_installed_native_read_preserves_typed_absence_and_rejects_changed_receipt(self):
        native = Mock()
        e, observe = bind_control_inputs(**self.kwargs, observe_native=native,
            observe_native_scope=lambda h: {'issue_id': h.issue_id,
                'identifier': self.case.issue.issue_identifier, 'scope_sha256': h.scope_sha256},
            observe_authority_issue=self.case.ports['observe_issue'],
            observe_source=self.case.ports['observe_source'])
        h = self.case.hint
        w = e.workspace(h)
        absent = WorkspaceAbsent(h, w.approved_workspace_sha256)
        native.return_value = absent
        self.assertEqual(observe(h, w), absent)
        native.assert_called_once_with(h, w)
        native.return_value = None
        self.assertIsNone(observe(h, w))
        native.return_value = {'workspace': decode(self.case.receipt.workspace),
                               'workspace_receipt_sha256': self.case.receipt.workspace_receipt_sha256}
        self.assertEqual(observe(h, w), native.return_value)
        native.return_value['workspace']['inode'] = 42
        with self.assertRaises(Hold):
            observe(h, w)


class RefreshingPolicyTest(OrdinaryControlInputsTest):
    def setUp(self):
        super().setUp()
        from uif.stokowski_cloudflare.ordinary_control_inputs import ApprovedPolicyHead, bind_refreshing_policy_reader

        self.baseline = ApprovedPolicyHead(self.kwargs['installation_sha256'], 1, self.kwargs['policy_sha256'])
        self.head = Mock(return_value=self.baseline)
        self.bind_refresh = bind_refreshing_policy_reader
        self.inputs = dict(policy_path=self.kwargs['policy_path'], baseline=self.baseline,
                           projects=(self.case.hint.project,), observe_approved_head=self.head)
        self.read = self.bind_refresh(**self.inputs)

    def test_refresh_revokes_and_never_reuses_old_head(self):
        self.assertEqual(self.read(self.case.hint), self.case.approved)
        old_record = self.policy.return_value
        self.policy.return_value = {**old_record, 'entries': []}
        current = replace(self.baseline, generation=2, policy_sha256=digest(self.policy.return_value))
        self.head.return_value = current
        self.assertIsNone(self.read(self.case.hint))
        self.head.return_value = self.baseline
        self.policy.return_value = old_record
        with self.assertRaisesRegex(Hold, 'head_unverified'):
            self.read(self.case.hint)
        # A restarted reader must obtain the durable authenticated current
        # head, or use a new independently pinned minimum rather than gen 1.
        restart = self.bind_refresh(**{**self.inputs, 'baseline': current})
        with self.assertRaisesRegex(Hold, 'head_unverified'):
            restart(self.case.hint)

    def test_head_drift_holds_and_out_of_scope_does_not_read(self):
        successor = replace(self.baseline, generation=2, policy_sha256='3' * 64)
        self.head.side_effect = [self.baseline, successor]
        self.assertIsNone(self.read(replace(self.case.hint, project='Other')))
        self.head.assert_not_called()
        with self.assertRaisesRegex(Hold, 'head_changed'):
            self.read(self.case.hint)

    def test_new_head_with_old_file_holds_without_fallback(self):
        self.head.return_value = replace(self.baseline, generation=2, policy_sha256='9' * 64)
        with self.assertRaisesRegex(Hold, 'envelope_changed'):
            self.read(self.case.hint)
        self.head.return_value = self.baseline
        with self.assertRaisesRegex(Hold, 'head_unverified'):
            self.read(self.case.hint)
