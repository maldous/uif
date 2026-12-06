from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold, digest, wire
from uif.native_model_adapter import TurnKey
from uif.stokowski_cloudflare.ordinary_foo_review_guard import (
    FixedReviewGuard, TypedRoleHelper, observe_current_typed_native_review,
    observe_typed_native_review, observe_typed_review,
)
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
from uif.stokowski_native_guarded_review import GuardedNativeReviewRequest
import test_ordinary_review_evidence as fixtures


class FixedReviewGuardTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        slot = self.root / 'slot-1'; slot.mkdir()
        self.case = fixtures.OrdinaryReviewEvidenceTest(); self.case.setUp()
        self.request = ReviewEvaluationRequest('1'*64, '2'*64, self.case.signal,
                                               self.case.reviewer, '3'*64)
        self.launch = {'key': {'role':'review'}, 'slot':'slot-1', 'admission_sha256':'4'*64,
                       'request_sha256':'5'*64, 'projection_sha256':'6'*64,
                       'policy_sha256':'a'*64}
        self.manifest = {'workspace_sha256':'6'*64,
                         'artifacts':{'stdout.jsonl':'7'*64, 'stderr.log':'8'*64}}
        self.terminal = {'request':digest(self.launch), 'state':'exited-clean',
                         'output_sha256':digest(self.manifest)}
        for path, value in ((slot/'launch.json',self.launch), (slot/'terminal.json',self.terminal),
                            (slot/'manifest.json',self.manifest)):
            path.write_bytes(wire(value)); path.chmod(0o600)
        self.guard = FixedReviewGuard(self.root, 'a'*64, 'b'*64, 'c'*64, 'd'*64,
                                      {'runner':'protected'})
        self.runner = {'schema':'uif.foo-stock-review-guard/1','slot':'slot-1',
                       'launch_sha256':digest(self.launch),'lease_id':'lease1',
                       'terminal_path':str(slot/'terminal.json'),'manifest_path':str(slot/'manifest.json'),
                       'projection_sha256':'6'*64,'evaluator_session':'session1'}

    def test_reads_only_clean_exact_launch_terminal_and_manifest(self):
        proof = self.guard.projection(self.request, self.runner)
        self.assertEqual(proof.launch.launch_sha256, digest(self.launch))
        self.assertEqual(proof.stopped.terminal_sha256, digest(self.terminal))
        self.assertTrue(proof.stopped.no_write_scope_verified)

    def test_refuses_nonclean_or_unpinned_terminal(self):
        (self.root/'slot-1'/'terminal.json').write_bytes(wire({**self.terminal, 'state':'running'}))
        (self.root/'slot-1'/'terminal.json').chmod(0o600)
        with self.assertRaisesRegex(Exception, 'review_guard_projection'):
            self.guard.projection(self.request, self.runner)

    def test_typed_helper_is_controller_only(self):
        helper = TypedRoleHelper(Path('/usr/local/libexec/uif-typed-role-helper'), 'a'*64, os.geteuid()+1)
        with self.assertRaisesRegex(Exception, 'helper_principal'):
            helper.call('observe', '0'*64)

    def _native_proof(self, *, current):
        issue = self.case.signal.fence.scope.key.issue_id
        request = GuardedNativeReviewRequest(
            TurnKey(issue, 'independent-review', self.case.signal.run, 1, '1'*32, 'codex', 'model'),
            self.case.signal.scope_sha256, '3'*64, '4'*64, '5'*64, '6'*64, '7'*40, 'author-session',
            self.request.evaluator_profile_sha256, '9'*64, 'a'*64,
        )
        original_id = request.original() if current else self.request.original_id
        lease_id = 'ordinary-review-' + original_id if current else 'lease1'
        evaluation = request if current else self.request
        slot = digest({'schema':'uif-role-slot/2', 'lease_id':lease_id})
        launch = dict(self.launch, schema='uif-role-launch/3', role='review', slot=slot,
                      key={'original_id':original_id, 'issue_id':issue,
                           'intent_sha256':'b'*64, 'lease_id':lease_id})
        event = {'schema':'uif.ordinary-guarded-stock-report/1', 'request_sha256':digest(launch),
                 'evaluation_sha256':digest(asdict(evaluation)), 'thread_id':'reviewer-session',
                 'turn_id':'turn-1', 'native_review':{'request_sha256':digest(asdict(request)),
                                                     'candidate':request.candidate},
                 'report':{'verdict':'blocked', 'summary':'One unresolved finding',
                           'routing':{'candidate':request.candidate}}}
        manifest = dict(self.manifest, artifacts={**self.manifest['artifacts'],
                                                 'decision-event.json':digest(event)})
        terminal = dict(self.terminal, request=digest(launch), output_sha256=digest(manifest), exit_code=0)
        reply = {'request_sha256':digest(launch), 'state':'exited-clean', 'exit_code':0,
                 'receipt_sha256':digest(terminal), 'output_sha256':digest(manifest),
                 'ordinary_proof':{'launch':launch, 'terminal':terminal, 'manifest':manifest, 'event':event}}
        helper = TypedRoleHelper(Path('/usr/local/libexec/uif-typed-role-helper'), 'a'*64, os.geteuid()+1)
        return request, helper, dict(slot=slot, launch_sha256=digest(launch), lease_id=lease_id,
                                     role_policy_sha256='a'*64, reply=reply)

    def test_native_report_proof_is_bound_to_one_attempt_and_separate_from_verdict(self):
        request, helper, original = self._native_proof(current=False)
        event = original['reply']['ordinary_proof']['event']
        original['evaluation'] = self.request
        result = observe_typed_native_review(helper, native_request=request, **original)
        self.assertEqual(result.report, wire(event['report']).decode())
        self.assertEqual(result.evaluator_session_id, 'reviewer-session')
        with self.assertRaisesRegex(Hold, 'native_event'):
            observe_typed_native_review(helper, native_request=replace(
                request, turn=replace(request.turn, attempt=2)), **original)
        with self.assertRaisesRegex(Hold, 'decision_event'):
            observe_typed_review(helper, **original)
        event['report']['summary'] = 'Changed'
        with self.assertRaisesRegex(Hold, 'guard_proof'):
            observe_typed_native_review(helper, native_request=request, **original)

    def test_current_report_reads_only_its_retained_slot_without_a_legacy_evaluation(self):
        request, helper, original = self._native_proof(current=True)
        reply = original.pop('reply')
        with patch.object(TypedRoleHelper, 'call', return_value=reply) as call:
            result = observe_current_typed_native_review(helper, native_request=request, **original)
            call.assert_called_once_with('observe', original['slot'])
        self.assertEqual(result.request, request)
        self.assertEqual(result.evaluator_session_id, 'reviewer-session')
        self.assertEqual(result.report, wire(reply['ordinary_proof']['event']['report']).decode())
        with patch.object(TypedRoleHelper, 'call') as call:
            with self.assertRaisesRegex(Hold, 'native_original'):
                observe_current_typed_native_review(helper, native_request=replace(
                    request, turn=replace(request.turn, attempt=2)), **original)
            call.assert_not_called()

    def test_current_report_refuses_mismatched_request_and_custody(self):
        request, helper, original = self._native_proof(current=True)
        for changed in (replace(request, reviewer_profile_sha256='f'*64),
                        replace(request, candidate='f'*40),
                        replace(request, author_session_id='reviewer-session')):
            with self.subTest(request=changed), self.assertRaisesRegex(Hold, 'native_event'):
                observe_current_typed_native_review(helper, native_request=changed, **original)
        with self.assertRaisesRegex(Hold, 'native_launch'):
            observe_current_typed_native_review(helper, native_request=request,
                                                **{**original, 'role_policy_sha256':'f'*64})
        damaged = deepcopy(original)
        damaged['reply']['ordinary_proof']['terminal']['state'] = 'running'
        with self.assertRaisesRegex(Hold, 'guard_proof'):
            observe_current_typed_native_review(helper, native_request=request, **damaged)
