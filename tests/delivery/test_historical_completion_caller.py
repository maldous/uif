from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from uif.effect_authority import AuthorityIdentity, ClaimFence, Operation, Scope, SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.historical_completion_caller import (
    FixedHistoricalCompletionCaller, ReviewedHistoricalCompletion,
)
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable


class FixedHistoricalCompletionTest(unittest.TestCase):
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
        self.original = ReviewedHistoricalCompletion('settle-1', self.fence, 'attempt',
            'claim-1', 'd' * 64, 7, 'effect', wire(intent), wire(result), result['result_text'],
            digest(intent), digest(result), None, digest({'kind': 'suppressed'}))
        self.calls = []
        self.status = {**asdict(self.identity), 'role': 'control', 'stopped': False,
            'coordinator_epoch': 2, 'installation_sha256': self.installation,
            'commissioned_sha256': self.installation}
        self.known = None
        self.proof = lambda body: {'no_write': True, 'historical_binding_sha256': digest({
            'schema': 'uif.historical-no-write-claim/1', **body})}
        self.submit = lambda: self.expected
        self.transport = AccessTransport('https://authority.example.com', '/private/never-read')
        self.transport.request = self.request

    @property
    def expected(self):
        return {'completion': {'fence': asdict(self.fence), 'accepted': True,
                               'receipt_sha256': self.original.request()[1]}}

    def caller(self):
        return FixedHistoricalCompletionCaller(self.transport, control_identity=self.identity,
            installation_sha256=self.installation, original_directory=self.directory,
            resolve_reviewed_original=lambda: self.original)

    def request(self, path, body=None, **kwargs):
        self.calls.append(path)
        if path == '/v1/status':
            return self.status
        if path == '/v1/transition/original':
            self.assertEqual(body, {'installation_sha256': self.installation,
                'session_id': self.identity.session_id, 'request_id': self.original.request_id})
            self.assertEqual(kwargs, {'allow_absent': True})
            return self.known
        if path == '/v1/claim/historical':
            self.assertEqual(body, {k: self.original.request()[0][k]
                for k in ('fence', 'attempt_id', 'claim_request_id', 'grant_sha256')})
            return self.proof(body)
        self.assertEqual(path, '/v1/completion/historical/attest')
        self.assertEqual(body, self.original.request()[0])
        self.assertTrue((self.directory / 'historical-completion.original').is_file())
        return self.submit()

    def test_attest_once_then_observe_after_restart_even_if_stopped(self):
        self.assertEqual(self.caller()(), self.expected)
        self.known = self.expected
        self.status['stopped'] = True
        self.assertEqual(self.caller()(), self.expected)
        self.assertEqual(self.calls, ['/v1/status', '/v1/transition/original', '/v1/claim/historical',
                                     '/v1/completion/historical/attest', '/v1/transition/original'])

    def test_bound_exact_report(self):
        report = Operation(self.fence, digest({'attempt': 'attempt', 'issue': self.fence.scope.key.issue_id,
            'slot': '_publish_run_report', 'kind': 'comment'}), 'e' * 64)
        self.original = replace(self.original, report_operation=report,
            accepted_report_sha256=digest({'kind': 'exact-original-absent',
                                           'operation_sha256': digest(asdict(report))}))
        self.assertEqual(self.caller()(), self.expected)

    def test_bad_proof_never_reserves_or_attests(self):
        self.proof = lambda _: {'no_write': True, 'historical_binding_sha256': '0' * 64}
        with self.assertRaisesRegex(Hold, 'claim_proof_unverified'):
            self.caller()()
        self.assertFalse(any(self.directory.iterdir()))
        self.assertNotIn('/v1/completion/historical/attest', self.calls)

    def test_lost_reply_observed_or_held_never_resent(self):
        def lost():
            raise AuthorityUnavailable('lost')
        self.submit = lost
        for _ in range(2):
            with self.assertRaisesRegex(AuthorityUnavailable, 'original_outcome_unknown'):
                self.caller()()
        self.known = self.expected
        self.assertEqual(self.caller()(), self.expected)
        self.assertEqual(self.calls.count('/v1/completion/historical/attest'), 1)

    def test_unverified_ack_never_succeeds(self):
        self.submit = lambda: {'completion': {'accepted': 'yes'}}
        with self.assertRaisesRegex(AuthorityUnavailable, 'original_outcome_unknown'):
            self.caller()()

    def test_reject_stale_epoch_and_altered_reviews(self):
        self.status['coordinator_epoch'] = 3
        with self.assertRaisesRegex(Hold, 'control_status_changed'):
            self.caller()()
        self.assertEqual(self.calls, ['/v1/status'])
        self.original = replace(self.original, accepted_result_sha256='0' * 64)
        with self.assertRaisesRegex(Hold, 'reviewed_bytes_changed'):
            self.caller()()
        self.assertEqual(self.calls, ['/v1/status'])

    def test_existing_receiver_receipt_does_not_resend(self):
        self.known = self.expected
        self.assertEqual(self.caller()(), self.expected)
        self.assertEqual(self.calls, ['/v1/status', '/v1/transition/original'])

    def test_same_journal_cannot_be_used_for_altered_request(self):
        self.caller()()
        self.original = replace(self.original, run=8)
        with self.assertRaisesRegex(Hold, 'original_changed'):
            self.caller()()
        self.assertEqual(self.calls.count('/v1/completion/historical/attest'), 1)
