from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from uif.effect_authority import AuthorityIdentity, Scope, SourcePin
from uif.handoff_store import Hold, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.ordinary_grant_caller import (
    FirstOrdinaryGrant, FixedOrdinaryGrantCaller, MorganDispatch,
)
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable


class FixedOrdinaryGrantTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.identity = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'control')
        self.installation = 'c' * 64
        key = LinearKey(*(f'00000000-0000-0000-0000-00000000000{i}' for i in range(1, 4)))
        self.original = FirstOrdinaryGrant('grant-1', Scope('repo-id', key),
            SourcePin('maldous/offmenu', 'refs/heads/develop', '1' * 40, '1' * 40, '2' * 40),
            'native', 'attempt-1', 'd' * 64, 1800000000, 'e' * 64, 8192)
        self.expected = {'grant_sha256': digest(self.original.body()['grant'])}
        self.calls = []
        self.status = {**asdict(self.identity), 'role': 'control',
            'installation_sha256': self.installation, 'commissioned_sha256': self.installation}
        self.known = None
        self.submit = lambda: self.expected
        self.transport = AccessTransport('https://authority.example.com', '/private/never-read')
        self.transport.request = self.request
        self.caller = FixedOrdinaryGrantCaller(self.transport, control_identity=self.identity,
            installation_sha256=self.installation, original_directory=self.directory)

    def request(self, path, body=None, **kwargs):
        self.calls.append(path)
        if path == '/v1/status':
            return self.status
        if path == '/v1/transition/original':
            self.assertEqual(body, {'installation_sha256': self.installation,
                'session_id': self.identity.session_id, 'request_id': self.original.request_id})
            self.assertEqual(kwargs, {'allow_absent': True})
            return self.known
        self.assertEqual(path, '/v1/grant')
        self.assertEqual(body, self.original.body())
        self.assertIsNone(body['previous_sha256'])
        self.assertFalse(body['grant']['allow_comments'])
        self.assertFalse(body['grant']['allow_uploads'])
        self.assertTrue((self.directory / 'ordinary-grant.original').is_file())
        return self.submit()

    def test_verified_first_send_and_repeat_observe(self):
        self.assertEqual(self.caller(self.original), self.expected)
        self.known = self.expected
        self.assertEqual(self.caller(self.original), self.expected)
        self.assertEqual(self.calls, ['/v1/status', '/v1/transition/original', '/v1/grant',
                                     '/v1/transition/original'])

    def test_exact_worker_session_set_is_canonicalized_into_grant_and_retention(self):
        original = replace(self.original, worker_sessions=('native', 'morgan'))
        self.assertEqual(original.worker_sessions, ('morgan', 'native'))
        body = original.body()['grant']
        self.assertEqual(body['sessions'], ['morgan', 'native'])
        self.assertEqual(body['result_retention']['readers'], ['morgan', 'native'])

    def test_worker_session_set_requires_a_primary_member_and_has_no_control_identity(self):
        with self.assertRaisesRegex(Hold, 'ordinary_grant_worker_sessions'):
            replace(self.original, worker_sessions=())
        with self.assertRaisesRegex(Hold, 'ordinary_grant_worker_sessions'):
            replace(self.original, worker_sessions=('native', 'native'))
        with self.assertRaisesRegex(Hold, 'ordinary_grant_worker_sessions'):
            replace(self.original, worker_sessions=('morgan',))
        control_selected = replace(self.original, worker_sessions=('native', self.identity.session_id))
        with self.assertRaisesRegex(Hold, 'ordinary_grant_original_required'):
            self.caller(control_selected)

    def test_morgan_selection_emits_the_retained_dispatch_only_for_enrolled_session(self):
        dispatch = MorganDispatch('f' * 64, 'morgan')
        original = replace(self.original, worker_sessions=('native', 'morgan'), morgan_dispatch=dispatch)
        self.assertEqual(original.body()['morgan_dispatch'],
                         {'dispatch_id': 'f' * 64, 'session_id': 'morgan'})
        with self.assertRaisesRegex(Hold, 'ordinary_grant_morgan_dispatch'):
            replace(self.original, morgan_dispatch=dispatch)

    def test_existing_original_is_not_sent(self):
        self.known = self.expected
        self.assertEqual(self.caller(self.original), self.expected)
        self.assertNotIn('/v1/grant', self.calls)

    def test_wrong_role_cannot_send(self):
        self.status['role'] = 'morgan'
        with self.assertRaisesRegex(Hold, 'ordinary_grant_control_status_changed'):
            self.caller(self.original)
        self.assertEqual(self.calls, ['/v1/status'])

    def test_lost_reply_observes_same_original(self):
        def lost():
            self.known = self.expected
            raise AuthorityUnavailable('lost')
        self.submit = lost
        self.assertEqual(self.caller(self.original), self.expected)
        self.assertEqual(self.calls.count('/v1/grant'), 1)

    def test_missing_receipt_and_altered_input_cannot_reopen_send(self):
        def lost():
            raise AuthorityUnavailable('lost')
        self.submit = lost
        for _ in range(2):
            with self.assertRaisesRegex(AuthorityUnavailable, 'ordinary_grant_original_outcome_unknown'):
                self.caller(self.original)
        self.assertEqual(self.calls.count('/v1/grant'), 1)
        with self.assertRaisesRegex(Hold, 'ordinary_grant_original_changed'):
            self.caller(replace(self.original, attempt_id='attempt-other'))

    def test_restarted_observer_never_sends_or_reconstructs_an_original(self):
        args = {'request_id':self.original.request_id, 'expected_grant_sha256':self.expected['grant_sha256']}
        with self.assertRaisesRegex(Hold, 'original_unretained'):
            self.caller.observe_retained(**args)
        self.assertFalse(self.calls)
        def lost():
            raise AuthorityUnavailable('lost')
        self.submit = lost
        with self.assertRaises(AuthorityUnavailable):
            self.caller(self.original)
        fresh = FixedOrdinaryGrantCaller(self.transport, control_identity=self.identity,
            installation_sha256=self.installation, original_directory=self.directory)
        with self.assertRaisesRegex(AuthorityUnavailable, 'original_outcome_unknown'):
            fresh.observe_retained(**args)
        self.known = self.expected
        self.assertEqual(fresh.observe_retained(**args), self.expected)
        with self.assertRaisesRegex(Hold, 'original_changed'):
            fresh.observe_retained(**{**args, 'request_id':'different'})
        with self.assertRaisesRegex(Hold, 'original_changed'):
            fresh.observe_retained(**{**args, 'expected_grant_sha256':'0'*64})
        self.assertEqual(self.calls.count('/v1/grant'), 1)

    def test_unverified_grant_receipt(self):
        self.submit = lambda: {'grant_sha256': '0' * 64}
        with self.assertRaisesRegex(Hold, 'ordinary_grant_receipt_unverified'):
            self.caller(self.original)
