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
