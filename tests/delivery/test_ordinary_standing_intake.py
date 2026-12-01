from dataclasses import replace
from pathlib import Path
import unittest

from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_admission_evidence import (
    CurrentOrdinaryIssue, CurrentOrdinarySource, OrdinaryAdmissionEvidence,
)
from uif.stokowski_cloudflare.ordinary_standing_intake import (
    StandingAdmissionInputs, StandingIntakeRule, render_standing_admission, standing_record,
)
from tests.delivery.test_ordinary_admission_evidence import OrdinaryAdmissionEvidenceTest


class OrdinaryStandingIntakeTest(unittest.TestCase):
    def setUp(self):
        f = OrdinaryAdmissionEvidenceTest(); f.setUp(); self.f = f
        plan, grant = f.approved.plan, f.approved.grant
        self.hint = OrdinaryAdmissionCandidate(plan.project, plan.attempt.scope.key.issue_id,
                                               plan.attempt.scope_sha256)
        self.rule = StandingIntakeRule(plan.project, Path('/protected/workspaces'), '9' * 64,
                                      grant.valid_until, '8' * 64)
        self.inputs = StandingAdmissionInputs(
            CurrentOrdinaryIssue(plan.project, grant.scope, plan.issue_identifier,
                                 plan.attempt.scope_sha256, True, 'claim_absent',
                                 plan.attempt.expected_coordinator_epoch, '9' * 64),
            f.source,
            plan.attempt, grant, grant.reconstruction_sha256, f.approved.approved_workspace_sha256)

    def test_renders_no_write_investigation_candidate(self):
        admission = render_standing_admission(hint=self.hint, rule=self.rule, inputs=self.inputs)
        self.assertEqual(admission.plan.stage, 'investigate')
        self.assertEqual(admission.plan.read_paths, ())
        self.assertEqual(admission.workspace_root, self.rule.workspace_root)
        self.assertEqual(admission.grant.body()['grant']['allow_comments'], False)
        self.assertEqual(admission.grant.body()['grant']['allow_uploads'], False)
        self.assertEqual(standing_record(admission=admission, rule=self.rule),
                         standing_record(admission=admission, rule=self.rule))
        evidence = OrdinaryAdmissionEvidence(authorization=lambda _: admission,
            observe_issue=lambda _: self.inputs.issue, observe_source=lambda _: self.inputs.source,
            observe_workspace=lambda _: None)
        workspace = evidence.workspace(self.hint)
        self.assertEqual(workspace.approved_workspace_sha256, admission.approved_workspace_sha256)

    def test_rejects_claim_or_expired_rule(self):
        claimed = replace(self.inputs, issue=replace(self.inputs.issue, claim_disposition='claimed'))
        with self.assertRaisesRegex(Exception, 'standing_intake_current_facts'):
            render_standing_admission(hint=self.hint, rule=self.rule, inputs=claimed)
        expired = replace(self.rule, maximum_valid_until=self.inputs.grant.valid_until - 1)
        with self.assertRaisesRegex(Exception, 'standing_intake_current_facts'):
            render_standing_admission(hint=self.hint, rule=expired, inputs=self.inputs)
