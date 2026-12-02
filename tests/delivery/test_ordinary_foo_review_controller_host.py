from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_foo_review_controller_host import (
    ControllerHostMaterial, PreparedControllerReview,
)
from uif.stokowski_cloudflare import ordinary_foo_review_controller_host as host
from uif.stokowski_cloudflare.ordinary_foo_review_guard import TypedRoleHelper
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import PreparedGuardedEvaluation
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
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
