from dataclasses import asdict, replace
import unittest

from uif.effect_authority import AuthorityIdentity, ClaimFence, Operation, Scope, SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
from uif.stokowski_cloudflare.ordinary_review_evidence import (
    AuthenticatedOrdinaryReview, ProtectedOrdinaryResult, resolve_ordinary_review,
)
from uif.stokowski_cloudflare.read_only_settlement import completion_digest


class OrdinaryReviewEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.reviewer = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'independent')
        key = LinearKey(*(f'00000000-0000-0000-0000-00000000000{i}' for i in range(1, 4)))
        self.fence = ClaimFence(Scope('repo-id', key),
            SourcePin('maldous/offmenu', 'refs/heads/develop', '1' * 40, '1' * 40, '2' * 40),
            'native', 2, 3, 'lease', 'authority', 'a' * 64, 'b' * 64)
        self.native_id = digest({'kind': 'uif.native-codex-turn/1', 'issue_id': key.issue_id, 'attempt_id': 'attempt'})
        self.intent = {'schema': 'uif.native-codex-intent/1', 'fence': asdict(self.fence),
                       'attempt_id': 'attempt', 'original_id': self.native_id, 'route': {'kind': 'stock-codex'}}
        self.result = {'schema': 'uif.native-codex-result/1', 'intent_sha256': digest(self.intent),
                       'status': 'succeeded', 'result_text': 'original answer'}
        self.proofs({'kind': 'suppressed'})

    def proofs(self, disposition, operation=None):
        completion = completion_digest(fence=self.fence, attempt_id='attempt', run=7,
            intent_sha256=digest(self.intent), result_sha256=digest(self.result), report_disposition=disposition)
        self.signal = OrdinaryCompletionSignal('OffMenu', self.fence, 'attempt', 'c' * 64,
                                              'd' * 64, 'e' * 64, 7, completion)
        self.current = ProtectedOrdinaryResult(self.signal, self.native_id, wire(self.intent),
            wire(self.result), 'original answer', operation, disposition['kind'])
        self.approval = AuthenticatedOrdinaryReview(self.reviewer, self.signal, self.native_id,
            digest(self.intent), digest(self.result), digest(disposition), True)

    def resolve(self, signal=None):
        return resolve_ordinary_review(signal or self.signal, resolve_current=lambda _: self.current,
            resolve_approval=lambda _: self.approval, reviewer_identity=self.reviewer)

    def test_exact_review_and_recovery_identical(self):
        reviewed = self.resolve()
        self.assertEqual(reviewed[:2], ('OffMenu', self.signal.scope_sha256))
        self.assertEqual(reviewed[2].request()[1], self.signal.completion_sha256)
        self.assertEqual(reviewed, self.resolve())

    def test_refuse_same_actor_or_absent_approval(self):
        reviewer = self.reviewer
        self.reviewer = replace(reviewer, session_id=self.fence.owner_session)
        with self.assertRaises(Hold):
            self.resolve()
        self.reviewer = reviewer
        for approval in (None, replace(self.approval, accepted=False),
                         replace(self.approval, reviewer=replace(reviewer, session_id='other'))):
            self.approval = approval
            with self.assertRaises(Hold):
                self.resolve()

    def test_refuse_stale_signal_source_run_grant_and_changed_exact_bytes(self):
        for change in ({'fence': replace(self.fence, generation=4)}, {'run': 8},
                       {'grant_sha256': 'f' * 64}, {'scope_sha256': 'f' * 64}):
            with self.assertRaises(Hold):
                self.resolve(replace(self.signal, **change))
        self.current = replace(self.current, result_raw=wire({**self.result, 'result_text': 'tampered'}))
        with self.assertRaises(Hold):
            self.resolve()

    def test_exact_absence_not_unknown_or_changed(self):
        original = digest({'attempt': 'attempt', 'issue': self.fence.scope.key.issue_id,
                           'slot': '_publish_run_report', 'kind': 'comment'})
        operation = Operation(self.fence, original, 'f' * 64)
        self.proofs({'kind': 'exact-original-absent', 'operation_sha256': digest(asdict(operation))}, operation)
        self.assertEqual(self.resolve()[2].report_operation, operation)
        self.current = replace(self.current, report_disposition='unknown')
        with self.assertRaises(Hold):
            self.resolve()
        self.current = replace(self.current, report_disposition='exact-original-absent',
                               report_operation=replace(operation, original_id='other'))
        with self.assertRaises(Hold):
            self.resolve()

    def test_no_notice_and_hash_of_unaccepted_result_do_not_approve(self):
        current = self.current
        self.current = replace(current, retained_signal=None)
        with self.assertRaises(Hold):
            self.resolve()
        self.current = current
        self.approval = replace(self.approval, result_sha256='f' * 64)
        with self.assertRaises(Hold):
            self.resolve()
