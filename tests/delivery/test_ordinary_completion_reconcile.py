from dataclasses import replace
import unittest

from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
from uif.stokowski_cloudflare.ordinary_completion_reconcile import bind_completion_reconciliation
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
