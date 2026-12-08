from contextlib import nullcontext
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import socket
import struct
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity, ClaimFence, Lease, Scope, SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.assess_native_observer import (
    bind_native_assess_ingress, bind_native_assess_original, _peer, _request,
)
from uif.stokowski_cloudflare.shared_admission import NativeClaim


class NativeAssessObservationTests(TestCase):
    def setUp(self):
        self.identity = AuthorityIdentity('authority', '1'*64, '2'*64, 'native')
        scope = Scope('1447590493', LinearKey('af4f493a-b39f-4eaf-a9b4-ed11debdf98c', 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0', '9dda2b5f-632d-4afd-a277-648e7d379d44'))
        source = SourcePin('maldous/uif', 'develop', 'a'*40, 'b'*40, 'c'*40)
        fence = ClaimFence(scope, source, 'native', 4, 1, 'lease', 'authority', '1'*64, '2'*64)
        self.claim = NativeClaim('UIF', 'attempt', Lease(fence, 200))
        self.claim_id = 'e'*64
        self.grant = SimpleNamespace(scope=scope, source=source, attempts=('attempt',),
                                     expected_grant_sha256='d'*64,
                                     claim=lambda identity: SimpleNamespace(request_id=self.claim_id))
        intent = {'role': 'assess', 'id': 'one'}
        text = 'original'
        unsigned = {'fence': asdict(fence), 'attempt_id': 'attempt', 'claim_request_id': self.claim_id,
                    'grant_sha256': 'd'*64, 'run': 1, 'intent_sha256': digest(intent),
                    'result_sha256': sha256(text.encode()).hexdigest()}
        self.original = wire({'schema': 'uif.assess-only-result/1',
                              'control_request': dict(unsigned, request_id=digest(
                                  {'schema': 'uif.assess-only-attestation/1', **unsigned})),
                              'intent': intent, 'provider_receipt': dict(intent, session_id='provider'),
                              'result_text': text})
        self.workspace = Path('/var/lib/uif-stokowski/native-core-workspaces/uif/UIF-1356')
        self.remote = SimpleNamespace(identity=self.identity, read_claim=Mock(return_value=self.claim))
        self.composition = SimpleNamespace(remote=self.remote, assignment=Mock(return_value=self.grant),
            assess_only_admission=Mock(return_value={'attempt': 'attempt'}),
            verify_workspace=Mock(return_value=self.workspace), current_no_write=Mock(return_value=True))
        self.resolve_issue = Mock(return_value=(SimpleNamespace(project_name='UIF'),
            SimpleNamespace(id='9dda2b5f-632d-4afd-a277-648e7d379d44', identifier='UIF-1356')))
        self.read = bind_native_assess_original(composition=self.composition,
            publication=SimpleNamespace(scope=lambda _: 'f'*64),
            resolve_issue=self.resolve_issue, clock=lambda: 100)
        module = 'uif.stokowski_cloudflare.assess_native_observer'
        for name, value in (('_handoff_directory', nullcontext(4)), ('_retained_handoff_bytes', self.original)):
            pin = patch(module + '.' + name, return_value=value)
            result = pin.start()
            setattr(self, name, result)
            self.addCleanup(pin.stop)

    def test_reads_exact_current_original(self):
        evidence = self.read('attempt', self.claim_id)
        self.assertEqual(evidence.raw, self.original)
        self.assertEqual(evidence.lease, asdict(self.claim.lease))
        self._handoff_directory.assert_called_once_with(self.workspace / '.git/uif-original-effects')
        self.assertEqual(self._retained_handoff_bytes.call_args.args[:2],
                         (4, self.claim_id + '.assess-only-result'))
        self.assertEqual(self.remote.read_claim.call_count, 2)

    def test_no_claim_never_resolves_workspace(self):
        self.remote.read_claim.return_value = None
        self.assertIsNone(self.read('attempt', self.claim_id))
        self.resolve_issue.assert_not_called()

    def test_wrong_original_or_untrusted_workspace_refused(self):
        with self.assertRaises(Hold):
            self.read('attempt', '7'*64)
        self.composition.verify_workspace.return_value = Path('/tmp/UIF-1356')
        with self.assertRaises(Hold):
            self.read('attempt', self.claim_id)
        self._retained_handoff_bytes.assert_not_called()

    def test_no_write_and_fence_rechecked(self):
        self.remote.read_claim.side_effect = [
            self.claim, replace(self.claim, lease=replace(self.claim.lease, expires_at=300))]
        with self.assertRaises(Hold):
            self.read('attempt', self.claim_id)

    def test_no_arbitrary_claim_member(self):
        with self.assertRaises(Hold):
            _request('attempt', '../different')


    def test_receiver_rejects_wrong_endpoint_before_reading(self):
        sock = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        sock.__enter__ = Mock(return_value=sock)
        sock.__exit__ = Mock(return_value=None)
        sock.getsockname.return_value = '/tmp/other'
        observe = Mock()
        serve = bind_native_assess_ingress(caller_uid=983, caller_pid=lambda: 20,
                endpoint=Path('/protected/assess.sock'), observe=observe)
        with patch('uif.stokowski_cloudflare.assess_native_observer.os.geteuid', return_value=1000):
            with self.assertRaises(Hold):
                serve(sock)
        observe.assert_not_called()
        sock.recv.assert_not_called()

    def test_peer_requires_exact_current_pid_even_for_same_uid(self):
        sock = Mock()
        sock.getsockopt.return_value = struct.pack('iII', 19, 983, 4)
        with self.assertRaises(Hold):
            _peer(sock, 983, lambda: 20)
        self.assertEqual(_peer(sock, 983, lambda: 19), 19)
