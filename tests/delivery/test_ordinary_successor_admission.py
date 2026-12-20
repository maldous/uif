from dataclasses import asdict
import unittest

from uif.effect_authority import AuthorityIdentity, ClaimFence, Completion, Lease, Scope, SourcePin
from uif.handoff_store import Hold, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.ordinary_grant_caller import FixedOrdinaryGrantCaller
from uif.stokowski_cloudflare.ordinary_successor_admission import (
    ReleasedOrdinaryPredecessor, prepare_reclaimed_ordinary_admission,
)
from uif.stokowski_cloudflare.remote_authority import AccessTransport
from uif.stokowski_cloudflare.remote_authority import RemoteAuthority


class OrdinarySuccessorAdmissionTest(unittest.TestCase):
    def setUp(self):
        self.control = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'control')
        self.native = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'native')
        self.scope = Scope('repo-id', LinearKey('00000000-0000-4000-8000-000000000001',
            '00000000-0000-4000-8000-000000000002', '00000000-0000-4000-8000-000000000003'))
        self.old_source = SourcePin('maldous/uif', 'develop', '1' * 40, '1' * 40, '1' * 40)
        self.new_source = SourcePin('maldous/uif', 'develop', '1' * 40, '2' * 40, '2' * 40)
        fence = ClaimFence(self.scope, self.old_source, self.native.session_id, 2, 1, 'old-lease',
            self.native.authority_id, self.native.deployment_sha256, self.native.policy_sha256)
        self.predecessor = ReleasedOrdinaryPredecessor(Lease(fence, 1_900_000_000),
            Completion(fence, False, 'c' * 64), 'd' * 64, 'e' * 64)

    def prepare(self, **changes):
        values = dict(project='UIF', issue_identifier='UIF-1350', source=self.new_source,
            scope_sha256='f' * 64, predecessor=self.predecessor, coordinator_epoch=2,
            worker_session=self.native.session_id, attempt_id='replacement-attempt',
            valid_until=1_800_000_000, retention_evidence_sha256='0' * 64,
            replacement_evidence_sha256='9' * 64)
        values.update(changes)
        return prepare_reclaimed_ordinary_admission(**values)

    def test_prepares_distinct_reclaim_and_control_cas(self):
        admission = self.prepare()
        self.assertEqual(admission.assignment.previous, self.predecessor.lease)
        self.assertEqual(admission.assignment.previous_completion_sha256, 'c' * 64)
        self.assertNotEqual(admission.assignment.reconstruction_sha256, 'e' * 64)
        self.assertEqual(admission.grant.body()['previous_sha256'], 'd' * 64)
        self.assertEqual(admission.grant.body()['grant']['attempt_ids'], ['replacement-attempt'])
        self.assertFalse(admission.grant.body()['grant']['allow_comments'])
        self.assertFalse(admission.grant.body()['grant']['allow_uploads'])

    def test_changes_to_predecessor_or_attempt_change_reconstruction(self):
        self.assertNotEqual(self.prepare().assignment.reconstruction_sha256,
                            self.prepare(attempt_id='replacement-other').assignment.reconstruction_sha256)
        changed = ReleasedOrdinaryPredecessor(self.predecessor.lease,
            Completion(self.predecessor.lease.fence, False, '8' * 64), 'd' * 64, 'e' * 64)
        self.assertNotEqual(self.prepare().assignment.reconstruction_sha256,
                            self.prepare(predecessor=changed).assignment.reconstruction_sha256)

    def test_accepted_predecessor_is_refused_before_any_transport(self):
        with self.assertRaisesRegex(Hold, 'predecessor'):
            ReleasedOrdinaryPredecessor(self.predecessor.lease,
                Completion(self.predecessor.lease.fence, True, 'c' * 64), 'd' * 64, 'e' * 64)
        self.assertNotEqual(self.prepare().assignment.reconstruction_sha256,
                            self.prepare(coordinator_epoch=3).assignment.reconstruction_sha256)

    def test_fixed_caller_preserves_successor_cas_body(self):
        admission = self.prepare()
        calls = []
        transport = AccessTransport('https://authority.example', '/private/never-read')
        expected = {'grant_sha256': digest(admission.grant.body()['grant'])}
        def request(path, body=None, **kwargs):
            calls.append((path, body))
            if path == '/v1/status':
                return {**asdict(self.control), 'role':'control', 'installation_sha256':'7' * 64,
                        'commissioned_sha256':'7' * 64}
            if path == '/v1/transition/original':
                return None
            self.assertEqual(path, '/v1/grant')
            self.assertEqual(body, admission.grant.body())
            return expected
        transport.request = request
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            caller = FixedOrdinaryGrantCaller(transport, control_identity=self.control,
                installation_sha256='7' * 64, original_directory=Path(directory))
            self.assertEqual(caller(admission.grant), expected)
        self.assertEqual([path for path, _ in calls], ['/v1/status', '/v1/transition/original', '/v1/grant'])

    def test_native_reclaim_uses_the_prepared_exact_predecessor(self):
        admission = self.prepare()
        next_fence = ClaimFence(self.scope, self.new_source, self.native.session_id, 2, 2, 'new-lease',
            self.native.authority_id, self.native.deployment_sha256, self.native.policy_sha256)
        next_lease = Lease(next_fence, 1_800_000_000)
        calls = []
        class Transport:
            def request(_, path, body=None, **kwargs):
                calls.append((path, body, kwargs))
                if path == '/v1/reclaim/observe':
                    return None
                self.assertEqual(path, '/v1/reclaim')
                self.assertEqual(body['previous'], asdict(self.predecessor.lease))
                self.assertEqual(body['previous_completion_sha256'], 'c' * 64)
                request = admission.assignment.claim(self.native)
                return {'request_id': request.request_id, 'request_kind': 'uif.shared-lease.reclaim/1',
                        'request_sha256': digest({'kind': 'uif.shared-lease.reclaim/1',
                            'request': {**body, 'authority': asdict(self.native)}}),
                        'lease': asdict(next_lease)}
        remote = RemoteAuthority(Transport(), native=self.native, quota_issuer=None, route=None,
            repository_id=self.scope.repository_id, workspace_id=self.scope.key.workspace_id,
            project_id=self.scope.key.project_id, clock=lambda: __import__('datetime').datetime.fromtimestamp(1))
        self.assertEqual(remote.original_lease(admission.assignment, allow_acquire=True), next_lease)
        self.assertEqual([call[0] for call in calls], ['/v1/reclaim/observe', '/v1/reclaim'])
