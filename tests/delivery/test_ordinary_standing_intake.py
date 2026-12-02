from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_admission_evidence import (
    CurrentOrdinaryIssue, CurrentOrdinarySource, OrdinaryAdmissionEvidence,
)
from uif.stokowski_cloudflare.ordinary_standing_intake import (
    StandingAdmissionInputs, StandingIntakeRule, _key, bind_standing_intake,
    bind_standing_intake_reader, render_standing_admission, standing_record,
)
from uif.stokowski_cloudflare.ordinary_standing_withdrawal import (
    SCHEMA as WITHDRAWAL_SCHEMA, StandingPregrantWithdrawal,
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

    def withdrawal(self, old, raw):
        return StandingPregrantWithdrawal(
            schema=WITHDRAWAL_SCHEMA, project=self.hint.project, issue_id=self.hint.issue_id,
            scope_sha256=self.hint.scope_sha256, installation_sha256=self.rule.installation_sha256,
            standing_sha256=sha256(raw).hexdigest(), standing_release_sha256=self.rule.roster_sha256,
            source_head=old.plan.attempt.source.head, grant_request_id=old.grant.request_id,
            grant_body_sha256=digest(old.grant.body()), absence_operation_id='absence-original',
            absence_receipt_sha256='7' * 64)

    def ports(self, root):
        return dict(projects=(self.hint.project,), workspace_roots={self.hint.project: self.rule.workspace_root},
            installation_sha256=self.rule.installation_sha256, coordinator_epoch=self.inputs.issue.coordinator_epoch,
            worker_session=self.inputs.grant.worker_session, journal_root=root, control_uid=os.geteuid())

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

    def test_withdrawal_retains_immutable_prior_and_uses_successor_key(self):
        if os.geteuid() == 0:
            self.skipTest('standing originals have a non-root Control owner')
        with TemporaryDirectory() as directory:
            root = Path(directory)
            _, initial = bind_standing_intake(**self.ports(root), release_sha256=self.rule.roster_sha256,
                select_source=lambda _: self.inputs.source, observe_candidate=lambda *_: self.inputs.issue,
                clock=lambda: 100)
            old = initial(self.hint)
            old_path = root / (_key(self.hint, self.rule.installation_sha256) + '.standing-admission')
            old_envelope = old_path.read_bytes()
            raw = wire(decode(old_envelope)['record'])
            withdrawal = self.withdrawal(old, raw)
            pin = replace(self.inputs.source.source, head='f' * 40, base='f' * 40, tree='e' * 40)
            fresh = replace(self.inputs.source, source=pin, current_develop=pin.base)
            lookup, prepare = bind_standing_intake(**self.ports(root), release_sha256='d' * 64,
                withdrawals={(self.hint.project, self.hint.issue_id): withdrawal},
                decision_root=root,
                select_source=lambda _: fresh, observe_candidate=lambda *_: self.inputs.issue, clock=lambda: 200)
            writer_lookup = bind_standing_intake_reader(**self.ports(root), release_sha256='d' * 64,
                withdrawals={(self.hint.project, self.hint.issue_id): withdrawal})
            self.assertIsNone(lookup(self.hint))
            self.assertIsNone(writer_lookup(self.hint))
            successor = prepare(self.hint)
            self.assertEqual(lookup(self.hint), successor)
            self.assertEqual(writer_lookup(self.hint), successor)
            self.assertNotEqual(successor.grant, old.grant)
            self.assertNotEqual(successor.plan.attempt.attempts, old.plan.attempt.attempts)
            self.assertEqual(old_path.read_bytes(), old_envelope)

    def test_withdrawal_refuses_reused_source_and_old_writer_or_placement_effect(self):
        if os.geteuid() == 0:
            self.skipTest('standing originals have a non-root Control owner')
        for effect in ('writer', 'placement'):
            with self.subTest(effect=effect), TemporaryDirectory() as directory:
                root = Path(directory)
                _, initial = bind_standing_intake(**self.ports(root), release_sha256=self.rule.roster_sha256,
                    select_source=lambda _: self.inputs.source, observe_candidate=lambda *_: self.inputs.issue,
                    clock=lambda: 100)
                old = initial(self.hint)
                raw = wire(decode((root / (_key(self.hint, self.rule.installation_sha256)
                    + '.standing-admission')).read_bytes())['record'])
                withdrawal = self.withdrawal(old, raw)
                decisions = root / 'decisions'
                decisions.mkdir()
                _, reused = bind_standing_intake(**self.ports(root), release_sha256='d' * 64,
                    withdrawals={(self.hint.project, self.hint.issue_id): withdrawal},
                    decision_root=decisions,
                    select_source=lambda _: self.inputs.source, observe_candidate=lambda *_: self.inputs.issue,
                    clock=lambda: 200)
                with self.assertRaisesRegex(Hold, 'standing_intake_withdrawal_source_reused'):
                    reused(self.hint)
                writer_key = digest({'scope': asdict(old.plan.attempt.scope), 'attempt': old.grant.attempt_id})
                effect_path = (root / writer_key if effect == 'writer'
                               else decisions / (writer_key + '.placement-decision'))
                effect_path.mkdir() if effect == 'writer' else effect_path.write_bytes(b'old')
                pin = replace(self.inputs.source.source, head='f' * 40, base='f' * 40, tree='e' * 40)
                fresh = replace(self.inputs.source, source=pin, current_develop=pin.base)
                _, blocked = bind_standing_intake(**self.ports(root), release_sha256='d' * 64,
                    withdrawals={(self.hint.project, self.hint.issue_id): withdrawal},
                    decision_root=decisions,
                    select_source=lambda _: fresh, observe_candidate=lambda *_: self.inputs.issue,
                    clock=lambda: 200)
                with self.assertRaisesRegex(Hold, 'standing_intake_withdrawal_writer_effect'):
                    blocked(self.hint)
