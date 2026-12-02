"""Offline regression coverage for advisory authority-unavailable damping."""
from contextlib import ExitStack
from dataclasses import asdict
from threading import Event, Thread
import unittest
from unittest.mock import patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.remote_authority import (
    AccessTransport, AuthorityUnavailable, RemoteAuthority,
)


OWNER = AuthorityIdentity('realm', 'a' * 64, 'b' * 64, 'native-session')


class Reply:
    def __init__(self, status, body, *, headers=None):
        self.status = status
        self.body = body
        self.headers = headers or {'Content-Type': 'application/json'}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, _limit=None):
        return self.body


class Connection:
    def __init__(self, replies, requests):
        self._replies = replies
        self._requests = requests

    def request(self, method, path, **kwargs):
        self._requests.append((method, path, kwargs))

    def getresponse(self):
        return self._replies.pop(0)

    def close(self):
        pass


class AdvisoryObservationTest(unittest.TestCase):
    def setUp(self):
        self.now = [10.0]
        self.replies = []
        self.requests = []
        self.transport = AccessTransport('https://authority.example', '/unused',
                                         monotonic_clock=lambda: self.now[0])
        self.stack = ExitStack()
        self.stack.enter_context(patch(
            'uif.stokowski_cloudflare.remote_authority.protected_record',
            return_value={'client_id': 'fixture-id', 'client_secret': 'fixture-secret'}))
        self.stack.enter_context(patch(
            'uif.stokowski_cloudflare.remote_authority.HTTPSConnection',
            side_effect=lambda *_args, **_kwargs: Connection(self.replies, self.requests)))

    def tearDown(self):
        self.stack.close()

    def unavailable(self, retry_after=None):
        headers = {'Content-Type': 'application/json'}
        if retry_after is not None:
            headers['Retry-After'] = retry_after
        return Reply(503, wire({'error': 'authority_unavailable'}), headers=headers)

    def test_typed_503_fans_out_to_local_fail_closed_observers_without_new_requests(self):
        self.replies.append(self.unavailable('120'))
        with self.transport.advisory_observation():
            with self.assertRaisesRegex(AuthorityUnavailable, 'authority_advisory_unavailable'):
                self.transport.request('/v1/status')
        for _ in range(3):
            with self.assertRaisesRegex(AuthorityUnavailable, 'authority_advisory_observation_cooldown'):
                with self.transport.advisory_observation():
                    self.transport.request('/v1/status')
        self.assertEqual([path for _, path, _ in self.requests], ['/v1/status'])

    def test_already_open_observer_stops_before_its_next_read_when_peer_arms_circuit(self):
        entered, release = Event(), Event()
        outcome = []

        def already_open():
            with self.transport.advisory_observation():
                entered.set()
                release.wait()
                try:
                    self.transport.request('/v1/project/read', {'project': 'UIF'})
                except AuthorityUnavailable as error:
                    outcome.append(str(error))

        worker = Thread(target=already_open)
        worker.start()
        self.assertTrue(entered.wait(1))
        self.replies.append(self.unavailable())
        with self.transport.advisory_observation():
            with self.assertRaises(AuthorityUnavailable):
                self.transport.request('/v1/status')
        release.set()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcome, ['authority_advisory_observation_cooldown'])
        self.assertEqual([path for _, path, _ in self.requests], ['/v1/status'])

    def test_one_recovery_probe_reopens_only_after_remote_status_validation(self):
        self.replies.append(self.unavailable())
        with self.transport.advisory_observation():
            with self.assertRaises(AuthorityUnavailable):
                self.transport.request('/v1/status')
        self.now[0] += 61
        with self.transport.advisory_observation() as recovery_probe:
            self.assertTrue(recovery_probe)
            with self.assertRaisesRegex(AuthorityUnavailable, 'authority_advisory_recovery_probe_active'):
                with self.transport.advisory_observation():
                    self.transport.request('/v1/status')
        self.replies.append(Reply(200, wire(dict(asdict(OWNER), stopped=False, role='native',
                                                  coordinator_epoch=1, lease_seconds=300,
                                                  installation_sha256='3' * 64,
                                                  commissioned_sha256='3' * 64))))
        remote = RemoteAuthority(self.transport, native=OWNER, quota_issuer=None, route=None,
                                 repository_id='repository', workspace_id='workspace', project_id='project')
        with remote.advisory_observation() as status:
            self.assertEqual(status['role'], 'native')
            with self.assertRaisesRegex(Hold, 'authority_advisory_read_scope'):
                self.transport.request('/v1/claim', {'unexpected': 'write'})
        self.replies.append(Reply(200, wire({})))
        self.transport.request('/v1/claim', {'exact': 'mutation'})
        self.assertEqual([path for _, path, _ in self.requests],
                         ['/v1/status', '/v1/status', '/v1/claim'])

    def test_transports_are_independent(self):
        other = AccessTransport('https://authority.example', '/unused', monotonic_clock=lambda: self.now[0])
        self.replies.append(self.unavailable())
        with self.transport.advisory_observation():
            with self.assertRaises(AuthorityUnavailable):
                self.transport.request('/v1/status')
        self.replies.append(Reply(200, wire({})))
        with other.advisory_observation():
            self.assertEqual(other.request('/v1/status'), {})
        with self.assertRaises(AuthorityUnavailable):
            with self.transport.advisory_observation():
                self.transport.request('/v1/status')

    def test_generic_503_does_not_open_the_advisory_circuit(self):
        self.replies.extend([
            Reply(503, wire({'error': 'access_denied'})),
            Reply(200, wire({})),
        ])
        with self.transport.advisory_observation():
            with self.assertRaisesRegex(Hold, 'authority_http_503'):
                self.transport.request('/v1/status')
        with self.transport.advisory_observation():
            self.assertEqual(self.transport.request('/v1/status'), {})

    def test_retry_after_zero_still_requires_a_positive_observer_interval(self):
        self.replies.append(self.unavailable('0'))
        with self.transport.advisory_observation():
            with self.assertRaises(AuthorityUnavailable):
                self.transport.request('/v1/status')
        with self.assertRaisesRegex(AuthorityUnavailable, 'authority_advisory_observation_cooldown'):
            with self.transport.advisory_observation():
                self.transport.request('/v1/status')
        self.now[0] += 1
        with self.transport.advisory_observation() as recovery_probe:
            self.assertTrue(recovery_probe)

    def test_late_shorter_retry_after_cannot_shorten_existing_not_before(self):
        # Both scopes existed before either reply.  Their exact 503 responses
        # arrive in the opposite order to their Retry-After durations.
        with self.transport.advisory_observation():
            with self.transport.advisory_observation():
                self.assertTrue(self.transport._record_advisory_unavailable(self.unavailable('120')))
            self.assertTrue(self.transport._record_advisory_unavailable(self.unavailable('1')))
        self.now[0] += 2
        with self.assertRaisesRegex(AuthorityUnavailable, 'authority_advisory_observation_cooldown'):
            with self.transport.advisory_observation():
                self.transport.request('/v1/status')
        self.now[0] += 118
        with self.transport.advisory_observation() as recovery_probe:
            self.assertTrue(recovery_probe)


if __name__ == '__main__':
    unittest.main()
