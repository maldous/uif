from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_admission_evidence import (
    CurrentOrdinaryIssue, CurrentOrdinarySource, OrdinaryAdmissionEvidence,
)
from uif.stokowski_cloudflare.ordinary_standing_intake import (
    StandingAdmissionInputs, StandingIntakeRule, bind_standing_intake,
    bind_standing_intake_reader, render_standing_admission, standing_record,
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

    def test_release_reconciles_the_same_original_from_its_bound_predecessor(self):
        if os.geteuid() == 0:
            self.skipTest('standing originals have a non-root Control owner')
        with TemporaryDirectory() as directory:
            installation = self.rule.installation_sha256
            project = self.rule.project
            initial_release = self.rule.roster_sha256
            inputs = self.inputs
            ports = dict(projects=(project,), workspace_roots={project: self.rule.workspace_root},
                         installation_sha256=installation, coordinator_epoch=inputs.issue.coordinator_epoch,
                         worker_session=inputs.grant.worker_session, journal_root=Path(directory),
                         control_uid=os.geteuid())
            lookup, prepare = bind_standing_intake(**ports, release_sha256=initial_release,
                select_source=lambda _: inputs.source, observe_candidate=lambda *_: inputs.issue,
                clock=lambda: 100)
            self.assertIsNone(lookup(self.hint))
            retained = prepare(self.hint)
            self.assertEqual(lookup(self.hint), retained)

            moved = bind_standing_intake_reader(**ports, release_sha256='d' * 64,
                                                 retained_release_sha256=initial_release)
            self.assertEqual(moved(self.hint), retained)
            unbound = bind_standing_intake_reader(**ports, release_sha256='d' * 64)
            with self.assertRaisesRegex(Hold, 'standing_intake_journal'):
                unbound(self.hint)

    def test_batched_candidates_share_local_source_and_preserve_per_item_hold(self):
        if os.geteuid() == 0:
            self.skipTest('standing originals have a non-root Control owner')
        held = OrdinaryAdmissionCandidate(self.hint.project,
            '00000000-0000-4000-8000-000000000100', 'e' * 64)
        calls, selected = [], []
        with TemporaryDirectory() as directory:
            _, prepare = bind_standing_intake(
                projects=(self.hint.project,), workspace_roots={self.hint.project: self.rule.workspace_root},
                installation_sha256=self.rule.installation_sha256, release_sha256=self.rule.roster_sha256,
                coordinator_epoch=self.inputs.issue.coordinator_epoch,
                worker_session=self.inputs.grant.worker_session, journal_root=Path(directory),
                control_uid=os.geteuid(), clock=lambda: 100,
                select_source=lambda project: selected.append(project) or self.inputs.source,
                observe_candidate=lambda *_: self.inputs.issue,
                observe_candidates=lambda items: calls.append(items) or (self.inputs.issue, None))
            prepared = prepare.candidates((self.hint, held))
        self.assertIsNotNone(prepared[0])
        self.assertIsNone(prepared[1])
        self.assertEqual(selected, [self.hint.project])
        self.assertEqual(calls, [((self.hint, self.inputs.source.source),
                                  (held, self.inputs.source.source))])
