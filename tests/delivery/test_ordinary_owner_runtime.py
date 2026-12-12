from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_owner_runtime as runtime
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint


class OrdinaryOwnerRuntimeTest(unittest.TestCase):
    release = '4'*64
    target = {'unit': 'fixture.service', 'stage': 'pair-example'}
    admission = OwnerEndpoint(Path('/run/fixture/admission.sock'), 0)
    completion = OwnerEndpoint(Path('/run/fixture/completion.sock'), 1002)

    def _render(self):
        return runtime.render_native_client_member(**self.target, release_binding_sha256=self.release,
            admission=self.admission, completion=self.completion)

    def test_deterministic_client_member_only_binds_the_reviewed_unit_and_stage(self):
        raw = self._render()
        self.assertEqual(raw, self._render())
        members = {}
        exec(compile(raw, 'fixture-owner-member.py', 'exec'), members)
        build = members['build_ports']
        with patch('uif.stokowski_cloudflare.ordinary_owner_transport.native_owner_ports') as mount:
            # The generated execute/import result captures the factory, so rebuild it under the fixture.
            exec(compile(raw, 'fixture-owner-member.py', 'exec'), members)
            build = members['build_ports']
            with self.assertRaisesRegex(Hold, 'release_binding'):
                build(**{**self.target, 'stage': 'different-pair'})
            with self.assertRaisesRegex(Hold, 'release_binding'):
                build(**{**self.target, 'unit': 'foreign.service'})
            mount.assert_not_called()
            self.assertIs(build(**self.target), mount.return_value)
            mount.assert_called_once_with(admission=self.admission, completion=self.completion,
                                          release_sha256=self.release)

    def test_candidate_batch_is_opt_in_and_preserves_legacy_rendered_bytes(self):
        legacy = self._render()
        self.assertEqual(legacy, self._render())
        batch = runtime.render_native_client_member(**self.target, release_binding_sha256=self.release,
            admission=self.admission, completion=self.completion, candidate_batch=True)
        self.assertNotEqual(batch, legacy)
        members = {}
        with patch('uif.stokowski_cloudflare.ordinary_owner_transport.native_owner_ports') as mount:
            exec(compile(batch, 'fixture-owner-member.py', 'exec'), members)
            members['build_ports'](**self.target)
        self.assertTrue(mount.call_args.kwargs['candidate_batch'])
        with self.assertRaisesRegex(Hold, 'candidate_batch'):
            runtime.render_native_client_member(**self.target, release_binding_sha256=self.release,
                admission=self.admission, completion=self.completion, candidate_batch=1)

    def test_review_ingress_invokes_only_under_distinct_enrolled_uid(self):
        from uif.effect_authority import AuthorityIdentity
        from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
        reviewer = AuthorityIdentity('fixture', 'a'*64, 'b'*64, 'reviewer')
        custody = ReviewCustody(Path('/private/reviewer'), reviewer, 883, 1000)
        review = Mock()
        with patch.object(runtime, 'owner_ingress') as mount:
            runtime.bind_independent_review_ingress(release_binding_sha256=self.release,
                native_uid=1000, custody=custody, review=review)
        self.assertEqual(mount.call_args.kwargs['kind'], 'ordinary-independent-review')
        self.assertEqual(mount.call_args.kwargs['native_uid'], 1000)
        receive = mount.call_args.kwargs['receive']
        with patch.object(runtime.os, 'geteuid', return_value=1000), self.assertRaises(Hold):
            receive('fixture-signal')
        review.assert_not_called()
        with patch.object(runtime.os, 'geteuid', return_value=883):
            self.assertIsNone(receive('fixture-signal'))
        review.assert_called_once_with('fixture-signal')

    def test_reconciling_admission_exposes_batch_consume_only_when_configured(self):
        from uif.stokowski_cloudflare.ordinary_admission_evidence import OrdinaryAdmissionEvidence
        evidence = OrdinaryAdmissionEvidence(authorization=Mock(), observe_issue=Mock(),
            observe_source=Mock(), observe_workspace=Mock())
        args = dict(release_binding_sha256=self.release, native_uid=1000, evidence=evidence,
            observe_workspace=Mock(), prepare_workspace=Mock(), workspace_roots={'UIF':Path('/private/uif')},
            identity=Mock(), transport=Mock(), control_identity=Mock(), installation_sha256='5' * 64,
            publish_owner=Mock())
        with patch.object(runtime, 'owner_ingress') as ingress:
            runtime.bind_reconciling_admission(**args, prepare_candidates=lambda hints: (None,) * len(hints))
        consume = ingress.call_args.kwargs['batch_consume']
        hint = Mock()
        self.assertEqual(consume((hint,)), (None,))
        with patch.object(runtime, 'owner_ingress') as ingress:
            runtime.bind_reconciling_admission(**args)
        self.assertIsNone(ingress.call_args.kwargs['batch_consume'])

    def test_enrolled_writable_admission_does_not_reenter_legacy_provisioning(self):
        from dataclasses import replace
        from uif.stokowski_cloudflare.ordinary_admission_evidence import OrdinaryAdmissionEvidence
        from test_stokowski_scoped_author_launcher import ScopedAuthorLauncherTests

        fixture = ScopedAuthorLauncherTests()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        decision = fixture.author
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        hint = OrdinaryAdmissionCandidate(decision.project, decision.assignment.scope.key.issue_id,
                                 decision.assignment.scope_sha256)
        prepared = Mock(return_value=decision)
        evidence = OrdinaryAdmissionEvidence(authorization=Mock(), observe_issue=Mock(),
            observe_source=Mock(), observe_workspace=Mock())
        with patch.object(runtime, 'owner_ingress') as ingress, patch(
            'uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission'
        ) as legacy:
            runtime.bind_reconciling_admission(release_binding_sha256=self.release, native_uid=1000,
                evidence=evidence, observe_workspace=Mock(), prepare_workspace=Mock(),
                workspace_roots={decision.project: decision.workspace.parent},
                identity=Mock(), transport=Mock(), control_identity=Mock(),
                installation_sha256='5' * 64, publish_owner=Mock(), prepare_candidate=prepared)
            receive = ingress.call_args.kwargs['receive']
            self.assertIs(receive(hint), decision)
            prepared.return_value = replace(decision, issue_identifier='other')
            with self.assertRaisesRegex(Hold, 'ordinary_standing_writable_original_scope'):
                receive(hint)
            legacy.assert_not_called()
            prepared.return_value = None
            self.assertIs(receive(hint), legacy.return_value)
            legacy.assert_called_once()

    def test_commissioned_review_connects_authenticated_observer_not_native_ack(self):
        prefix = 'uif.stokowski_cloudflare.'
        received, observe = Mock(), Mock()
        from uif.effect_authority import AuthorityIdentity
        from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
        custody = ReviewCustody(Path('/private/reviewer'),
            AuthorityIdentity('fixture', 'a'*64, 'b'*64, 'reviewer'), 883, 1000)
        args = dict(release_binding_sha256=self.release, native_uid=1000, control_uid=0, custody=custody,
                    profile_sha256='b'*64, evaluator_uid=883, resolve_reserved=Mock(),
                    host_runner=Mock(), prepare_guarded=Mock(), resolve_current=Mock(),
                    stop=Mock(), resource_check=Mock())
        with patch(prefix+'ordinary_evaluator_receipts.bind_guarded_evaluator_receipts',
                   return_value=(received, observe)) as receipts, \
             patch(prefix+'ordinary_guarded_evaluator.bind_registered_guarded_review_worker') as worker, \
             patch.object(runtime, 'bind_independent_review_ingress') as ingress:
            with self.assertRaisesRegex(Hold, 'review_independence'):
                runtime.bind_commissioned_independent_review(**{**args, 'control_uid':883})
            receipts.assert_not_called()
            self.assertEqual(runtime.bind_commissioned_independent_review(**args),
                             (ingress.return_value, received))
            self.assertIs(worker.call_args.kwargs['observe_guarded'], observe)
            self.assertIs(ingress.call_args.kwargs['review'], worker.return_value)
            self.assertIs(receipts.call_args.kwargs['resolve_reserved'], args['resolve_reserved'])
            observe.assert_not_called()

    def test_protected_control_mount_uses_only_the_enrolled_native_peer(self):
        prefix = 'uif.stokowski_cloudflare.'
        evidence, observer = Mock(), Mock()
        args = dict(policy_path=Path('/private/policy'), policy_sha256='c'*64,
                    native_endpoint=OwnerEndpoint(Path('/run/fixture/native-read.sock'), 1000),
                    native_uid=1000, control_uid=0, release_binding_sha256=self.release,
                    installation_sha256='5'*64, observe_native_scope=Mock(),
                    observe_authority_issue=Mock(), observe_source=Mock(), prepare_workspace=Mock(),
                    decision_root=Path('/private/decisions'))
        with patch(prefix+'ordinary_workspace_transport.bind_native_workspace_read_client') as native, \
             patch(prefix+'ordinary_control_inputs.bind_control_inputs',
                   return_value=(evidence, observer)) as control_inputs, \
             patch.object(runtime, 'bind_commissioned_control_admission') as mounted:
            with self.assertRaises(Hold):
                runtime.bind_protected_control_admission(**{**args, 'native_uid':999})
            native.assert_not_called()
            self.assertIs(runtime.bind_protected_control_admission(**args), mounted.return_value)
            self.assertIs(control_inputs.call_args.kwargs['observe_native'], native.return_value)
            self.assertIs(mounted.call_args.kwargs['observe_native'], observer)
            self.assertIs(mounted.call_args.kwargs['evidence'], evidence)

    def test_refreshing_control_binds_policy_head_to_the_selected_installation(self):
        from uif.stokowski_cloudflare.ordinary_control_inputs import ApprovedPolicyHead
        prefix = 'uif.stokowski_cloudflare.'
        evidence, observer = Mock(), Mock()
        args = dict(policy_path=Path('/private/policy'), baseline=ApprovedPolicyHead('5'*64, 2, 'c'*64),
                    projects=('UIF','OffMenu'), observe_approved_head=Mock(),
                    native_endpoint=OwnerEndpoint(Path('/run/fixture/native-read.sock'), 1000),
                    native_uid=1000, control_uid=0, release_binding_sha256=self.release,
                    installation_sha256='5'*64, observe_native_scope=Mock(),
                    observe_authority_issue=Mock(), observe_source=Mock(), prepare_workspace=Mock(),
                    decision_root=Path('/private/decisions'))
        with patch(prefix+'ordinary_workspace_transport.bind_native_workspace_read_client') as native, \
             patch(prefix+'ordinary_control_inputs.bind_refreshing_control_inputs',
                   return_value=(evidence, observer)) as refresh, \
             patch.object(runtime, 'bind_commissioned_control_admission') as mounted:
            with self.assertRaises(Hold):
                runtime.bind_refreshing_protected_control_admission(**{**args, 'installation_sha256':'6'*64})
            native.assert_not_called()
            self.assertIs(runtime.bind_refreshing_protected_control_admission(**args), mounted.return_value)
            self.assertIs(refresh.call_args.kwargs['observe_approved_head'], args['observe_approved_head'])
            self.assertIs(refresh.call_args.kwargs['observe_native'], native.return_value)
            self.assertIs(mounted.call_args.kwargs['observe_native'], observer)
            runtime.bind_refreshing_protected_control_admission(
                **{**args, 'coalesce_native_scope': True})
            self.assertTrue(refresh.call_args.kwargs['coalesce_native_scope'])

    def test_role_bindings_reuse_existing_typed_owner_actions(self):
        resolver = Mock()
        release = {'release_binding_sha256':self.release, 'root':Path('/private/fixture')}
        roots = {'UIF':Path('/private/project')}
        with patch.object(runtime, 'owner_ingress') as ingress, \
             patch.object(runtime, 'mount_workspace_intake') as native, \
             patch.object(runtime, 'mount_provisioning_intake') as control, \
             patch.object(runtime, 'mount_completion_intake') as completion:
            runtime.bind_native_workspace(**release, requesting_uid=0, workspace_roots=roots,
                                          resolve_reviewed_workspace=resolver)
            self.assertIs(ingress.call_args.kwargs['receive'], native.return_value)
            self.assertEqual(ingress.call_args.kwargs['native_uid'], 0)
            self.assertIs(native.call_args.kwargs['resolve_reviewed'], resolver)
            runtime.bind_control_admission(**release, native_uid=1000, workspace_roots=roots,
                workspace_uid=1000, identity=Mock(), transport=Mock(), control_identity=Mock(),
                installation_sha256='5'*64, resolve_reviewed_provisioning=resolver)
            self.assertIs(ingress.call_args.kwargs['receive'], control.return_value)
            self.assertIs(control.call_args.kwargs['resolve_reviewed'], resolver)
            runtime.bind_control_completion(**release, native_uid=1000, projects=('UIF',),
                transport=Mock(), control_identity=Mock(), installation_sha256='5'*64,
                resolve_reviewed_result=resolver)
            self.assertEqual(ingress.call_args.kwargs['kind'], 'ordinary-completion')
            self.assertIs(ingress.call_args.kwargs['receive'], completion.return_value)
            self.assertIs(completion.call_args.kwargs['resolve_reviewed'], resolver)
            resolver.assert_not_called()
