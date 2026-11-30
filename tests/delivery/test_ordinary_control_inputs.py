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
