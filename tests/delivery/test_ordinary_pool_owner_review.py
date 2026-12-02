from dataclasses import asdict
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import time

from uif.handoff_store import Hold, digest
from uif.effect_authority import Lease
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import PreparedGuardedEvaluation
from uif.stokowski_cloudflare.ordinary_pool_owner_review import (
    OrdinaryPoolReviewOwner, OrdinaryPoolReviewTrust, lease_id,
)
from uif.stokowski_cloudflare.ordinary_native_source import NativeReviewPreparation
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody, verified_review_verdict
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
import test_ordinary_review_evidence as fixtures


class PoolOwnerReviewTest(unittest.TestCase):
    def setUp(self):
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp(); self.case = case
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name); self.workspace = root / 'workspace'; self.workspace.mkdir()
        self.custody = ReviewCustody(root / 'custody', case.reviewer, 883, 1000)
        pins = asdict(verified_review_verdict(self.custody, case.current, verdict=False)); del pins['accepted']
        original = digest({'schema':'uif.ordinary-review-run/1', 'signal':asdict(case.signal)})
        self.request = ReviewEvaluationRequest(original, digest(pins), case.signal, case.reviewer, 'd'*64)
        operations = root / 'operations'; operations.mkdir(mode=0o700)
        self.trust = OrdinaryPoolReviewTrust(os.geteuid(), root / 'pool', {},
            lambda: {'route':'installed'}, lambda: {'host':'readback'},
            {'memory_bytes':1, 'cpu_millis':1}, 'e'*64, 'd'*64, 883, operations)
        self.runner = {'slot':'2'*64, 'launch_sha256':'3'*64, 'lease_id':lease_id(self.request),
                       'role_policy_sha256':'e'*64}
        self.prepared = PreparedGuardedEvaluation(self.request, 883, '4'*64, '5'*64, '6'*64,
            'e'*64, str(self.workspace), str(root / 'attempt'), self.runner, digest(self.runner))
        self.preparation = NativeReviewPreparation(self.request, case.current, case.signal,
            case.signal.fence.source, digest(asdict(case.signal.fence.source)),
            NativeClaim(case.signal.project, case.signal.attempt_id, Lease(case.signal.fence, 1)),
            self.workspace, 'a'*64)
        self.calls = []

        class Pool:
            def __init__(inner, root, capacity): self.calls.append(('pool', root, capacity))
            def admit(inner, lease, binding, provider, host):
                self.calls.append(('admit', lease, binding, provider, host))
                return {'id':lease, 'binding':binding, 'fingerprint':digest(binding),
                        'status':'running', 'reused':False}
            def cancel(inner, lease): self.calls.append(('cancel', lease))
            def finish(inner, lease, stopped, outcome): self.calls.append(('finish', lease, stopped, outcome))
        self.Pool = Pool

    def owner(self):
        return OrdinaryPoolReviewOwner(custody=self.custody, trust=self.trust,
            record_root=self.workspace.parent / 'records', pool_class=self.Pool,
            prepare_launch=lambda preparation, lease, binding: self.prepared)

    def test_prepares_one_stable_admitted_original_and_recovers_it(self):
        owner = self.owner()
        self.assertEqual(owner.prepare(self.preparation), self.prepared)
        self.assertEqual(owner.lookup(self.request), self.prepared)
        self.assertEqual(owner.prepare(self.preparation), self.prepared)
        admitted = [item for item in self.calls if item[0] == 'admit']
        self.assertEqual(len(admitted), 1)
        self.assertEqual(admitted[0][1], lease_id(self.request))

    def test_authenticated_terminal_settles_capacity_but_not_a_reviewer_verdict(self):
        owner = self.owner(); owner.prepare(self.preparation)
        terminal = {'state': 'exited-clean', 'request': '3'*64, 'exit_code': 0}
        owner.settle(self.request, {
            'state':'exited-clean', 'request_sha256':'3'*64,
            'receipt_sha256':digest(terminal), 'exit_code':0, 'terminal':terminal})
        self.assertIn(('finish', lease_id(self.request), True, 'succeeded'), self.calls)

    def test_known_pool_admission_refusal_is_a_hold_without_a_retained_original(self):
        class AdmissionError(RuntimeError):
            pass

        class RefusingPool(self.Pool):
            def admit(inner, lease, binding, provider, host):
                raise AdmissionError('invalid_source_identity')

        owner = OrdinaryPoolReviewOwner(
            custody=self.custody, trust=self.trust,
            record_root=self.workspace.parent / 'records', pool_class=RefusingPool,
            prepare_launch=lambda preparation, lease, binding: self.prepared,
            admission_errors=(AdmissionError,))
        with self.assertRaisesRegex(Hold, 'ordinary_pool_review_pool_admission'):
            owner.prepare(self.preparation)
        self.assertIsNone(owner.lookup(self.request))
        self.assertNotIn(self.request.original_id, owner._fences)

    def test_unlisted_pool_error_is_not_masked_as_admission_hold(self):
        class BrokenPool(self.Pool):
            def admit(inner, lease, binding, provider, host):
                raise RuntimeError('unexpected')

        owner = OrdinaryPoolReviewOwner(
            custody=self.custody, trust=self.trust,
            record_root=self.workspace.parent / 'records', pool_class=BrokenPool,
            prepare_launch=lambda preparation, lease, binding: self.prepared,
            admission_errors=())
        with self.assertRaisesRegex(RuntimeError, 'unexpected'):
            owner.prepare(self.preparation)

    def test_actual_symphony_pool_accepts_exact_readonly_binding(self):
        source = Path('/opt/uif-stokowski/releases/2d2782862330fdc738ebce6d125a9e254ca80f44/capacity/symphony_capacity.py')
        if not source.is_file():
            self.skipTest('Requires the installed Foo Symphony Pool source')
        spec = importlib.util.spec_from_file_location('ordinary_pool_fixture', source)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        policy = {'symphony': {'provider_proof_ttl_seconds':60, 'max_concurrent_agents':2,
                  'provider_session_ceiling':2, 'cpu_budget_millis':2000,
                  'memory_budget_bytes':10_000, 'io_slots':2},
                  'host': {'cpu_reserve':0, 'memory_reserve_bytes':0, 'disk_reserve_bytes':0}}
        with TemporaryDirectory() as directory:
            pool = module.Pool(Path(directory), policy)
            binding = {'branch':'feature/ordinary-review', 'head':'a'*40, 'owner':'ordinary-reviewer',
                       'write_roots':[], 'resources':{'cpu_millis':1,'memory_bytes':1,'io_slots':1,'output_bytes':1},
                       'task_sha256':'b'*64, 'mode':'native-review-read-only',
                       'read_roots':[str(self.workspace.resolve())], 'source_sha256':'c'*64}
            admitted = pool.admit('ordinary-review-' + 'd'*64, binding,
                {'route':'codex-chatgpt','available':True,'checked_at':time.time(),'session_ceiling':1},
                {'cpu_millis':2000,'available_memory_bytes':10_000,'available_disk_bytes':10_000})
            self.assertEqual(admitted['fingerprint'], module.digest(binding))
            pool.finish(admitted['id'], True, 'failed')
            pool.finish(admitted['id'], True, 'failed')
