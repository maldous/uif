from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_foo_review_controller_host import (
    ControllerHostMaterial, PreparedControllerReview,
)
from uif.stokowski_cloudflare.ordinary_foo_review_controller import ControllerReviewGuard
from uif.stokowski_cloudflare import ordinary_foo_review_controller_host as host
from uif.stokowski_cloudflare.ordinary_foo_review_guard import TypedRoleHelper
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import PreparedGuardedEvaluation
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody, verified_review_verdict
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
import test_ordinary_review_evidence as fixtures


class ControllerHostPreparedTest(unittest.TestCase):
    def setUp(self):
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        self.case = case
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        custody = ReviewCustody(Path(self.temp.name), case.reviewer, 883, 1000)
        self.helper = TypedRoleHelper(Path('/usr/local/libexec/uif-typed-role-helper'), 'a'*64, 879)
        self.material = ControllerHostMaterial(
            'b'*64, 'c'*64, 'd'*64, 'e'*64, custody,
            OwnerEndpoint(Path('/run/uif-1348-7cf1f8ae/native/guard-source.sock'), 1000),
            self.helper, OwnerEndpoint(Path('/run/uif-1348-7cf1f8ae/controller/review-guard.sock'), 879))
        self.request = ReviewEvaluationRequest('1'*64, '2'*64, case.signal, case.reviewer, 'd'*64)
        self.runner = {'slot':'f'*64, 'launch_sha256':'3'*64, 'lease_id':'lease',
                       'role_policy_sha256':'e'*64}
        self.prepared = PreparedGuardedEvaluation(self.request, 883, '4'*64, '5'*64,
            '6'*64, 'e'*64, '/work', '/attempt', self.runner, digest(self.runner))

    def test_prepared_reader_is_equality_fenced_and_start_is_exact_once(self):
        reader = Mock(return_value=self.prepared)
        adapter = PreparedControllerReview(self.material, reader)
        self.assertEqual(adapter.prepare(self.request, self.case.current), self.prepared)
        self.assertEqual(adapter.prepare(self.request, self.case.current), self.prepared)
        self.assertEqual(reader.call_count, 2)
        call = Mock(return_value={'request_sha256':'3'*64, 'state':'running'})
        object.__setattr__(self.helper, 'call', call)
        self.assertIsNone(adapter.start(self.request, self.case.current))
        self.assertEqual(call.call_args.args, ('start', 'f'*64))

    def test_prefork_refusal_is_held_and_never_restarted_by_the_ordinary_path(self):
        """A continuation needs a distinct authenticated controller capability.

        The ordinary one-shot path must not reinterpret a no-child result as
        permission to issue a second helper start.  In particular, a later
        caller cannot turn a typed ``refused-before-fork`` observation into a
        generic replay of the sealed review launch.
        """
        adapter = PreparedControllerReview(self.material, Mock(return_value=self.prepared))
        call = Mock(return_value={'request_sha256':'3'*64, 'state':'refused-before-fork'})
        object.__setattr__(self.helper, 'call', call)
        with self.assertRaisesRegex(Hold, 'review_controller_host_start'):
            adapter.start(self.request, self.case.current)
        self.assertIsNone(adapter.start(self.request, self.case.current))
        self.assertEqual([item.args for item in call.call_args_list],
                         [('start', 'f'*64), ('observe', 'f'*64)])

    def test_reserved_prefork_resume_uses_only_live_canonical_no_fork_observation(self):
        material = replace(self.material, pool_endpoint=OwnerEndpoint(
            Path('/run/uif-1348-7cf1f8ae/native/review-pool.sock'), 1000),
            resume_reserved_prefork=True)
        slot = digest({'schema': 'uif-role-slot/2', 'lease_id': self.runner['lease_id']})
        runner = {**self.runner, 'slot': slot}
        prepared = replace(self.prepared, runner_request=runner, runner_request_sha256=digest(runner))
        prepare = Mock()
        lookup = Mock(return_value=prepared)
        adapter = PreparedControllerReview(material, prepare, prepared_lookup=lookup)
        absent = {'schema': 'uif-role-launch/1', 'state': 'absent', 'request_sha256': '3'*64,
                  'receipt_sha256': None, 'exit_code': None, 'output_sha256': None}
        running = {**absent, 'state': 'running'}
        helper = Mock(side_effect=[absent, running, absent, running])
        object.__setattr__(self.helper, 'call', helper)

        self.assertTrue(adapter.observe_prefork(self.request, self.case.current))
        with self.assertRaisesRegex(Hold, 'prefork_not_absent'):
            adapter.resume_prefork(self.request, self.case.current)
        self.assertIsNone(adapter.resume_prefork(self.request, self.case.current))

        prepare.assert_not_called()
        self.assertEqual(lookup.call_count, 3)
        self.assertEqual([call.args for call in helper.call_args_list],
                         [('observe', slot), ('observe', slot), ('observe', slot), ('start', slot)])

    def test_prepared_reader_drift_is_held_before_helper(self):
        adapter = PreparedControllerReview(self.material, Mock(side_effect=[self.prepared,
            PreparedGuardedEvaluation(self.request, 883, '4'*64, '5'*64, '6'*64,
                'e'*64, '/work', '/attempt', {**self.runner, 'slot':'0'*64},
                digest({**self.runner, 'slot':'0'*64}))]))
        adapter.prepare(self.request, self.case.current)
        with self.assertRaisesRegex(Hold, 'prepared_drift'):
            adapter.prepare(self.request, self.case.current)

    def test_pool_prepare_hold_emits_only_original_and_fixed_stage(self):
        observer = Mock()
        adapter = PreparedControllerReview(self.material,
            Mock(side_effect=Hold('ordinary_pool_review_launch_source')),
            hold_observer=observer)
        with self.assertRaisesRegex(Hold, 'ordinary_pool_review_launch_source'):
            adapter.prepare(self.request, self.case.current)
        observer.assert_called_once_with(self.request.original_id, 'pool-prepare')

    def test_recovery_material_requires_the_isolated_native_and_guard_sockets(self):
        root = host._RECOVERY_ROOT
        material = ControllerHostMaterial(
            'b'*64, 'c'*64, 'd'*64, 'e'*64, self.material.custody,
            OwnerEndpoint(root / 'native/guard-source.sock', 1000), self.helper,
            OwnerEndpoint(root / 'controller/review-guard.sock', 879),
            pool_endpoint=OwnerEndpoint(root / 'native/review-pool.sock', 1000),
            recovery=True)
        self.assertTrue(material.recovery)
        with self.assertRaisesRegex(Hold, 'host_material'):
            ControllerHostMaterial(
                'b'*64, 'c'*64, 'd'*64, 'e'*64, self.material.custody,
                OwnerEndpoint(Path('/run/uif-1348-7cf1f8ae/native/guard-source.sock'), 1000),
                self.helper, OwnerEndpoint(root / 'controller/review-guard.sock', 879),
                pool_endpoint=OwnerEndpoint(root / 'native/review-pool.sock', 1000),
                recovery=True)

    def _historical_prefork_adapter(self, lookup=None):
        root = host._RECOVERY_ROOT
        material = ControllerHostMaterial(
            'b'*64, 'c'*64, 'd'*64, 'e'*64, self.material.custody,
            OwnerEndpoint(root / 'native/guard-source.sock', 1000), self.helper,
            OwnerEndpoint(root / 'controller/review-guard.sock', 879),
            pool_endpoint=OwnerEndpoint(root / 'native/review-pool.sock', 1000),
            recovery=True)
        request = ReviewEvaluationRequest(host._HISTORICAL_PREFORK_ORIGINAL, '2'*64,
            self.case.signal, self.case.reviewer, 'd'*64)
        runner = {'slot': host._HISTORICAL_PREFORK_SLOT,
                  'launch_sha256': host._HISTORICAL_PREFORK_LAUNCH,
                  'lease_id': 'lease', 'role_policy_sha256': 'e'*64}
        prepared = PreparedGuardedEvaluation(request, 883, '4'*64, '5'*64, '6'*64,
            'e'*64, '/work', '/attempt', runner, digest(runner))
        reader = Mock(return_value=prepared)
        adapter = PreparedControllerReview(material, reader,
            prepared_lookup=Mock(return_value=None) if lookup is None else lookup)
        return request, prepared, reader, adapter

    def test_historical_prefork_accepts_only_the_exact_canonical_absence(self):
        request, _, reader, adapter = self._historical_prefork_adapter()
        call = Mock(return_value={
            'schema': 'uif-role-launch/1', 'state': 'absent',
            'request_sha256': host._HISTORICAL_PREFORK_LAUNCH,
            'receipt_sha256': None, 'exit_code': None, 'output_sha256': None,
        })
        object.__setattr__(self.helper, 'call', call)
        self.assertTrue(adapter.observe_prefork(request, self.case.current))
        call.assert_called_once_with('observe', host._HISTORICAL_PREFORK_SLOT)
        reader.assert_not_called()

    def test_historical_prefork_never_reinterprets_a_terminal_or_started_state(self):
        request, _, reader, adapter = self._historical_prefork_adapter()
        call = Mock(return_value={
            'schema': 'uif-role-launch/1', 'state': 'refused-before-fork',
            'request_sha256': host._HISTORICAL_PREFORK_LAUNCH,
            'receipt_sha256': '7'*64, 'exit_code': None, 'output_sha256': None,
        })
        object.__setattr__(self.helper, 'call', call)
        self.assertFalse(adapter.observe_prefork(request, self.case.current))
        call.assert_called_once_with('observe', host._HISTORICAL_PREFORK_SLOT)
        reader.assert_not_called()

    def test_historical_prefork_cross_checks_but_does_not_require_a_persisted_row(self):
        lookup = Mock()
        request, prepared, reader, adapter = self._historical_prefork_adapter(lookup)
        lookup.return_value = prepared
        call = Mock(return_value={
            'schema': 'uif-role-launch/1', 'state': 'absent',
            'request_sha256': host._HISTORICAL_PREFORK_LAUNCH,
            'receipt_sha256': None, 'exit_code': None, 'output_sha256': None,
        })
        object.__setattr__(self.helper, 'call', call)
        self.assertTrue(adapter.observe_prefork(request, self.case.current))
        lookup.assert_called_once_with(request)
        reader.assert_not_called()

    def test_historical_prefork_holds_on_a_persisted_row_for_another_launch(self):
        lookup = Mock()
        request, prepared, _, adapter = self._historical_prefork_adapter(lookup)
        foreign_runner = {**prepared.runner_request, 'launch_sha256': '8'*64}
        lookup.return_value = PreparedGuardedEvaluation(
            prepared.evaluation, prepared.reviewer_uid, prepared.guard_sha256,
            prepared.dropper_sha256, prepared.runtime_sha256, prepared.role_policy_sha256,
            prepared.workspace, prepared.directory, foreign_runner, digest(foreign_runner))
        call = Mock()
        object.__setattr__(self.helper, 'call', call)
        with self.assertRaisesRegex(Hold, 'prefork_binding'):
            adapter.observe_prefork(request, self.case.current)
        call.assert_not_called()

    def test_controller_prefork_reauthenticates_native_before_read_only_hook(self):
        callback = Mock(return_value=True)
        guard = ControllerReviewGuard(879, 883, self.material.custody,
            Mock(return_value=self.case.current), Mock(), Mock(), Mock(), callback)
        with patch('uif.stokowski_cloudflare.ordinary_foo_review_controller.os.getuid', return_value=879), \
             patch('uif.stokowski_cloudflare.ordinary_foo_review_controller.os.geteuid', return_value=879):
            # The evidence seal must be Native's value, not arbitrary reviewer bytes.
            pins = asdict(verified_review_verdict(self.material.custody, self.case.current, verdict=False))
            del pins['accepted']
            request = ReviewEvaluationRequest('1'*64, digest(pins), self.case.signal,
                self.case.reviewer, 'd'*64)
            self.assertTrue(guard.observe_prefork(request))
        callback.assert_called_once_with(request, self.case.current)


