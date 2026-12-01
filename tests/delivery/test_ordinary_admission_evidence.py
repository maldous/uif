"""Owner-evidence joins; synthetic approved inputs, no production writes."""

from dataclasses import asdict, replace
import unittest
from unittest.mock import Mock

import test_ordinary_provisioning as provisioning_fixture
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_admission_evidence import (
    ApprovedOrdinaryAdmission, AuthenticatedOrdinaryWorkspace, CurrentOrdinaryIssue,
    CurrentOrdinarySource, OrdinaryAdmissionEvidence,
)
from uif.stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace


class OrdinaryAdmissionEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.fixture = x = provisioning_fixture.OrdinaryProvisioningTest()
        self.addCleanup(x.doCleanups)
        x.setUp()
        grant, plan = x.original, x.plan
        self.hint = OrdinaryAdmissionCandidate(plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256)
        self.source = CurrentOrdinarySource(grant.source, grant.source.base, x.workspace / 'bundle', '1'*64)
        preimage = ReviewedOrdinaryWorkspace(plan, self.source.bundle, self.source.bundle_sha256, '0'*64).preimage()
        self.approved = ApprovedOrdinaryAdmission(plan, grant, x.workspace, digest(preimage), x.realm)
        self.issue = CurrentOrdinaryIssue(plan.project, grant.scope, plan.issue_identifier,
            plan.attempt.scope_sha256, True, 'claim_absent', plan.attempt.expected_coordinator_epoch, x.realm)
        self.receipt = AuthenticatedOrdinaryWorkspace(plan, grant.worker_session, x.realm, wire(x.observed),
            digest(x.observed), digest({'plan':asdict(plan), 'grant':grant.body(), 'workspace':x.observed}))
        self.ports = dict(authorization=Mock(return_value=self.approved),
                         observe_issue=Mock(return_value=self.issue),
                         observe_source=Mock(return_value=self.source),
                         observe_workspace=Mock(return_value=self.receipt))

    def test_exact_independent_inputs_feed_existing_provisioner_and_recover(self):
        x = self.fixture
        original = OrdinaryAdmissionEvidence(**self.ports)
        workspace = original.workspace(self.hint)
        self.assertEqual(workspace.plan, x.plan)
        self.assertEqual(workspace.bundle_sha256, self.source.bundle_sha256)
        self.ports['observe_workspace'].assert_not_called()
        initial = original.provisioning(self.hint)
        self.assertEqual(initial.verified()[1], x.observed)
        first = x.writer(initial.plan, initial.grant, initial.verified()[1])
        again = OrdinaryAdmissionEvidence(**self.ports).provisioning(self.hint)
        self.assertEqual(again, initial)
        self.assertEqual(x.writer(again.plan, again.grant, again.verified()[1]), {**first, 'created':False})
        self.assertEqual(x.calls.count('/v1/grant'), 1)

    def test_mounted_root_must_match_before_workspace_action(self):
        evidence = OrdinaryAdmissionEvidence(**self.ports)
        self.assertEqual(evidence.workspace_for_mount(self.hint, {'UIF': self.fixture.workspace}),
                         evidence.workspace(self.hint))
        with self.assertRaisesRegex(Hold, 'mounted_root_changed'):
            evidence.workspace_for_mount(self.hint, {'UIF': self.fixture.workspace / 'other'})
        self.ports['observe_workspace'].assert_not_called()
        self.assertEqual(self.fixture.calls, [])

    def test_explicit_authentic_native_receipt_still_rechecks_approval_and_scope(self):
        evidence = OrdinaryAdmissionEvidence(**self.ports)
        p = evidence.provisioning_from_observation(self.hint, self.receipt)
        self.assertEqual(p.verified()[1], self.fixture.observed)
        self.ports['observe_workspace'].assert_not_called()
        with self.assertRaisesRegex(Hold, 'workspace_original'):
            evidence.provisioning_from_observation(self.hint, replace(self.receipt,worker_session='foreign'))

    def test_hint_or_read_cannot_replace_approval(self):
        with self.assertRaisesRegex(Hold, 'authorization_changed'):
            OrdinaryAdmissionEvidence(**self.ports).workspace(replace(self.hint, scope_sha256='2'*64))
        self.ports['observe_issue'].assert_not_called()
        self.ports['authorization'].return_value = None
        with self.assertRaisesRegex(Hold, 'authorization_unresolved'):
            OrdinaryAdmissionEvidence(**self.ports).workspace(self.hint)
        self.assertEqual(self.fixture.calls, [])

    def test_wrong_scope_epoch_or_claim_stops_before_source_or_receipt(self):
        for change in (
            {'scope': replace(self.issue.scope, repository_id='other-repo')},
            {'scope_sha256':'2'*64}, {'claim_disposition':'claim_unknown'},
            {'claim_disposition':'owned'}, {'eligible':False},
            {'coordinator_epoch':3}, {'installation_sha256':'2'*64},
        ):
            with self.subTest(change=change):
                self.ports['observe_issue'].return_value = replace(self.issue, **change)
                with self.assertRaisesRegex(Hold, 'issue_unresolved'):
                    OrdinaryAdmissionEvidence(**self.ports).provisioning(self.hint)
        self.ports['observe_source'].assert_not_called()
        self.ports['observe_workspace'].assert_not_called()
        self.assertEqual(self.fixture.calls, [])

    def test_stale_source_wrong_tree_or_bundle_does_not_reach_workspace_reader(self):
        for change, reason in (
            ({'current_develop':'3'*40}, 'source_changed'),
            ({'source':replace(self.source.source, tree='3'*40)}, 'source_changed'),
            ({'bundle_sha256':'3'*64}, 'bundle_changed'),
        ):
            with self.subTest(change=change):
                self.ports['observe_source'].return_value = replace(self.source, **change)
                with self.assertRaisesRegex(Hold, reason):
                    OrdinaryAdmissionEvidence(**self.ports).provisioning(self.hint)
        self.ports['observe_workspace'].assert_not_called()
        self.assertEqual(self.fixture.calls, [])

    def test_receipt_identity_custody_and_independent_pin_all_required(self):
        other = dict(self.fixture.observed, path='/wrong/UIF-1')
        for change, reason in (
            ({'worker_session':'other'}, 'workspace_original'),
            ({'installation_sha256':'3'*64}, 'workspace_original'),
            ({'plan':replace(self.receipt.plan, issue_identifier='UIF-2')}, 'workspace_original'),
            ({'workspace': wire(other), 'workspace_receipt_sha256':digest(other)}, 'workspace_receipt'),
            ({'workspace_receipt_sha256':'3'*64}, 'workspace_receipt'),
            ({'approved_provisioning_sha256':'3'*64}, 'ordinary_provisioning_verified_inputs'),
        ):
            with self.subTest(change=change):
                self.ports['observe_workspace'].return_value = replace(self.receipt, **change)
                with self.assertRaisesRegex(Hold, reason):
                    OrdinaryAdmissionEvidence(**self.ports).provisioning(self.hint)
        self.assertEqual(self.fixture.calls, [])
