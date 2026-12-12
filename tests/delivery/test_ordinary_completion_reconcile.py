from dataclasses import replace
import unittest

from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
from uif.stokowski_cloudflare.ordinary_completion_reconcile import (
    CompletionReconcileOutcome, bind_completion_reconciliation,
    bind_reviewer_verdict_wake_receiver,
)
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewerVerdictRetainedEvent
from uif.handoff_store import Hold, digest
import test_ordinary_completion_caller as fixture


class CompletionReconcileTest(unittest.TestCase):
    def setUp(self):
        self.fixed = fixture.FixedOrdinaryCompletionTest()
        self.fixed.setUp()
        self.addCleanup(self.fixed.doCleanups)
        self.root = self.fixed.directory
        original = self.fixed.original
        self.signal = OrdinaryCompletionSignal('OffMenu', original.fence, original.attempt_id,
            original.claim_request_id, original.grant_sha256, 'e' * 64, original.run, original.request()[1])
        self.reviews = []
        self.selected = (self.signal.project, self.signal.scope_sha256, original)
        self.reconcile = bind_completion_reconciliation(root=self.root, transport=self.fixed.transport,
            control_identity=self.fixed.identity, installation_sha256=self.fixed.installation,
            projects=('OffMenu', 'UIF'), resolve_reviewed=self.review)
        # This validates protocol payloads through the real caller while allowing
        # the private journal to live in the scope-keyed completion subdirectory.
        self.fixed.transport.request = self.request

    def review(self, signal):
        self.reviews.append(signal)
        return self.selected

    def request(self, path, body=None, **kwargs):
        if path == fixture.ROUTE:
            self.fixed.calls.append(path)
            self.assertEqual(body, self.fixed.original.request()[0])
            self.assertEqual(len(list(self.root.glob('*/ordinary-completion.original'))), 1)
            return self.fixed.submit()
        return self.fixed.request(path, body, **kwargs)

    def test_recover_after_native_notice_reserved_before_transport_and_after_late_review(self):
        # The lifecycle has the exact notice even though native never delivered it.
        selected, self.selected = self.selected, None
        self.assertEqual(self.reconcile([self.signal])[0].status, 'awaiting-review')
        self.assertEqual(self.fixed.calls, [])
        self.selected = selected
        self.assertEqual(self.reconcile([self.signal])[0].status, 'accepted')
        self.fixed.known = self.fixed.expected
        self.selected = None
        self.assertEqual(self.reconcile([self.signal])[0].status, 'accepted')
        self.assertEqual(self.fixed.calls.count(fixture.ROUTE), 1)
        self.assertEqual(len(self.reviews), 2)

    def test_crash_after_control_reservation_never_resends_and_unrelated_issue_proceeds(self):
        class Crash(Exception):
            pass
        self.fixed.submit = lambda: (_ for _ in ()).throw(Crash())
        with self.assertRaises(Crash):
            self.reconcile([self.signal])
        self.assertEqual(self.fixed.calls.count(fixture.ROUTE), 1)
        other = replace(self.signal, project='UIF', attempt_id='another', claim_request_id='separate')
        self.selected = None
        outcomes = self.reconcile([self.signal, other])
        self.assertEqual([x.status for x in outcomes], ['held', 'awaiting-review'])
        self.assertEqual(self.reviews, [self.signal, other])
        self.fixed.known = self.fixed.expected
        self.assertEqual(self.reconcile([self.signal])[0].status, 'accepted')
        self.assertEqual(self.fixed.calls.count(fixture.ROUTE), 1)

    def test_absent_owner_root_is_not_first_send(self):
        root = self.root / 'missing'
        reconcile = bind_completion_reconciliation(root=root, transport=self.fixed.transport,
            control_identity=self.fixed.identity, installation_sha256=self.fixed.installation,
            projects=('OffMenu',), resolve_reviewed=self.review)
        self.assertEqual(reconcile([self.signal])[0].status, 'held')
        self.assertEqual(self.fixed.calls, [])
        self.assertEqual(self.reviews, [])

    def test_retirement_holds_uif_recovery_and_keeps_peer_eligible(self):
        subject = replace(self.signal, project='UIF', attempt_id='another', claim_request_id='separate')
        with unittest.mock.patch('uif.stokowski_cloudflare.ordinary_completion_reconcile.shared_retirement_fence',
                                 side_effect=Hold('foo_retirement_fence_busy')):
            outcomes = self.reconcile((subject, self.signal))
        self.assertEqual([item.status for item in outcomes], ['held', 'accepted'])
        self.assertEqual(self.reviews, [self.signal])
        self.assertEqual(self.fixed.calls.count(fixture.ROUTE), 1)

    def test_verified_control_completion_emits_non_authoritative_wake(self):
        events = []
        reconcile = bind_completion_reconciliation(root=self.root, transport=self.fixed.transport,
            control_identity=self.fixed.identity, installation_sha256=self.fixed.installation,
            projects=('OffMenu', 'UIF'), resolve_reviewed=self.review,
            on_retained_completion=events.append)
        self.fixed.transport.request = self.request
        self.assertEqual(reconcile([self.signal])[0].status, 'accepted')
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].signal, self.signal)
        self.assertEqual(events[0].completion_sha256, self.signal.completion_sha256)

    def test_completion_wake_outage_preserves_verified_outcome(self):
        reconcile = bind_completion_reconciliation(root=self.root, transport=self.fixed.transport,
            control_identity=self.fixed.identity, installation_sha256=self.fixed.installation,
            projects=('OffMenu', 'UIF'), resolve_reviewed=self.review,
            on_retained_completion=lambda _: (_ for _ in ()).throw(OSError('wake unavailable')))
        self.fixed.transport.request = self.request
        self.assertEqual(reconcile([self.signal])[0].status, 'accepted')
        self.assertEqual(self.fixed.calls.count(fixture.ROUTE), 1)

    def test_reviewer_wake_receiver_reconciles_exact_signal_without_treating_event_as_verdict(self):
        expected = CompletionReconcileOutcome(self.signal, 'awaiting-review')
        reconcile = unittest.mock.Mock(return_value=(expected,))
        receive = bind_reviewer_verdict_wake_receiver(reconcile=reconcile)
        event = ReviewerVerdictRetainedEvent(self.signal, digest({'event': 'review'}))
        self.assertIs(receive(event), expected)
        reconcile.assert_called_once_with((self.signal,))
