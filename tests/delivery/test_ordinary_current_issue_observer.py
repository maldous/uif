"""Standing admission joins exact native scope to current authority evidence."""

from dataclasses import replace
import unittest
from unittest.mock import Mock

import test_ordinary_admission_evidence as evidence_fixture
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_admission_evidence import OrdinaryAdmissionEvidence


class OrdinaryCurrentIssueObserverTest(unittest.TestCase):
    def setUp(self):
        f = evidence_fixture.OrdinaryAdmissionEvidenceTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.f = f
        self.authority = Mock(return_value=f.issue)
        self.native = Mock(return_value={'issue_id': f.hint.issue_id,
                                         'identifier': f.issue.issue_identifier,
                                         'scope_sha256': f.hint.scope_sha256})
        self.adapter = OrdinaryAdmissionEvidence.from_owner_observations(
            authorization=lambda _: f.approved, observe_native_scope=self.native,
            observe_authority_issue=self.authority, observe_source=lambda _: f.source,
            observe_workspace=lambda _: f.receipt)

    def test_resolves_provisioning_only_after_both_observations(self):
        result = self.adapter.provisioning(self.f.hint)
        self.assertEqual(result.grant, self.f.approved.grant)
        self.native.assert_called_once_with(self.f.hint)
        self.authority.assert_called_once_with(self.f.hint)

    def test_paired_composition_passes_the_exact_prior_native_issue(self):
        adapter = OrdinaryAdmissionEvidence.from_owner_observations(
            authorization=lambda _: self.f.approved, observe_native_scope=self.native,
            observe_authority_issue=self.authority, observe_source=lambda _: self.f.source,
            observe_workspace=lambda _: self.f.receipt, coalesce_native_scope=True)
        self.assertEqual(adapter.workspace(self.f.hint).plan, self.f.approved.plan)
        self.native.assert_called_once_with(self.f.hint, self.f.issue)

    def test_native_digest_mismatch_holds(self):
        self.native.return_value['scope_sha256'] = 'f' * 64
        with self.assertRaisesRegex(Hold, 'ordinary_current_issue_native_mismatch'):
            self.adapter.workspace(self.f.hint)

    def test_wrong_installation_and_occupied_claim_hold(self):
        for issue in (replace(self.f.issue, claim_disposition='claim_present'),
                      replace(self.f.issue, installation_sha256='f' * 64)):
            with self.subTest(issue=issue):
                self.authority.return_value = issue
                with self.assertRaisesRegex(Hold, 'ordinary_admission_evidence_issue_unresolved'):
                    self.adapter.workspace(self.f.hint)

    def test_foreign_authority_project_does_not_read_native(self):
        self.authority.return_value = replace(self.f.issue, project='other')
        with self.assertRaisesRegex(Hold, 'ordinary_current_issue_authority_mismatch'):
            self.adapter.workspace(self.f.hint)
        self.native.assert_not_called()
