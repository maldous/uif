import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity, Lease, Scope, SourcePin
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.ordinary_completion_recovery import NativeCompletionCandidate
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import PreparedGuardedEvaluation
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_native_evidence_transport import _source_record
from uif.stokowski_cloudflare.ordinary_completion_recovery import CompletionRecoveryPage
from uif.stokowski_cloudflare.ordinary_native_source import (
    ApprovedNativeScope, HistoricalOrdinaryReviewBootstrap, HistoricalOrdinaryReviewProof, NativeEvidenceBroker,
    bind_historical_native_review_preparer, bind_live_native_completion_source,
    read_historical_ordinary_review_bootstrap,
)
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.quota_handoff import LinearKey


class OrdinaryNativeSourceTest(unittest.TestCase):
    def test_source_receipt_serializes_native_path(self):
        source = SourcePin('maldous/uif', 'develop', 'a' * 40, 'a' * 40, 'b' * 40)
        bundle = Path('/var/lib/uif/source.bundle')
        observed = CurrentOrdinarySource(source, source.base, bundle, 'c' * 64)
        self.assertEqual(_source_record(observed)['bundle'], str(bundle))
        with self.assertRaisesRegex(Hold, 'ordinary_native_evidence_source'):
            _source_record(CurrentOrdinarySource(source, source.base, Path('relative.bundle'), 'c' * 64))

    def test_unhydrated_candidate_process_is_held_not_empty(self):
        composition = SimpleNamespace(read_only_completion_inputs=Mock())
        read = bind_live_native_completion_source(native_uid=os.geteuid(), projects=('UIF',),
                                                  composition=composition)
        self.assertEqual(read(1), CompletionRecoveryPage((), held=1))

    def test_live_registry_retains_exact_objects_and_pages_them(self):
        remote = SimpleNamespace(identity=object())
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id='issue-1')
        attempt = SimpleNamespace(session_id='attempt-1')
        owner = SimpleNamespace(project_name='UIF', running={issue.id: attempt})
        original = SimpleNamespace(project='UIF', attempt_id='attempt-1')
        grant = SimpleNamespace(attempts=('attempt-1',),
            claim=Mock(return_value=SimpleNamespace(request_id='a' * 64)))
        composition.ordinary_read_only_context = Mock(return_value=(grant, original))

        composition.retain_ordinary_completion_candidate(owner, issue, attempt, grant, original)
        page = composition.read_current_ordinary_completion(1)
        self.assertEqual(page.held, 0)
        self.assertEqual(len(page.items), 1)
        candidate = page.items[0]
        self.assertIs(candidate.owner, owner)
        self.assertIs(candidate.issue, issue)
        self.assertIs(candidate.attempt, attempt)
        self.assertIs(candidate.grant, grant)
        self.assertIs(candidate.original, original)
        self.assertIsNone(page.next_cursor)

    def test_unknown_cursor_is_held(self):
        remote = SimpleNamespace(identity=object())
        composition = NativeComposition(remote, '/unused')
        with self.assertRaisesRegex(Hold, 'ordinary_completion_cursor'):
            composition.read_current_ordinary_completion(1, 'missing')

    def test_pool_preparer_receives_only_native_selected_source_projection_and_claim(self):
        import test_ordinary_review_evidence as fixtures
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        remote = SimpleNamespace(identity=object(), clock=lambda: SimpleNamespace(timestamp=lambda: 1),
                                 read_claim=Mock())
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=case.signal.fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=case.signal.attempt_id)
        pool = SimpleNamespace(is_paused=lambda _: False)
        owner = SimpleNamespace(project_name=case.signal.project, running={issue.id:attempt}, pool=pool)
        active = __import__('uif.stokowski_cloudflare.shared_admission', fromlist=['NativeClaim']).NativeClaim(
            case.signal.project, case.signal.attempt_id, Lease(case.signal.fence, 10))
        remote.read_claim.return_value = active
        grant = SimpleNamespace(source=case.signal.fence.source, scope=case.signal.fence.scope)
        candidate = NativeCompletionCandidate(owner, issue, attempt, grant, active)
        composition._ordinary_completion_candidates = {case.signal.claim_request_id:candidate}
        composition.read_only_completion_inputs = Mock(return_value=case.current)
        workspace = Path('/private/native-workspace')
        composition.verify_workspace = Mock(return_value=workspace)
        request = ReviewEvaluationRequest('f'*64, 'e'*64, case.signal, case.reviewer, 'd'*64)
        runner = {'slot':'0'*64, 'launch_sha256':'1'*64, 'lease_id':'lease',
                  'role_policy_sha256':'2'*64}
        produced = PreparedGuardedEvaluation(request, 883, '3'*64, '4'*64, '5'*64, '2'*64,
            '/local/workspace', '/local/attempt', runner, __import__('uif.handoff_store', fromlist=['digest']).digest(runner))
        prepare = Mock(return_value=produced)
        composition.register_ordinary_pool_review_preparer(owner, prepare)
        with patch('uif.stokowski_cloudflare.native_composition.workspace_recovery_digest', return_value='a'*64):
            self.assertIs(composition.prepare_current_ordinary_review(case.signal, request), produced)
        preparation, = prepare.call_args.args
        self.assertEqual(preparation.source, case.signal.fence.source)
        self.assertEqual(preparation.claim, active)
        self.assertEqual(preparation.workspace_projection_sha256, 'a'*64)
        self.assertIs(preparation.workspace, workspace)
        self.assertIs(preparation.current, case.current)
        self.assertIs(preparation.request, request)
        self.assertEqual(remote.read_claim.call_count, 2)

    def test_pool_preparer_rejects_changed_active_claim_before_local_callback(self):
        import test_ordinary_review_evidence as fixtures
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        remote = SimpleNamespace(identity=object(), clock=lambda: SimpleNamespace(timestamp=lambda: 1),
                                 read_claim=Mock(return_value=None))
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=case.signal.fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=case.signal.attempt_id)
        owner = SimpleNamespace(project_name=case.signal.project, running={issue.id:attempt},
                                pool=SimpleNamespace(is_paused=lambda _:False))
        active = __import__('uif.stokowski_cloudflare.shared_admission', fromlist=['NativeClaim']).NativeClaim(
            case.signal.project, case.signal.attempt_id, Lease(case.signal.fence, 10))
        grant = SimpleNamespace(source=case.signal.fence.source, scope=case.signal.fence.scope)
        composition._ordinary_completion_candidates = {case.signal.claim_request_id:
            NativeCompletionCandidate(owner, issue, attempt, grant, active)}
        composition.read_only_completion_inputs = Mock(return_value=case.current)
        prepare = Mock()
        composition.register_ordinary_pool_review_preparer(owner, prepare)
        request = ReviewEvaluationRequest('f'*64, 'e'*64, case.signal, case.reviewer, 'd'*64)
        with self.assertRaisesRegex(Hold, 'preparer_unavailable'):
            composition.prepare_current_ordinary_review(case.signal, request)
        prepare.assert_not_called()

    def test_pool_preparer_rejects_source_not_bound_to_live_fence(self):
        import test_ordinary_review_evidence as fixtures
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        remote = SimpleNamespace(identity=object(), clock=lambda: SimpleNamespace(timestamp=lambda: 1),
                                 read_claim=Mock())
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=case.signal.fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=case.signal.attempt_id)
        owner = SimpleNamespace(project_name=case.signal.project, running={issue.id:attempt},
                                pool=SimpleNamespace(is_paused=lambda _:False))
        active = __import__('uif.stokowski_cloudflare.shared_admission', fromlist=['NativeClaim']).NativeClaim(
            case.signal.project, case.signal.attempt_id, Lease(case.signal.fence, 10))
        remote.read_claim.return_value = active
        wrong_source = SourcePin('maldous/uif', 'develop', '0'*40, '1'*40, '2'*40)
        grant = SimpleNamespace(source=wrong_source, scope=case.signal.fence.scope)
        composition._ordinary_completion_candidates = {case.signal.claim_request_id:
            NativeCompletionCandidate(owner, issue, attempt, grant, active)}
        composition.read_only_completion_inputs = Mock(return_value=case.current)
        prepare = Mock()
        composition.register_ordinary_pool_review_preparer(owner, prepare)
        request = ReviewEvaluationRequest('f'*64, 'e'*64, case.signal, case.reviewer, 'd'*64)
        with self.assertRaisesRegex(Hold, 'preparer_unavailable'):
            composition.prepare_current_ordinary_review(case.signal, request)
        prepare.assert_not_called()

    def test_historical_preparer_uses_exact_proof_without_current_claim(self):
        import test_ordinary_review_evidence as fixtures
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        status = {'stopped': False, 'coordinator_epoch': case.signal.fence.coordinator_epoch,
                  'installation_sha256': 'a' * 64, 'commissioned_sha256': 'a' * 64}
        remote = SimpleNamespace(identity=object(), status=Mock(return_value=status))
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=case.signal.fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=case.signal.attempt_id)
        owner = SimpleNamespace(project_name=case.signal.project, running={issue.id: attempt},
                                pool=SimpleNamespace(is_paused=lambda _: False))
        original = __import__('uif.stokowski_cloudflare.shared_admission', fromlist=['NativeClaim']).NativeClaim(
            case.signal.project, case.signal.attempt_id, Lease(case.signal.fence, 0))
        grant = SimpleNamespace(source=case.signal.fence.source, scope=case.signal.fence.scope)
        request = ReviewEvaluationRequest('f'*64, 'e'*64, case.signal, case.reviewer, 'd'*64)
        runner = {'slot':'0'*64, 'launch_sha256':'1'*64, 'lease_id':'lease',
                  'role_policy_sha256':'2'*64}
        produced = PreparedGuardedEvaluation(request, 883, '3'*64, '4'*64, '5'*64, '2'*64,
            '/local/workspace', '/local/attempt', runner,
            __import__('uif.handoff_store', fromlist=['digest']).digest(runner))
        prepare = Mock(return_value=produced)
        composition.register_ordinary_pool_review_preparer(owner, prepare)
        composition.read_only_completion_inputs = Mock(return_value=case.current)
        workspace = Path('/private/native-workspace')
        composition.verify_workspace = Mock(return_value=workspace)
        proof = HistoricalOrdinaryReviewProof(case.signal, status['coordinator_epoch'],
            __import__('uif.handoff_store', fromlist=['digest']).digest({
                'schema': 'uif.historical-no-write-claim/1', 'fence': __import__('dataclasses').asdict(case.signal.fence),
                'attempt_id': case.signal.attempt_id, 'claim_request_id': case.signal.claim_request_id,
                'grant_sha256': case.signal.grant_sha256}))
        control = AuthorityIdentity(case.signal.fence.authority_id, case.signal.fence.deployment_sha256,
                                    case.signal.fence.policy_sha256, 'control')
        bootstrap = HistoricalOrdinaryReviewBootstrap(proof, request.original_id,
            case.current.native_original_id, __import__('hashlib').sha256(case.current.intent_raw).hexdigest(),
            __import__('hashlib').sha256(case.current.result_raw).hexdigest(), 'a' * 64, control,
            'https://linear.app/maldous/issue/UIF-1348#comment-test')
        historical = bind_historical_native_review_preparer(
            composition=composition, owner=owner, issue=issue, attempt=attempt, grant=grant,
            original=original, bootstrap=bootstrap)
        with patch('uif.stokowski_cloudflare.native_composition.workspace_recovery_digest', return_value='a'*64):
            self.assertIs(historical(request), produced)
        self.assertEqual(composition.read_only_completion_inputs.call_count, 2)
        self.assertTrue(all(call.kwargs['historical_proof'] is bootstrap
                            for call in composition.read_only_completion_inputs.call_args_list))
        self.assertFalse(hasattr(remote, 'read_claim'))

    def test_historical_preparer_rejects_wrong_historical_binding_before_provider(self):
        import test_ordinary_review_evidence as fixtures
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        with self.assertRaisesRegex(Hold, 'historical_review_proof'):
            HistoricalOrdinaryReviewProof(case.signal, case.signal.fence.coordinator_epoch, '0'*64)

    def test_historical_bootstrap_requires_matching_protected_packets(self):
        import test_ordinary_review_evidence as fixtures
        from dataclasses import asdict
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        control = AuthorityIdentity(case.signal.fence.authority_id, case.signal.fence.deployment_sha256,
                                    case.signal.fence.policy_sha256, 'control')
        native = {'schema': 'uif.bootstrap-historical-review-input/1', 'review_original': 'e'*64,
                  'native_original': case.current.native_original_id,
                  'signal': asdict(case.signal),
                  'intent_sha256': __import__('hashlib').sha256(case.current.intent_raw).hexdigest(),
                  'result_sha256': __import__('hashlib').sha256(case.current.result_raw).hexdigest(),
                  'signal_sha256': __import__('uif.handoff_store', fromlist=['digest']).digest(asdict(case.signal)),
                  'authority_installation_sha256': 'a'*64,
                  'realm_epoch': case.signal.fence.coordinator_epoch}
        digest = __import__('uif.handoff_store', fromlist=['digest']).digest
        control_record = {'schema': 'uif.bootstrap-historical-review-proof/1',
            'operator_record': 'https://linear.app/maldous/issue/UIF-1348#comment-test',
            'native_input_sha256': digest(native), 'review_original': native['review_original'],
            'claim_request_id': case.signal.claim_request_id, 'control_identity': asdict(control),
            'no_write': True, 'historical_binding_sha256': digest({
                'schema': 'uif.historical-no-write-claim/1', 'fence': asdict(case.signal.fence),
                'attempt_id': case.signal.attempt_id, 'claim_request_id': case.signal.claim_request_id,
                'grant_sha256': case.signal.grant_sha256})}
        with TemporaryDirectory() as directory:
            native_path = Path(directory) / 'native.json'
            control_path = Path(directory) / 'control.json'
            native_path.write_text(__import__('json').dumps(native))
            control_path.write_text(__import__('json').dumps(control_record))
            # A caller cannot point the Native reader at a writable fixture
            # (or arbitrary user file) in place of root-protected custody.
            with self.assertRaisesRegex(Hold, 'bootstrap_(custody|directory)'):
                read_historical_ordinary_review_bootstrap(native_path, control_path)


