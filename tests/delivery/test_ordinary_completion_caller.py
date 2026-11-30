from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from uif.effect_authority import AuthorityIdentity, ClaimFence, Operation, Scope, SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.ordinary_completion_caller import (
    FixedOrdinaryCompletionCaller, ReviewedOrdinaryCompletion,
)
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable

ROUTE = '/v1/completion/ordinary/attest'
OBSERVE = '/v1/transition/original'


class FixedOrdinaryCompletionTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.identity = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'control')
        self.installation = 'c' * 64
        key = LinearKey(*(f'00000000-0000-0000-0000-00000000000{i}' for i in range(1, 4)))
        self.fence = ClaimFence(Scope('repo-id', key),
            SourcePin('maldous/offmenu', 'refs/heads/develop', '1' * 40, '1' * 40, '2' * 40),
            'native', 2, 3, 'lease', 'authority', 'a' * 64, 'b' * 64)
        intent = {'schema': 'uif.native-codex-intent/1', 'fence': asdict(self.fence),
                  'attempt_id': 'attempt', 'original_id': 'effect', 'route': {'kind': 'stock-codex'}}
        result = {'schema': 'uif.native-codex-result/1', 'intent_sha256': digest(intent),
                  'status': 'succeeded', 'result_text': 'original answer'}
        self.original = ReviewedOrdinaryCompletion('settle-1', self.fence, 'attempt',
            'claim-1', 'd' * 64, 7, 'effect', wire(intent), wire(result), result['result_text'],
            digest(intent), digest(result), None, digest({'kind': 'suppressed'}))
        self.calls = []
        self.status = {**asdict(self.identity), 'role': 'control', 'stopped': False,
            'coordinator_epoch': 2, 'installation_sha256': self.installation,
            'commissioned_sha256': self.installation}
        self.known = None
        self.submit = lambda: self.expected
        self.resolver = Mock(side_effect=lambda: self.original)
        self.transport = AccessTransport('https://authority.example.com', '/private/never-read')
        self.transport.request = self.request

    @property
    def expected(self):
        return {'completion': {'fence': asdict(self.fence), 'accepted': True,
                               'receipt_sha256': self.original.request()[1]}}

    def caller(self):
        return FixedOrdinaryCompletionCaller(self.transport, control_identity=self.identity,
            installation_sha256=self.installation, original_directory=self.directory,
            resolve_reviewed_original=self.resolver)

    def request(self, path, body=None, **kwargs):
        self.calls.append(path)
        if path == '/v1/status':
            return self.status
        if path == OBSERVE:
            self.assertEqual(body, {'installation_sha256': self.installation,
                'session_id': self.identity.session_id, 'request_id': self.original.request_id})
            self.assertEqual(kwargs, {'allow_absent': True})
            return self.known
        self.assertEqual(path, ROUTE)
        self.assertEqual(body, self.original.request()[0])
        self.assertTrue((self.directory / 'ordinary-completion.original').is_file())
        return self.submit()

    def test_lost_ack_after_commit_observes_even_if_mutable_resolver_is_gone(self):
        def lost():
            self.known = self.expected
            raise AuthorityUnavailable('lost')
        self.submit = lost
        self.assertEqual(self.caller()(), self.expected)
        self.status['stopped'] = True
        self.resolver.side_effect = AssertionError('recovery must not consult mutable source')
        self.assertEqual(self.caller()(), self.expected)
        self.assertEqual(self.calls, [OBSERVE, '/v1/status', ROUTE, OBSERVE, OBSERVE])

    def test_unknown_reservation_never_resends(self):
        self.submit = Mock(side_effect=AuthorityUnavailable('lost'))
        for _ in range(2):
            with self.assertRaisesRegex(AuthorityUnavailable, 'original_outcome_unknown'):
                self.caller()()
        self.submit.assert_called_once()
        self.resolver.assert_called_once()

    def test_exact_frozen_report_and_independent_verified_bytes(self):
        report = Operation(self.fence, digest({'attempt': 'attempt', 'issue': self.fence.scope.key.issue_id,
            'slot': '_publish_run_report', 'kind': 'comment'}), 'e' * 64)
        self.original = replace(self.original, report_operation=report,
            accepted_report_sha256=digest({'kind': 'exact-original-absent',
                                           'operation_sha256': digest(asdict(report))}))
        self.assertEqual(self.caller()(), self.expected)

    def test_stale_control_epoch_and_changed_review_never_send(self):
        good = self.original
        self.original = replace(good, accepted_intent_sha256='0' * 64)
        with self.assertRaisesRegex(Hold, 'reviewed_bytes_changed'):
            self.caller()()
        self.assertFalse(self.calls)
        self.original = good
        self.status['coordinator_epoch'] = 3
        with self.assertRaisesRegex(Hold, 'control_status_changed'):
            self.caller()()
        self.assertNotIn(ROUTE, self.calls)
        self.assertFalse(any(self.directory.iterdir()))