class CurrentControllerReviewTest(unittest.TestCase):
    def setUp(self):
        from test_ordinary_foo_review_guard import FixedReviewGuardTest

        fixture = FixedReviewGuardTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.request, helper, self.runner = fixture._native_proof(current=True)
        self.helper = replace(helper, controller_uid=879)
        self.terminal = self.runner.pop('reply')
        self.terminal['schema'] = host._HELPER_SCHEMA
        self.terminal['terminal'] = self.terminal['ordinary_proof']['terminal']
        self.runner['workspace_key'] = 'ledger-' + digest({'original_id': self.request.original()})
        self.lookup = Mock(return_value=self.runner)
        self.active = Mock(return_value=self.runner)
        self.settle = Mock()
        self.guard = host.CurrentControllerReview(
            self.helper, self.request.reviewer_profile_sha256, self.runner['role_policy_sha256'],
            self.lookup, self.settle, self.active,
        )
        self.absent = {'schema': host._HELPER_SCHEMA, 'state': 'absent',
                       'request_sha256': self.runner['launch_sha256'], 'exit_code': None,
                       'receipt_sha256': None, 'output_sha256': None}
        self.enterContext(patch.object(host.os, 'getuid', return_value=879))
        self.enterContext(patch.object(host.os, 'geteuid', return_value=879))

    def test_only_active_original_may_start_and_lost_start_remains_observation(self):
        with patch.object(TypedRoleHelper, 'call') as helper:
            self.active.return_value = None
            with self.assertRaisesRegex(Hold, 'inactive'):
                self.guard.start(self.request)
            helper.assert_not_called()
            self.active.return_value = self.runner
            helper.side_effect = [self.absent, TimeoutError(), self.absent | {'state': 'running'}]
            with self.assertRaises(TimeoutError):
                self.guard.start(self.request)
            replace(self.guard).start(self.request)
            self.assertEqual([c.args[0] for c in helper.call_args_list], ['observe', 'start', 'observe'])
        for observation in (self.absent | {'state': 'uncertain'}, self.absent | {'state': 'prepared'},
                            self.absent | {'state': 'refused-before-fork'}, self.absent | {'extra': 1}):
            with self.subTest(observation=observation), patch.object(TypedRoleHelper, 'call', return_value=observation) as helper:
                with self.assertRaisesRegex(Hold, 'uncertain'):
                    self.guard.start(self.request)
                helper.assert_called_once_with('observe', self.runner['slot'])

    def test_exact_full_report_and_terminal_are_both_recoverable_after_lost_ack(self):
        self.settle.side_effect = [TimeoutError(), None]
        with patch.object(TypedRoleHelper, 'call', return_value=self.terminal) as helper:
            with self.assertRaises(TimeoutError):
                self.guard.observe(self.request)
            result = replace(self.guard).observe(self.request)
            self.assertEqual(result.evaluator_session_id, 'reviewer-session')
            self.assertEqual(result.request, self.request)
            self.assertIn(self.request.candidate, result.report)
            self.assertEqual([c.args[0] for c in helper.call_args_list], ['observe', 'observe'])
        self.active.assert_not_called()
        self.assertEqual(self.settle.call_args_list[0], self.settle.call_args_list[1])
        self.assertEqual(self.settle.call_args.args[1]['terminal'], self.terminal['terminal'])

    def test_bad_policy_and_forged_terminal_do_not_settle(self):
        with patch.object(TypedRoleHelper, 'call') as helper:
            self.lookup.return_value = self.runner | {'role_policy_sha256': 'c'*64}
            with self.assertRaisesRegex(Hold, 'policy'):
                self.guard.observe(self.request)
            helper.assert_not_called()
            self.lookup.return_value = self.runner
            helper.return_value = self.terminal | {'terminal': {'state': 'exited-clean'}}
            with self.assertRaises(Hold):
                self.guard.observe(self.request)
            self.settle.assert_not_called()

    def test_current_site_refuses_historical_endpoints_before_binding(self):
        config = {'schema': 'uif.current-review-controller-host/1', 'release_sha256': 'a'*64,
                  'profile_sha256': self.request.reviewer_profile_sha256, 'role_policy_sha256': 'c'*64,
                  'listener_endpoint': {'path': '/run/test-current-guard/review-guard.sock', 'uid': 879},
                  'native_pool_endpoint': {'path': '/run/test-current-native/review-pool.sock', 'uid': 1000},
                  'typed_helper': {'path': str(self.helper.path), 'sha256': self.helper.sha256}}
        listener, ingress = host._current_controller_site(config, digest(config))
        self.assertEqual(listener.uid, 879)
        self.assertTrue(callable(ingress))
        for key, path in (('native_pool_endpoint', host._POOL_SOCKET),
                          ('listener_endpoint', host._RECOVERY_ROOT / 'controller/review-guard.sock')):
            changed = config | {key: config[key] | {'path': str(path)}}
            with self.subTest(path=path), self.assertRaisesRegex(Hold, 'site'):
                host._current_controller_site(changed, digest(changed))
        with self.assertRaisesRegex(Hold, 'site'):
            host._current_controller_site(config, 'f'*64)
        retirement = {'path':'/opt/fixture/retire-review', 'sha256':'f'*64}
        with self.assertRaisesRegex(Hold, 'site'):
            extra = config | {'retirement_helper':retirement}
            host._current_controller_site(extra, digest(extra))
        enabled = config | {'schema':'uif.current-review-controller-host/2', 'retirement_helper':retirement}
        self.assertTrue(callable(host._current_controller_site(enabled, digest(enabled))[1]))
        same_helper = enabled | {'retirement_helper':config['typed_helper']}
        with self.assertRaisesRegex(Hold, 'retirement_binding'):
            host._current_controller_site(same_helper, digest(same_helper))

    def test_prefork_observation_never_starts_or_settles_and_requires_exact_absence(self):
        with patch.object(TypedRoleHelper, 'call') as helper:
            self.lookup.return_value = None
            self.assertFalse(self.guard.prefork_absent(self.request))
            helper.assert_not_called()
            self.lookup.return_value = self.runner
            for state in ('absent', 'prepared', 'running', 'uncertain', 'exited-clean', 'refused-before-fork'):
                helper.return_value = self.absent | {'state': state}
                with self.subTest(state=state):
                    self.assertEqual(self.guard.prefork_absent(self.request), state == 'absent')
                helper.assert_called_with('observe', self.runner['slot'])
            for changed in ({'receipt_sha256': '7'*64}, {'extra': None}, {'request_sha256': '7'*64}):
                helper.return_value = self.absent | changed
                with self.subTest(changed=changed), self.assertRaises(Hold):
                    self.guard.prefork_absent(self.request)
            helper.side_effect = OSError('closed')
            with self.assertRaises(OSError):
                self.guard.prefork_absent(self.request)
        self.active.assert_not_called()
        self.settle.assert_not_called()

    def test_absence_does_not_authorize_recovery_after_a_race_or_owner_loss(self):
        with patch.object(TypedRoleHelper, 'call', return_value=self.absent) as helper:
            self.assertTrue(self.guard.prefork_absent(self.request))
            self.active.return_value = None
            with self.assertRaisesRegex(Hold, 'inactive'):
                self.guard.start(self.request)
            helper.assert_called_once_with('observe', self.runner['slot'])
            self.active.return_value = self.runner
            helper.return_value = self.absent | {'state': 'uncertain'}
            with self.assertRaisesRegex(Hold, 'uncertain'):
                self.guard.start(self.request)
            self.assertEqual([call.args[0] for call in helper.call_args_list], ['observe', 'observe'])

    def test_certified_retirement_recovers_lost_helper_and_settlement_acknowledgements(self):
        certificate = Mock(return_value=self.runner)
        successor = host.ReviewRetirementHelper(Path('/opt/fixture/retire-review'), 'f'*64)
        guard = replace(self.guard, retirement_helper=successor, lookup_retirement_pool=certificate)
        recorded = {'state':'refused-before-fork', 'request':self.runner['launch_sha256'],
                    'decision':'cancel-before-start', 'exit_code':None, 'pid':None, 'cgroup':None,
                    'boot':'00000000-0000-4000-8000-000000000001', 'isolation':'uif-role-attempt-namespaces/1'}
        terminal = self.absent | {'state':recorded['state'], 'receipt_sha256':digest(recorded), 'terminal':recorded}
        self.settle.side_effect = [TimeoutError(), None]
        with patch.object(TypedRoleHelper, 'call', side_effect=[self.absent, terminal, terminal]) as observe, \
             patch.object(host.ReviewRetirementHelper, 'retire', side_effect=TimeoutError()) as retire:
            with self.assertRaises(TimeoutError):
                guard.retire_prefork(self.request)
            self.assertTrue(guard.retire_prefork(self.request))
            retire.assert_called_once_with(self.runner['slot'])
            self.assertEqual([item.args for item in observe.call_args_list], [('observe', self.runner['slot'])] * 3)
        self.assertEqual(certificate.call_count, 2)
        self.assertEqual(self.settle.call_args_list[0], self.settle.call_args_list[1])
        self.assertEqual(self.settle.call_args.args[1]['terminal'], recorded)
        self.active.assert_not_called()

    def test_retirement_refuses_uncommissioned_missing_and_nonterminal_cases(self):
        with self.assertRaisesRegex(Hold, 'not_enrolled'):
            self.guard.retire_prefork(self.request)
        with self.assertRaisesRegex(Hold, 'binding'):
            replace(self.guard, retirement_helper=host.ReviewRetirementHelper(self.helper.path, 'f'*64),
                    lookup_retirement_pool=Mock())
        certificate = Mock(return_value=None)
        successor = host.ReviewRetirementHelper(Path('/opt/fixture/retire-review'), 'f'*64)
        guard = replace(self.guard, retirement_helper=successor, lookup_retirement_pool=certificate)
        with patch.object(TypedRoleHelper, 'call') as observe, patch.object(host.ReviewRetirementHelper, 'retire') as retire:
            self.assertFalse(guard.retire_prefork(self.request))
            observe.assert_not_called()
            retire.assert_not_called()
            certificate.return_value = self.runner
            observe.return_value = self.absent | {'state':'running'}
            self.assertFalse(guard.retire_prefork(self.request))
            retire.assert_not_called()
            observe.return_value = self.absent
            retire.return_value = self.absent | {'state':'prepared'}
            self.assertFalse(guard.retire_prefork(self.request))
            retire.assert_called_once_with(self.runner['slot'])
        self.settle.assert_not_called()

    def test_retirement_rejects_a_terminal_that_does_not_certify_no_fork(self):
        successor = host.ReviewRetirementHelper(Path('/opt/fixture/retire-review'), 'f'*64)
        guard = replace(self.guard, retirement_helper=successor,
                        lookup_retirement_pool=Mock(return_value=self.runner))
        recorded = {'state':'refused-before-fork', 'request':self.runner['launch_sha256'],
                    'decision':'other', 'exit_code':None, 'pid':None, 'cgroup':None,
                    'boot':'00000000-0000-4000-8000-000000000001', 'isolation':'uif-role-attempt-namespaces/1'}
        terminal = self.absent | {'state':recorded['state'], 'receipt_sha256':digest(recorded), 'terminal':recorded}
        with patch.object(TypedRoleHelper, 'call', return_value=terminal), \
             patch.object(host.ReviewRetirementHelper, 'retire') as retire:
            with self.assertRaisesRegex(Hold, 'retirement_terminal'):
                guard.retire_prefork(self.request)
            retire.assert_not_called()
        self.settle.assert_not_called()