class NativeEvidenceBrokerTest(unittest.IsolatedAsyncioTestCase):
    async def test_observers_use_live_owner_and_separate_approved_scope(self):
        issue_id = '11111111-1111-1111-1111-111111111111'
        scope = Scope('repository-uif', LinearKey('22222222-2222-2222-2222-222222222222',
                                                   '33333333-3333-3333-3333-333333333333', issue_id))
        source = SourcePin('maldous/uif', 'develop', 'a' * 40, 'b' * 40, 'c' * 40)
        remote = SimpleNamespace(project_scope=Mock(return_value=scope), read_claim=Mock(return_value=None))
        composition = SimpleNamespace(remote=remote)
        hint = OrdinaryAdmissionCandidate('UIF', issue_id, 'd' * 64)
        issue = SimpleNamespace(id=issue_id, identifier='UIF-9', title='Example', description='Detail')

        class Client:
            async def fetch_issue(self, got_id, slug):
                self.got = got_id, slug
                return issue

        client = Client()
        owner = SimpleNamespace(project_name='UIF', _ensure_linear_client=lambda: client,
                                cfg=SimpleNamespace(tracker=SimpleNamespace(project_slug='uif')))
        approved = ApprovedNativeScope(scope, source, 'e' * 64, 2, True)
        broker = NativeEvidenceBroker(composition=composition, projects=('UIF',),
                                      approved_scope=lambda got: approved)
        broker.register_owner(owner)
        publication = ModuleType('stokowski.publication')
        publication.scope = lambda _: 'd' * 64
        stokowski = ModuleType('stokowski')
        stokowski.publication = publication
        hint = OrdinaryAdmissionCandidate('UIF', issue_id, 'd' * 64)
        with patch.dict(sys.modules, {'stokowski': stokowski, 'stokowski.publication': publication}):
            native = await __import__('asyncio').to_thread(broker.observe_native_scope, hint)
            current = await __import__('asyncio').to_thread(broker.observe_authority_issue, hint)
        self.assertEqual(native, {'issue_id': issue_id, 'identifier': 'UIF-9',
                                  'scope_sha256': hint.scope_sha256})
        self.assertIsInstance(current, CurrentOrdinaryIssue)
        self.assertEqual(current.claim_disposition, 'claim_absent')
        remote.project_scope.assert_called_with('UIF', issue_id, source)
