"""Focused offline coverage for the ordinary-grant diagnostic proposal."""
from unittest.mock import patch

from tests.delivery.test_ordinary_grant_caller import FixedOrdinaryGrantTest
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable


class GrantDiagnosticsTest(FixedOrdinaryGrantTest):
    def setUp(self):
        super().setUp()
        target = 'uif.stokowski_cloudflare.ordinary_grant_caller.record_diagnostic'
        self.record = self.enterContext(patch(target))

    def events(self):
        return [(args[2], args[3], kwargs.get('operation'))
                for args, kwargs in self.record.call_args_list]

    def test_first_grant_observes_absence_then_publication_and_ack(self):
        self.assertEqual(self.caller(self.original), self.expected)
        operation = digest(self.original.body())
        self.assertIn(('absent', 'grant_initial_original_absent', operation), self.events())
        self.assertIn(('observed', 'grant_original_prepublish', operation), self.events())
        self.assertIn(('authenticated', 'grant_original_published', operation), self.events())
        self.assertIn(('authenticated', 'grant_acknowledged', operation), self.events())

    def test_transport_unknown_is_not_reported_as_absence(self):
        def unavailable(path, body=None, **kwargs):
            if path == '/v1/status':
                return self.status
            if path == '/v1/transition/original':
                raise AuthorityUnavailable('transport')
            raise AssertionError(path)
        self.transport.request = unavailable
        with self.assertRaises(AuthorityUnavailable):
            self.caller(self.original)
        self.assertIn(('unavailable', 'grant_initial_original_unknown', digest(self.original.body())), self.events())
        self.assertNotIn(('absent', 'grant_initial_original_absent', digest(self.original.body())), self.events())

    def test_enrollment_refusal_keeps_its_original_exception(self):
        self.status.update(coordinator_epoch=1, stopped=False, role='wrong')
        with self.assertRaises(Hold):
            self.caller.verify_enrolled_project('UIF', self.original.scope, self.original.source, 1)
        self.assertIn(('hold', 'grant_control_status_refused', self.events()[0][2]), self.events())
