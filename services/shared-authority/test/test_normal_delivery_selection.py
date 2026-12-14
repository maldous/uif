import base64
from hashlib import sha256
from http.client import HTTPResponse
from io import StringIO
from itertools import product
import json
import os
from pathlib import Path
import runpy
import socket
import sys
import threading
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
class NormalReceiverSelectionTest(TestCase):
    def setUp(self):
        sys.path.insert(0,str(ROOT))
        self.addCleanup(sys.path.remove,str(ROOT))
        with patch('os.umask'):
            self.receiver = runpy.run_path(str(ROOT / 'receiver.py'))

    def test_absent_profile_preserves_exact_engineering_routes(self):
        required=self.receiver['normal_delivery_packet_required']
        for route in ('/v1/grant','/v1/claim','/v1/claim/observe','/v1/transition/original'):
            self.assertFalse(required(route))
        self.assertTrue(required('/v1/ordinary/delivery/continue'))
        self.assertTrue(required('/v1/review/bind'))
        self.assertFalse(self.receiver['normal_delivery_standing']({}))
    def test_standing_requires_explicit_complete_release_binding(self):
        profile={'schema':'uif.foo-normal-delivery-standing/1','installation_sha256':'a'*64,
            'release_sha256':'b'*64,'native_session':'native','control_session':'control'}
        bound=self.receiver['normal_delivery_standing']
        self.assertTrue(bound({'normal_delivery':profile}))
        for change in ({'release_sha256':None},{'native_session':'control'}, {'schema':'other'}):
            self.assertFalse(bound({'normal_delivery':profile|change}))

    def test_stopped_author_requires_a_separate_current_control_packet(self):
        eligible = self.receiver['stopped_author_packet']
        route = '/v1/ordinary/delivery/stopped-author/attest'
        wire = self.receiver['settlement_wire']
        packet = wire({'fixture': 'owner-pinned'})
        server = SimpleNamespace(caller_uid=983, role_session='control', normal_delivery_bound=True)
        self.assertFalse(eligible(server, route, packet))
        server.stopped_author_mount = lambda session, action: (
            packet if (session, action) == ('control', route) else None)
        self.assertTrue(eligible(server, route, packet))
        self.assertFalse(eligible(server, '/v1/ordinary/delivery/stopped-author/read', packet))
        self.assertFalse(eligible(server, route, wire({'fixture': 'caller-asserted'})))
        server.caller_uid = 1000
        self.assertFalse(eligible(server, route, packet))
        server.caller_uid = 983
        server.normal_delivery_bound = False
        self.assertFalse(eligible(server, route, packet))

    def test_stopped_author_receiver_permutations(self):
        read = '/v1/ordinary/delivery/stopped-author/read'
        attest = '/v1/ordinary/delivery/stopped-author/attest'
        expected = {path: self.receiver['settlement_wire']({'fixture': path}) for path in (read, attest)}
        eligible = self.receiver['stopped_author_packet']
        def legacy(session, path):
            return expected.get(path) if session == 'control' else None
        def pinned(session, path, raw):
            return session == 'control' and raw == expected.get(path)
        outcomes = []
        for uid, session, selected, mounts, route, variant in product(
                (983, 1000), ('control', 'foreign'), (True, False),
                ('none', 'legacy', 'digest', 'both'), (read, attest, '/v1/release'),
                ('exact', 'alternate', 'noncanonical')):
            canonical = expected.get(route, expected[read])
            payload = {'exact': canonical, 'alternate': expected[attest if route == read else read],
                       'noncanonical': canonical + b' '}[variant]
            server = SimpleNamespace(caller_uid=uid, role_session=session, normal_delivery_bound=selected)
            if mounts in ('legacy', 'both'):
                server.stopped_author_mount = legacy
            if mounts in ('digest', 'both'):
                server.stopped_author_digest_mount = pinned
            allowed = eligible(server, route, payload)
            with self.subTest(uid=uid, session=session, selected=selected, mounts=mounts,
                              route=route, variant=variant):
                self.assertEqual(allowed, uid == 983 and session == 'control' and selected
                                 and mounts in ('legacy', 'digest') and route in expected and variant == 'exact')
            outcomes.append(allowed)
        self.assertEqual(len(outcomes), 288)
        self.assertEqual(sum(outcomes), 4)

    def test_stopped_author_read_over_unix_socket(self):
        self._check_stopped_author_route('/v1/ordinary/delivery/stopped-author/read')

    def test_stopped_author_attest_over_unix_socket(self):
        self._check_stopped_author_route('/v1/ordinary/delivery/stopped-author/attest')

    def test_enrolled_stopped_author_read_over_unix_socket(self):
        self._check_stopped_author_route('/v1/ordinary/delivery/stopped-author/read', enrolled=True)

    def test_enrolled_stopped_author_attest_over_unix_socket(self):
        self._check_stopped_author_route('/v1/ordinary/delivery/stopped-author/attest', enrolled=True)

    def test_enrolled_native_release_over_unix_socket(self):
        self._check_stopped_author_route('/v1/ordinary/delivery/stopped-author/release', enrolled=True, native=True)

    def test_enrolled_native_release_original_over_unix_socket(self):
        self._check_stopped_author_route('/v1/ordinary/delivery/stopped-author/release-original', enrolled=True, native=True)

    def _check_stopped_author_route(self, route, *, enrolled=False, native=False):
        handler = self.receiver['Handler']
        wire = self.receiver['settlement_wire']
        # Supply the Control role without switching UIDs. Handler reads the real socket PID.
        role = 'native' if native else 'control'
        unit = 'stokowski-foo.service' if native else 'uif1348-control.service'
        server = SimpleNamespace(caller_uid=1000 if native else 983, role_peer=f'{role}-peer',
                                 role_session=f'{role}-session', normal_delivery_bound=True)

        def post(packet):
            headers = (f'POST {route} HTTP/1.0\r\nContent-Type: application/json\r\n'
                       f'Content-Length: {len(packet)}\r\n\r\n').encode()
            client, accepted = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            with client, accepted:
                client.settimeout(2)
                client.sendall(headers + packet)
                handler(accepted, None, server)
                with HTTPResponse(client) as response:
                    response.begin()
                    return response.status, json.loads(response.read())

        # Feed one framed reply through the receiver's real engine_reply reader.
        reader, writer = os.pipe()
        engine = Mock(stdin=StringIO(), stdout=self.enterContext(os.fdopen(reader, 'rb')))
        result = {'fixture': 'engine-reply'}
        with os.fdopen(writer, 'wb') as output:
            output.write(wire({'status': 200, 'headers': {'Content-Type': 'application/json'},
                               'body': base64.b64encode(wire(result)).decode('ascii')}) + b'\n')
        service_pid = Mock(return_value=os.getpid())
        # run_path returns a copy of the globals used by Handler.
        self.enterContext(patch.dict(handler._serve.__globals__, lock=threading.Lock(), child=engine,
                                     service_pid=service_pid, pinned_normal_delivery_original=lambda *_: False))

        packet = wire({'fixture': 'owner-pinned'})
        self.assertEqual(post(packet), (503, {'error': 'candidate_paused'}))
        if enrolled:
            root = Path(self.enterContext(TemporaryDirectory()))
            path = root / 'stopped-author-enrollment.json'
            doc = {'schema': 'uif.foo-stopped-author-enrollment/1',
                   'binding': {'control_session': 'control-session', 'fence': {'owner_session': 'native-session'}},
                   'evidence': {},
                   'read_sha256': sha256(packet).hexdigest() if route.endswith('/read') else '0' * 64,
                   'attest_sha256': sha256(packet).hexdigest() if route.endswith('/attest') else '0' * 64}
            if native:
                doc['native_release_sha256'] = sha256(packet).hexdigest()
            path.write_bytes(wire(doc))
            path.chmod(0o400)
            meta = path.stat()
            real_fstat = os.fstat
            def fixture_fstat(fd):
                info = real_fstat(fd)
                if (info.st_dev, info.st_ino) != (meta.st_dev, meta.st_ino):
                    return info
                return SimpleNamespace(st_uid=0, **{key: getattr(info, key) for key in
                    ('st_dev', 'st_ino', 'st_gid', 'st_mode', 'st_nlink', 'st_size', 'st_ctime_ns', 'st_mtime_ns')})
            self.enterContext(patch.object(os, 'fstat', side_effect=fixture_fstat))
            loader = self.receiver['stopped_author_enrollment']
            with self.assertRaisesRegex(ValueError, 'enrollment digest'):
                loader(root, 'f' * 64)
            server.stopped_author_digest_mount = loader(root, sha256(wire(doc)).hexdigest())
        else:
            server.stopped_author_mount = lambda session, action: (
                packet if (session, action) == ('control-session', route) else None)
        self.assertEqual(post(wire({'fixture': 'changed'})), (403, {'error': 'stopped_author_unbound'}))
        service_pid.assert_not_called()

        service_pid.return_value = os.getpid() + 1
        self.assertEqual(post(packet), (403, {'error': 'normal_delivery_owner_not_current'}))
        service_pid.assert_called_once_with(unit)
        self.assertEqual(engine.stdin.getvalue(), '')

        service_pid.reset_mock()
        service_pid.return_value = os.getpid()
        if native:
            service_pid.side_effect = (os.getpid(), os.getpid() + 1)
            self.assertEqual(post(packet), (403, {'error': 'normal_delivery_owner_not_current'}))
            self.assertEqual(engine.stdin.getvalue(), '')
            service_pid.reset_mock()
            service_pid.side_effect = None
        self.assertEqual(post(packet), (200, result))
        self.assertEqual([call.args for call in service_pid.call_args_list], [(unit,)] * (2 if native else 1))
        self.assertEqual(json.loads(engine.stdin.getvalue()), {
            'peer': f'{role}-peer', 'path': route, 'body': base64.b64encode(packet).decode('ascii'),
            'permit': None, 'normal_only': True, 'read_only': False,
        })
