from dataclasses import replace
from pathlib import Path
import socket
from unittest import TestCase
from unittest.mock import Mock, patch

from uif import stokowski_foo_normal_candidate_transport as M
from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
import test_stokowski_control_normal_delivery as fixture


class NativeCandidateTransportTest(TestCase):
    def setUp(self):
        self.f = fixture.NormalDeliveryControlTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.release = 'a'*64

    def test_native_control_round_trip_and_no_historical_route_takeover(self):
        hint = self.f.p.hint
        prior = Mock(return_value=True)
        observe = Mock(return_value=self.f.candidate)
        serve = M.bind_foo_native_normal_candidate_ingress(native_uid=1000, control_uid=983,
            release_sha256=self.release, observe=observe, prior=prior)
        req = M._request(self.release, hint)
        sock = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with patch.object(M.os, 'geteuid', return_value=1000), patch.object(M, '_peer_equals') as peer:
            self.assertTrue(serve(sock, req, decode(req)))
            peer.assert_called_once_with(sock, 983)
            self.assertTrue(serve(sock, b'old', {'schema':'legacy'}))
            prior.assert_called_once_with(sock, b'old', {'schema':'legacy'})
            with self.assertRaisesRegex(Hold, 'request'):
                serve(sock, req, decode(req) | {'effect': 'advance'})
            observe.assert_called_once_with(hint)
        rsp = sock.sendall.call_args.args[0]
        controlled = M.bind_foo_control_normal_candidate_reader(
            endpoint=OwnerEndpoint(Path('/run/fixture/workspace-read.sock'), 1000),
            control_uid=983, release_sha256=self.release)
        with (patch.object(M.os, 'geteuid', return_value=983), patch.object(M, '_peer_equals') as checked,
              patch.object(M.socket, 'socket') as client, patch.object(M, '_read_deadline', return_value=rsp) as read):
            self.assertEqual(controlled(self.f.plan), self.f.candidate)
            checked.assert_called_once_with(client.return_value.__enter__.return_value, 1000)
            changed = decode(rsp)
            changed['candidate']['author_attempt_id'] = 'different-author-attempt'
            read.return_value = wire(changed)
            with self.assertRaisesRegex(Hold, 'candidate_changed'):
                controlled(self.f.plan)

    def test_wrong_native_candidate_scope_returns_no_document(self):
        wrong = replace(self.f.candidate, binding=replace(self.f.candidate.binding, scope_sha256='9'*64))
        with self.assertRaisesRegex(Hold, 'candidate_scope'):
            M._document(wrong, self.f.p.hint)
