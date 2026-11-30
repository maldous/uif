"""Owner feedback joins exact native evidence to the existing Control writer."""
from dataclasses import asdict, replace
import unittest
from unittest.mock import Mock

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_admission_evidence import OrdinaryAdmissionEvidence
from uif.stokowski_cloudflare.ordinary_admission_reconcile import WorkspaceAbsent, reconcile_ordinary_admission
import test_ordinary_admission_evidence as evidence_fixture


class OrdinaryAdmissionReconcileTest(unittest.TestCase):
    def setUp(self):
        self.fx = fx = evidence_fixture.OrdinaryAdmissionEvidenceTest()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        self.evidence = OrdinaryAdmissionEvidence(**fx.ports)
        self.absent = WorkspaceAbsent(fx.hint, fx.approved.approved_workspace_sha256)
        self.results = {}
        self.prepare = Mock(side_effect=self._prepare)
        self.publish = Mock(side_effect=lambda hint, reviewed: fx.fixture.writer(
            reviewed.plan, reviewed.grant, reviewed.verified()[1]))

    def _prepare(self, hint, workspace):
        self.results[hint] = self.fx.receipt

    def invoke(self, *, observe=None):
        fx = self.fx

        def verify_provisioning(hint, receipt):
            real_evidence = OrdinaryAdmissionEvidence(**{**fx.ports, 'observe_workspace': lambda _:receipt})
            return real_evidence.provisioning(hint)

        return reconcile_ordinary_admission(fx.hint, verify_workspace=self.evidence.workspace,
            observe_workspace=observe or (lambda hint, _:self.results.get(hint, self.absent)),
            prepare_workspace=self.prepare, resolve_provisioning=verify_provisioning,
            publish_provisioning=self.publish)

    def test_one_fresh_hint_and_restart_reach_same_durable_assignment(self):
        original = self.invoke()
        self.assertTrue(original['created'])
        self.assertEqual(self.invoke(), {**original, 'created':False})
        self.prepare.assert_called_once()
        self.assertEqual(self.fx.fixture.calls.count('/v1/grant'), 1)

    def test_lost_ack_recovers_only_same_retained_receipt(self):
        def lost(hint, workspace):
            self._prepare(hint, workspace)
            raise TimeoutError()

        self.prepare.side_effect = lost
        self.assertTrue(self.invoke()['created'])
        self.prepare.assert_called_once()
        self.assertEqual(self.fx.fixture.calls.count('/v1/grant'), 1)

    def test_unknown_does_not_prepare_or_publish_or_poison_disjoint_work(self):
        with self.assertRaisesRegex(Hold, 'workspace_unresolved'):
            self.invoke(observe=lambda *_:None)
        self.prepare.assert_not_called()
        self.publish.assert_not_called()
        # A second independently keyed invocation uses no shared coordinator state.
        other = OrdinaryAdmissionReconcileTest()
        self.addCleanup(other.doCleanups)
        other.setUp()
        # Keep the workspace/path fixture but put the other work under a
        # different Linear original and matching protected evidence.
        fx = other.fx
        native = fx.approved.plan.attempt
        scope = replace(native.scope, key=replace(native.scope.key, issue_id=
            '00000000-0000-0000-0000-000000000004'))
        plan = replace(fx.approved.plan, attempt=replace(native, scope=scope))
        grant = replace(fx.approved.grant, scope=scope)
        fx.fixture.original = grant
        fx.hint = replace(fx.hint, issue_id=scope.key.issue_id)
        preimage = self.evidence.workspace(self.fx.hint).preimage()
        workspace_sha = digest({**preimage, 'plan':asdict(plan)})
        fx.ports['authorization'].return_value = replace(fx.approved, plan=plan, grant=grant,
                                                         approved_workspace_sha256=workspace_sha)
        fx.ports['observe_issue'].return_value = replace(fx.issue, scope=scope)
        fx.receipt = replace(fx.receipt, plan=plan, approved_provisioning_sha256=digest(
            {'plan':asdict(plan), 'grant':grant.body(), 'workspace':fx.fixture.observed}))
        other.absent = WorkspaceAbsent(fx.hint, workspace_sha)
        self.assertTrue(other.invoke()['created'])

    def test_wrong_absence_and_wrong_receipt_do_not_mutate(self):
        with self.assertRaisesRegex(Hold, 'absence_changed'):
            self.invoke(observe=lambda *_:replace(self.absent, approved_workspace_sha256='f'*64))
        with self.assertRaisesRegex(Hold, 'workspace_unresolved'):
            self.invoke(observe=lambda *_:replace(self.fx.receipt,
                plan=replace(self.fx.receipt.plan, issue_identifier='UIF-9000')))
        self.prepare.assert_not_called()
        self.publish.assert_not_called()

    def test_uncertain_prep_and_no_receipt_does_not_retry(self):
        self.prepare.side_effect = TimeoutError
        reader = Mock(side_effect=[self.absent, None])
        with self.assertRaisesRegex(Hold, 'workspace_unresolved'):
            self.invoke(observe=reader)
        self.prepare.assert_called_once()
        self.assertEqual(reader.call_count, 2)
        self.publish.assert_not_called()
