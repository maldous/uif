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

class StandingWritableAdmissionTests(unittest.TestCase):
    def setUp(self):
        from uif.effect_authority import Scope,SourcePin
        from uif.quota_handoff import LinearKey
        from uif.stokowski_cloudflare.remote_authority import NativeAssignment
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission
        self.root=Path('/private/uif')
        scope=Scope('1447590493',LinearKey('af4f493a-b39f-4eaf-a9b4-ed11debdf98c',
            'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0','df3dabba-f7c0-4029-9a2f-03389013a716'))
        assignment=NativeAssignment(scope,SourcePin('maldous/uif','develop','a'*40,'a'*40,'b'*40),
            'c'*64,'d'*64,4,('author-original',),expected_grant_sha256='e'*64)
        self.hint=OrdinaryAdmissionCandidate('UIF',scope.key.issue_id,assignment.scope_sha256)
        self.admission=WritableNativeAuthorAdmission('UIF','UIF-1382',assignment,self.root/'UIF-1382',
            (1,2),('src/approved.py',),'f'*64)

    def mount(self,prepare=None,*,prepare_batch=None):
        from uif.stokowski_cloudflare.ordinary_admission_evidence import OrdinaryAdmissionEvidence
        evidence=OrdinaryAdmissionEvidence(authorization=Mock(),observe_issue=Mock(),
            observe_source=Mock(),observe_workspace=Mock())
        with patch.object(runtime,'owner_ingress') as ingress:
            runtime.bind_reconciling_admission(release_binding_sha256='1'*64,native_uid=1000,
                evidence=evidence,observe_workspace=Mock(),prepare_workspace=Mock(),
                workspace_roots={'UIF':self.root},identity=Mock(),transport=Mock(),
                control_identity=Mock(),installation_sha256='2'*64,publish_owner=Mock(),
                prepare_candidate=prepare,prepare_candidates=prepare_batch)
        return ingress.call_args.kwargs['receive' if prepare_batch is None else 'batch_consume']

    def test_authenticated_standing_original_finishes_without_legacy_grant_or_writer(self):
        prepare=Mock(return_value=self.admission)
        receive=self.mount(prepare)
        with patch('uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
            # Rebind under the observer to test the actual captured reconcile.
            receive=self.mount(prepare)
            self.assertIs(receive(self.hint),self.admission)
        legacy.assert_not_called();prepare.assert_called_once_with(self.hint)

    def test_legacy_none_and_other_return_keep_existing_reconciliation(self):
        for original in (None,{'admission':'not-a-typed-Control-original'}):
            with self.subTest(original=original),patch(
                'uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
                receive=self.mount(Mock(return_value=original))
                self.assertIs(receive(self.hint),legacy.return_value)
                self.assertEqual(legacy.call_args.args,(self.hint,))

    def test_uncertain_prepare_never_falls_through_to_another_grant(self):
        with patch('uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
            receive=self.mount(Mock(side_effect=Hold('standing_original_unknown')))
            with self.assertRaisesRegex(Hold,'standing_original_unknown'):receive(self.hint)
        legacy.assert_not_called()

    def test_changed_scope_placement_or_unpinned_grant_refuses_without_legacy_fallback(self):
        from dataclasses import replace
        alternatives=(replace(self.admission,assignment=replace(self.admission.assignment,scope_sha256='0'*64)),
            replace(self.admission,workspace=Path('/foreign/uif/UIF-1382')),
            replace(self.admission,assignment=replace(self.admission.assignment,expected_grant_sha256=None)))
        for admission in alternatives:
            with self.subTest(admission=admission),patch(
                'uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
                receive=self.mount(Mock(return_value=admission))
                with self.assertRaises(Hold):receive(self.hint)
                legacy.assert_not_called()

    def second_original(self):
        from dataclasses import replace
        assignment=self.admission.assignment
        scope=replace(assignment.scope,key=replace(assignment.scope.key,
            issue_id='3d53f929-d54c-47ec-8266-88b10d26ea81'))
        assignment=replace(assignment,scope=scope,scope_sha256='0'*64,attempts=('second-author',))
        return (replace(self.hint,issue_id=scope.key.issue_id,scope_sha256=assignment.scope_sha256),
            replace(self.admission,issue_identifier='UIF-1383',assignment=assignment,
                workspace=self.root/'UIF-1383'))

    def test_batch_returns_each_standing_original_without_another_grant(self):
        second_hint,second=self.second_original()
        hints=(self.hint,second_hint)
        prepare=Mock(return_value=(self.admission,second))
        with patch('uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
            consume=self.mount(prepare_batch=prepare)
            result=consume(hints)
        self.assertIs(result[0],self.admission)
        self.assertIs(result[1],second)
        prepare.assert_called_once_with(hints)
        legacy.assert_not_called()

    def test_batch_preserves_legacy_reconciliation_and_none_alongside_standing_original(self):
        from uif.stokowski_cloudflare.ordinary_admission_evidence import ApprovedOrdinaryAdmission
        second_hint,_=self.second_original()
        approved=ApprovedOrdinaryAdmission(Mock(),Mock(),self.root,'a'*64,'b'*64)
        hints=(self.hint,second_hint,second_hint)
        with patch('uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
            consume=self.mount(prepare_batch=Mock(return_value=(self.admission,approved,None)))
            result=consume(hints)
        self.assertIs(result[0],self.admission)
        self.assertIs(result[1],legacy.return_value)
        self.assertIsNone(result[2])
        legacy.assert_called_once()
        self.assertEqual(legacy.call_args.args,(second_hint,))

    def test_batch_validates_all_standing_rows_before_any_legacy_effect(self):
        from dataclasses import replace
        from uif.stokowski_cloudflare.ordinary_admission_evidence import ApprovedOrdinaryAdmission
        second_hint,second=self.second_original()
        approved=ApprovedOrdinaryAdmission(Mock(),Mock(),self.root,'a'*64,'b'*64)
        invalid=(replace(second,assignment=replace(second.assignment,scope_sha256='9'*64)),
            replace(second,workspace=Path('/foreign/uif/UIF-1383')),
            replace(second,assignment=replace(second.assignment,expected_grant_sha256=None)))
        for item in invalid:
            with self.subTest(item=item),patch(
                'uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
                consume=self.mount(prepare_batch=Mock(return_value=(approved,item)))
                with self.assertRaises(Hold):consume((self.hint,second_hint))
                legacy.assert_not_called()

    def test_batch_reordered_unknown_or_incomplete_results_hold_without_legacy_effect(self):
        second_hint,second=self.second_original()
        results=((second,self.admission),(self.admission,),[self.admission,second],
            (self.admission,{'admission':'untyped'}))
        for rows in results:
            with self.subTest(rows=rows),patch(
                'uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
                consume=self.mount(prepare_batch=Mock(return_value=rows))
                with self.assertRaises(Hold):consume((self.hint,second_hint))
                legacy.assert_not_called()

    def test_uncertain_batch_preparation_never_reconciles_a_second_grant(self):
        with patch('uif.stokowski_cloudflare.ordinary_admission_reconcile.reconcile_ordinary_admission') as legacy:
            consume=self.mount(prepare_batch=Mock(side_effect=Hold('standing_original_unknown')))
            with self.assertRaisesRegex(Hold,'standing_original_unknown'):consume((self.hint,))
            legacy.assert_not_called()
