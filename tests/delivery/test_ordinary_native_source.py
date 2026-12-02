import asyncio
import os
import sys
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from types import ModuleType
import unittest
from unittest.mock import Mock, patch
from contextlib import nullcontext

from uif.effect_authority import AuthorityIdentity, ClaimFence, Lease, Scope, SourcePin
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.ordinary_completion_recovery import NativeCompletionCandidate
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import PreparedGuardedEvaluation
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_candidate_authority_batch import (
    RawOrdinaryCandidateDisposition, RawOrdinaryCandidateExpectation,
)
from uif.stokowski_cloudflare.ordinary_native_evidence_transport import _source_record
from uif.stokowski_cloudflare.ordinary_completion_recovery import CompletionRecoveryPage
from uif.stokowski_cloudflare.ordinary_native_source import (
    ApprovedNativeScope, HistoricalOrdinaryReviewBootstrap, HistoricalOrdinaryReviewProof, NativeEvidenceBroker,
    _raw_candidate_tracker_hold, bind_live_native_completion_source,
    read_historical_ordinary_review_bootstrap,
)
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.quota_handoff import LinearKey


class OrdinaryNativeSourceTest(unittest.TestCase):
    def test_raw_batch_verifies_one_source_pin_and_preserves_individual_holds(self):
        installation = 'a' * 64
        source = SourcePin('maldous/uif', 'develop', 'a' * 40, 'a' * 40, 'b' * 40)
        observed_source = CurrentOrdinarySource(source, source.base, Path('/private/bundle'), 'c' * 64)
        remote = Mock(advisory_observation=lambda: nullcontext())
        composition = SimpleNamespace(remote=remote, installation=lambda: {'coordinator_epoch': 2})
        observe_source = Mock(return_value=observed_source)
        broker = NativeEvidenceBroker(composition=composition, projects=('UIF',),
                                      approved_scope=Mock(), observe_source=observe_source)
        items = tuple(RawOrdinaryCandidateExpectation(OrdinaryAdmissionCandidate('UIF',
            f'{index:08x}-0000-4000-8000-000000000000', 'd' * 64), source) for index in range(3))
        ready, ineligible, claimed = items

        def disposition(expected, state):
            return RawOrdinaryCandidateDisposition(expected, Scope('repository-uif', LinearKey(
                '11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222',
                expected.hint.issue_id)), state)

        read = Mock(return_value=(disposition(ready, 'unclaimed'), disposition(claimed, 'held')))
        broker.install_raw_candidate_batch(read, installation_sha256=installation, coordinator_epoch=2)
        with patch.object(broker, '_raw_candidate_tracker', side_effect=[SimpleNamespace(identifier='UIF-1'),
                Hold('ordinary_native_raw_candidate_ineligible'), SimpleNamespace(identifier='UIF-3')]):
            results = broker.observe_raw_ordinary_candidates(items)
        observe_source.assert_called_once_with(source)
        read.assert_called_once_with((ready, claimed))
        self.assertEqual(results[0].current.claim_disposition, 'claim_absent')
        self.assertEqual([result.hold for result in results[1:]],
                         ['ordinary_native_raw_candidate_tracker_eligibility',
                          'ordinary_native_raw_candidate_claim_held'])
        remote.status.assert_not_called()
        remote.project_scope.assert_not_called()
        remote.read_claim.assert_not_called()

    def test_offmenu_raw_batch_binds_the_exact_tracker_scope(self):
        source = SourcePin('maldous/offmenu', 'develop', 'a' * 40, 'a' * 40, 'b' * 40)
        observed = CurrentOrdinarySource(source, source.base, Path('/private/bundle'), 'c' * 64)
        workspace_id = '11111111-1111-1111-1111-111111111111'
        project_id = '22222222-2222-2222-2222-222222222222'
        issue_id = '33333333-3333-4333-8333-333333333333'
        remote = Mock(repository_id='repository-offmenu', workspace_id=workspace_id,
                      project_id=project_id, advisory_observation=lambda: nullcontext())
        composition = SimpleNamespace(remote=remote, installation=lambda: {'coordinator_epoch': 2})
        broker = NativeEvidenceBroker(composition=composition, projects=('OffMenu',),
                                      approved_scope=Mock(), observe_source=Mock(return_value=observed))
        hint = OrdinaryAdmissionCandidate('OffMenu', issue_id, 'd' * 64)
        expected = RawOrdinaryCandidateExpectation(hint, source)
        scope = Scope(remote.repository_id, LinearKey(workspace_id, project_id, issue_id))
        read = Mock(return_value=(RawOrdinaryCandidateDisposition(expected, scope, 'unclaimed'),))
        broker.install_raw_candidate_batch(read, installation_sha256='a' * 64, coordinator_epoch=2)

        with patch.object(broker, '_raw_candidate_tracker', return_value=SimpleNamespace(identifier='UIF-1')):
            (accepted,) = broker.observe_raw_ordinary_candidates((expected,))
            other_scope = Scope('repository-uif', scope.key)
            read.return_value = (RawOrdinaryCandidateDisposition(expected, other_scope, 'unclaimed'),)
            (held,) = broker.observe_raw_ordinary_candidates((expected,))

        self.assertEqual(accepted.current.scope, scope)
        self.assertIsNone(accepted.hold)
        self.assertIsNone(held.current)
        self.assertEqual(held.hold, 'ordinary_native_raw_candidate_batch_hold')

    def test_raw_candidate_tracker_hold_is_bounded_and_redacted(self):
        self.assertEqual(_raw_candidate_tracker_hold(
            Hold('ordinary_native_raw_candidate_tracker')),
            'ordinary_native_raw_candidate_tracker_identity')
        self.assertEqual(_raw_candidate_tracker_hold(
            Hold('ordinary_native_raw_candidate_ineligible')),
            'ordinary_native_raw_candidate_tracker_eligibility')
        self.assertEqual(_raw_candidate_tracker_hold(TimeoutError('secret scheduler detail')),
            'ordinary_native_raw_candidate_tracker_wait')
        self.assertEqual(_raw_candidate_tracker_hold(Hold('ordinary_native_raw_candidate_tracker_wait')),
            'ordinary_native_raw_candidate_tracker_wait')
        self.assertEqual(_raw_candidate_tracker_hold(ValueError('sensitive tracker response')),
            'ordinary_native_raw_candidate_tracker_read')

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

    def test_result_reader_uses_only_the_exact_candidate_and_rejects_wrong_result(self):
        from test_ordinary_review_evidence import OrdinaryReviewEvidenceTest

        case = OrdinaryReviewEvidenceTest()
        case.setUp()
        remote = SimpleNamespace(identity=object())
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=case.signal.fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=case.signal.attempt_id)
        owner = SimpleNamespace(project_name=case.signal.project, running={issue.id: attempt})
        grant = SimpleNamespace()
        exact = NativeCompletionCandidate(owner, issue, attempt, grant, object())
        unrelated = NativeCompletionCandidate(owner, issue, attempt, grant, object())
        composition._ordinary_completion_candidates = {
            '0' * 64: unrelated,
            case.signal.claim_request_id: exact,
        }
        composition.read_only_completion_inputs = Mock(return_value=case.current)

        self.assertIs(composition.resolve_current_ordinary_result(case.signal), case.current)
        composition.read_only_completion_inputs.assert_called_once_with(
            owner, issue, attempt, grant, exact.original, evidence_for=case.signal)
        self.assertIsNone(composition.resolve_current_ordinary_result(
            replace(case.signal, claim_request_id='1' * 64)))
        self.assertEqual(composition.read_only_completion_inputs.call_count, 1)

        composition.read_only_completion_inputs.return_value = replace(case.current,
            retained_signal=replace(case.signal, run=case.signal.run + 1))
        with self.assertRaisesRegex(Hold, 'ordinary_completion_result'):
            composition.resolve_current_ordinary_result(case.signal)

    def test_live_candidate_refreshes_only_the_exact_retained_claim(self):
        from test_ordinary_review_evidence import OrdinaryReviewEvidenceTest

        case = OrdinaryReviewEvidenceTest()
        case.setUp()
        fence = case.fence
        remote = SimpleNamespace(identity=replace(case.reviewer, session_id=fence.owner_session))
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=case.signal.attempt_id,
                                  settlement_record={'phase': 'report-unknown'})
        owner = SimpleNamespace(project_name=case.signal.project, running={issue.id: attempt})
        grant = NativeAssignment(fence.scope, fence.source, 'c' * 64, case.signal.scope_sha256,
            fence.coordinator_epoch, (attempt.session_id,), expected_grant_sha256=case.signal.grant_sha256)
        claim = NativeClaim(owner.project_name, attempt.session_id, Lease(fence, 100))
        composition.ordinary_read_only_context = Mock(return_value=(grant, claim))
        composition.retain_ordinary_completion_candidate(owner, issue, attempt, grant, claim)

        refreshed_issue = SimpleNamespace(id=issue.id)
        reconstructed_grant = replace(grant)
        renewed_claim = replace(claim, lease=replace(claim.lease, expires_at=120))
        composition.ordinary_read_only_context.return_value = (reconstructed_grant, renewed_claim)
        composition.retain_ordinary_completion_candidate(owner, refreshed_issue, attempt,
                                                          reconstructed_grant, renewed_claim)
        retained = composition.read_current_ordinary_completion(1).items[0]
        self.assertIs(retained.issue, refreshed_issue)
        self.assertIs(retained.attempt, attempt)
        self.assertIs(retained.original, renewed_claim)

        conflicting_claim = replace(renewed_claim, lease=replace(renewed_claim.lease,
            fence=replace(fence, generation=fence.generation + 1)))
        changes = ((reconstructed_grant, claim), (reconstructed_grant, conflicting_claim),
                   (replace(grant, expected_grant_sha256='f' * 64), renewed_claim))
        for changed_grant, changed_claim in changes:
            with self.subTest(grant=changed_grant, claim=changed_claim):
                composition.ordinary_read_only_context.return_value = (changed_grant, changed_claim)
                with self.assertRaisesRegex(Hold, 'ordinary_completion_original_changed'):
                    composition.retain_ordinary_completion_candidate(owner, issue, attempt,
                                                                      changed_grant, changed_claim)
                self.assertIs(composition.read_current_ordinary_completion(1).items[0], retained)

    def test_completion_wake_requires_exact_retained_notice_and_active_attempt(self):
        from test_ordinary_review_evidence import OrdinaryReviewEvidenceTest

        case = OrdinaryReviewEvidenceTest()
        case.setUp()
        signal = case.signal
        remote = Mock()
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=signal.fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=signal.attempt_id, status='settling',
            settlement_record={'issue_id': issue.id, 'session_id': signal.attempt_id,
                'run': signal.run, 'phase': 'report-unknown', 'scope_sha256': signal.scope_sha256})
        claim = NativeClaim(signal.project, signal.attempt_id, Lease(signal.fence, 100))
        grant = SimpleNamespace(expected_grant_sha256=signal.grant_sha256, scope_sha256=signal.scope_sha256)
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            effects = workspace / '.git/uif-original-effects'
            effects.mkdir(mode=0o700, parents=True)
            owner = SimpleNamespace(project_name=signal.project, running={issue.id: attempt},
                                    _settlement_path=lambda _: workspace)
            candidate = NativeCompletionCandidate(owner, issue, attempt, grant, claim)
            composition._ordinary_completion_candidates[signal.claim_request_id] = candidate
            composition._managed_codex_original = Mock(return_value=(effects, case.native_id))

            with self.assertRaisesRegex(Hold, 'ordinary_completion_wake_notice'):
                composition.validate_ordinary_completion_wake(owner, signal)
            file = effects / (signal.claim_request_id + '.ordinary-completion-signal')
            handle = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(handle, 'wb') as notice:
                notice.write(wire(asdict(signal)))
            self.assertIs(composition.validate_ordinary_completion_wake(owner, signal), candidate)
            with self.assertRaisesRegex(Hold, 'ordinary_completion_signal_original_changed'):
                composition.validate_ordinary_completion_wake(owner, replace(signal, completion_sha256='a'*64))
            owner.running[issue.id] = object()
            with self.assertRaisesRegex(Hold, 'ordinary_completion_wake_current'):
                composition.validate_ordinary_completion_wake(owner, signal)
        self.assertEqual(remote.mock_calls, [])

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

    def test_pool_preparer_accepts_a_live_same_fence_renewal(self):
        import test_ordinary_review_evidence as fixtures
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        remote = SimpleNamespace(identity=object(), clock=lambda: SimpleNamespace(timestamp=lambda: 1),
                                 read_claim=Mock())
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=case.signal.fence.scope.key.issue_id)
        attempt = SimpleNamespace(session_id=case.signal.attempt_id)
        owner = SimpleNamespace(project_name=case.signal.project, running={issue.id: attempt},
                                pool=SimpleNamespace(is_paused=lambda _: False))
        NativeClaim = __import__('uif.stokowski_cloudflare.shared_admission',
                                 fromlist=['NativeClaim']).NativeClaim
        # The candidate retains the author-started original.  The active
        # claim is the same claim after its ordinary custody renewal.
        original = NativeClaim(case.signal.project, case.signal.attempt_id,
                               Lease(case.signal.fence, 10))
        active = NativeClaim(case.signal.project, case.signal.attempt_id,
                             Lease(case.signal.fence, 20))
        remote.read_claim.return_value = active
        grant = SimpleNamespace(source=case.signal.fence.source, scope=case.signal.fence.scope)
        composition._ordinary_completion_candidates = {case.signal.claim_request_id:
            NativeCompletionCandidate(owner, issue, attempt, grant, original)}
        composition.read_only_completion_inputs = Mock(return_value=case.current)
        workspace = Path('/private/native-workspace')
        composition.verify_workspace = Mock(return_value=workspace)
        request = ReviewEvaluationRequest('f' * 64, 'e' * 64, case.signal, case.reviewer, 'd' * 64)
        runner = {'slot': '0' * 64, 'launch_sha256': '1' * 64, 'lease_id': 'lease',
                  'role_policy_sha256': '2' * 64}
        produced = PreparedGuardedEvaluation(request, 883, '3' * 64, '4' * 64, '5' * 64,
            '2' * 64, '/local/workspace', '/local/attempt', runner,
            __import__('uif.handoff_store', fromlist=['digest']).digest(runner))
        prepare = Mock(return_value=produced)
        composition.register_ordinary_pool_review_preparer(owner, prepare)
        with patch('uif.stokowski_cloudflare.native_composition.workspace_recovery_digest',
                   return_value='a' * 64):
            self.assertIs(composition.prepare_current_ordinary_review(case.signal, request), produced)
        self.assertIs(prepare.call_args.args[0].claim, active)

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
            current = await __import__('asyncio').to_thread(broker.observe_authority_issue, hint)
            native = await __import__('asyncio').to_thread(broker.observe_native_scope, hint, current)
        self.assertEqual(native, {'issue_id': issue_id, 'identifier': 'UIF-9',
                                  'scope_sha256': hint.scope_sha256})
        self.assertIsInstance(current, CurrentOrdinaryIssue)
        self.assertEqual(current.claim_disposition, 'claim_absent')
        remote.project_scope.assert_called_once_with('UIF', issue_id, source)
        with self.assertRaisesRegex(Hold, 'ordinary_native_broker_observation_changed'):
            await __import__('asyncio').to_thread(
                broker.observe_native_scope, hint,
                replace(current, installation_sha256='f' * 64))
        # The rejected changed observation never causes a compensating or
        # repeated authority project read.
        remote.project_scope.assert_called_once_with('UIF', issue_id, source)


class NativeSettlementWakeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.identity = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'native')
        self.fence = ClaimFence(Scope('repository', LinearKey(
            '11111111-1111-1111-1111-111111111111',
            '22222222-2222-2222-2222-222222222222',
            '33333333-3333-3333-3333-333333333333')),
            SourcePin('maldous/uif', 'develop', 'a' * 40, 'b' * 40, 'c' * 40),
            'native', 2, 1, 'lease', self.identity.authority_id,
            self.identity.deployment_sha256, self.identity.policy_sha256)
        from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
        self.signal = OrdinaryCompletionSignal('UIF', self.fence, 'attempt', 'd' * 64,
            'e' * 64, 'f' * 64, 1, '0' * 64)
        self.issue = SimpleNamespace(id=self.fence.scope.key.issue_id)
        self.attempt = SimpleNamespace(session_id=self.signal.attempt_id)
        self.owner = SimpleNamespace(project_name='UIF', _ensure_linear_client=Mock(),
            cfg=SimpleNamespace(tracker=SimpleNamespace(project_slug='uif')), _tasks={})
        self.owner._resume_settlement = Mock(side_effect=self._settle)
        self.candidate = NativeCompletionCandidate(self.owner, self.issue, self.attempt,
            SimpleNamespace(attempts=(self.signal.attempt_id,)),
            SimpleNamespace(attempt_id=self.signal.attempt_id, lease=SimpleNamespace(fence=self.fence)))
        self.composition = SimpleNamespace(validate_ordinary_completion_wake=Mock(
            return_value=self.candidate))
        self.broker = NativeEvidenceBroker(composition=self.composition, projects=('UIF',),
            approved_scope=Mock())

    async def asyncSetUp(self):
        self.broker.register_owner(self.owner)

    async def _settle(self, _issue, _attempt):
        return True

    async def _idle(self):
        seen = False
        for _ in range(20):
            key = self.broker._settlement_key(self.signal)
            current = self.broker._settlement_events.get(key)
            if current is None:
                if seen:
                    return
            else:
                seen = True
                await current[0].wait_idle()
            await asyncio.sleep(0)
        self.fail('settlement wake did not become idle')

    async def test_wake_revalidates_then_runs_only_existing_owner_settlement(self):
        wake = self.broker.install_settlement_wake()
        self.assertTrue(wake(self.signal))
        await self._idle()
        self.composition.validate_ordinary_completion_wake.assert_called_with(self.owner, self.signal)
        self.owner._resume_settlement.assert_called_once_with(self.issue, self.attempt)
        self.assertEqual(self.owner._tasks, {})

    async def test_changed_active_signal_cannot_replace_the_pinned_settlement(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def settle(_issue, _attempt):
            entered.set()
            await release.wait()

        self.owner._resume_settlement = Mock(side_effect=settle)
        wake = self.broker.install_settlement_wake()
        self.assertTrue(wake(self.signal))
        for _ in range(10):
            if self.owner._resume_settlement.called:
                break
            await asyncio.sleep(0)
        await entered.wait()
        self.assertTrue(wake(replace(self.signal, grant_sha256='1' * 64)))
        release.set()
        await self._idle()
        self.owner._resume_settlement.assert_called_once_with(self.issue, self.attempt)

    async def test_invalid_current_candidate_never_calls_resume(self):
        self.composition.validate_ordinary_completion_wake.return_value = replace(
            self.candidate, owner=object())
        self.assertTrue(self.broker.install_settlement_wake()(self.signal))
        await self._idle()
        self.owner._resume_settlement.assert_not_called()

    async def test_refill_uses_only_the_enrolled_owner_after_opt_in(self):
        self.owner._uif_request_refill = Mock()
        self.broker.refill_after_settlement(self.owner)
        self.owner._uif_request_refill.assert_not_called()
        self.broker.install_settlement_wake()
        with self.assertRaisesRegex(Hold, 'ordinary_native_settlement_refill_owner'):
            self.broker.refill_after_settlement(SimpleNamespace(project_name='UIF'))
        self.broker.refill_after_settlement(self.owner)
        self.owner._uif_request_refill.assert_called_once_with()
