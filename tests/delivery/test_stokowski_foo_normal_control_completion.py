from contextlib import contextmanager
from dataclasses import replace
import socket
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
from uif.stokowski_foo_admission_publication_transport import SCHEMA as PUBLICATION_SCHEMA
from uif.stokowski_foo_normal_control_completion import mount_foo_normal_control_completion
from uif.stokowski_foo_normal_owner_package import FooControlIntakePorts
from uif.stokowski_normal_delivery_transport import SCHEMA as CONTINUATION_SCHEMA
import test_ordinary_control_launch as fixtures

MODULE = "uif.stokowski_foo_normal_control_completion"


class FooNormalControlCompletionTest(TestCase):
    def setUp(self):
        f = fixtures.ControlLaunchTest()
        f.setUp()
        def drain(connection):
            return connection.recv(65536), connection.recv(1)
        self.original = Mock(side_effect=drain)
        self.binding = replace(f.binding, completion_ingress=self.original)
        self.material = object.__new__(FooControlMaterial)
        for name in ("native_uid", "control_uid", "release_binding_sha256", "installation_sha256", "control_identity"):
            object.__setattr__(self.material, name, getattr(self.binding, name))
        self.control = FooControlIntakePorts(*(Mock() for _ in range(5)))
        self.publication, self.continuation = Mock(side_effect=drain), Mock(side_effect=drain)
        with patch(MODULE + ".bind_foo_normal_control_publisher_ingress",
                   return_value=self.publication), patch(
                MODULE + ".bind_control_normal_delivery_ingress", return_value=self.continuation):
            self.mounted = mount_foo_normal_control_completion(binding=self.binding, material=self.material,
                                                               site={}, control=self.control)

    def deliver(self, uid, message):
        one, two = socket.socketpair()
        with one, two, patch(MODULE + ".os", NS(geteuid=lambda: 983)), patch(
            MODULE + ".struct", NS(unpack=lambda *_: (1, uid, 0), calcsize=lambda _: 12),
        ):
            one.sendall(message)
            one.shutdown(socket.SHUT_WR)
            return self.mounted.completion_ingress(two)

    def deliver_offline(self, uid, message):
        connection = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with (patch(MODULE + '.os', NS(geteuid=lambda: 983)),
              patch(MODULE + '.struct', NS(unpack=lambda *_: (1, uid, 0), calcsize=lambda _: 12)),
              patch(MODULE + '._read_deadline', return_value=message)):
            return self.mounted.completion_ingress(connection)

    def test_keeps_original_native_completion_and_routes_normal_continuation(self):
        legacy = wire({"kind": "completion", "hint": {}})
        self.assertEqual(self.deliver(1000, legacy), (legacy, b""))
        self.original.assert_called_once()
        fresh = wire({"schema": CONTINUATION_SCHEMA, "hint": {}})
        self.assertEqual(self.deliver(1000, fresh), (fresh, b""))
        self.continuation.assert_called_once()
        self.publication.assert_not_called()
        self.assertIs(self.binding.recovery_tick, self.mounted.recovery_tick)

    def test_only_root_reaches_the_publication_reader(self):
        packet = wire({"schema": PUBLICATION_SCHEMA, "hint": {}})
        with self.assertRaisesRegex(Hold, "native_scope"):
            self.deliver(1000, packet)
        with self.assertRaisesRegex(Hold, "completion_peer"):
            self.deliver(1001, packet)
        with self.assertRaisesRegex(Hold, "publisher_scope"):
            self.deliver(0, wire({"schema": CONTINUATION_SCHEMA}))
        self.publication.assert_not_called()
        self.assertEqual(self.deliver(0, packet), (packet, b""))
        self.publication.assert_called_once()
        self.original.assert_not_called()
        self.continuation.assert_not_called()

    def test_exclusive_retirement_holds_continuation_and_control_publication_read(self):
        with patch(MODULE + '.shared_retirement_fence', side_effect=Hold('foo_retirement_fence_busy')):
            for uid, schema in ((1000, CONTINUATION_SCHEMA), (0, PUBLICATION_SCHEMA)):
                with self.subTest(schema=schema), self.assertRaisesRegex(Hold, 'fence_busy'):
                    self.deliver_offline(uid, wire({'schema': schema}))
        self.continuation.assert_not_called()
        self.publication.assert_not_called()

    def test_continuation_keeps_shared_fence_until_readback(self):
        observed = []

        @contextmanager
        def shared():
            observed.append('enter')
            try:
                yield
            finally:
                observed.append('exit')

        self.continuation.side_effect = lambda _: observed.append('continuation')
        packet = wire({'schema': CONTINUATION_SCHEMA})
        with patch(MODULE + '.shared_retirement_fence', shared):
            self.deliver_offline(1000, packet)
        self.assertEqual(observed, ['enter', 'continuation', 'exit'])


    def test_writable_plan_read_uses_upstream_scope_without_effects(self):
        import test_stokowski_foo_writable_policy as policy_fixture
        from uif.stokowski_cloudflare import ordinary_control_approved_plan_transport as approved

        f = policy_fixture.FooWritablePolicyTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        object.__setattr__(self.material, 'workspace_roots', {'UIF':f.admission.workspace.parent})
        select = Mock(return_value=f.approved)
        self.mounted = mount_foo_normal_control_completion(binding=self.binding, material=self.material,
            site={'read_writable_plan':select}, control=self.control)
        raw = approved._request(self.material.release_binding_sha256, f.hint)
        client, server = socket.socketpair()
        with client, server, patch(MODULE + '.os', NS(geteuid=lambda: 983)), patch(
            MODULE + '.struct', NS(unpack=lambda *_: (1, 1000, 0), calcsize=lambda _: 12)):
            client.sendall(raw)
            client.shutdown(socket.SHUT_WR)
            self.mounted.completion_ingress(server)
            record = decode(client.recv(16384))
        self.assertEqual(approved._plan(record['entry']).grant, f.approved.grant)
        select.assert_called_once_with(f.hint)
        self.control.prepare.assert_not_called()
        self.original.assert_not_called()
        select.return_value = None
        self.assertEqual(self.deliver(1000, raw), (raw, b''))
        with self.assertRaisesRegex(Hold, 'publisher_scope'):
            self.deliver(0, raw)

    def test_terminal_attestation_is_native_only_and_bound_to_expected_original(self):
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        from uif import stokowski_foo_normal_terminal_transport as terminal

        hint = OrdinaryAdmissionCandidate('UIF', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'b'*64)
        expected = 'c'*64
        release = self.material.release_binding_sha256
        raw = terminal._request(release, hint, expected)
        result = {'completion':{'fence':{}, 'accepted':True, 'receipt_sha256':expected}}
        attest = Mock(return_value=result)
        self.mounted = mount_foo_normal_control_completion(binding=self.binding, material=self.material,
                                                          site={"read_writable_plan": Mock()}, control=self.control, attest_terminal=attest)
        with self.assertRaisesRegex(Hold, 'publisher_scope'):
            self.deliver(0, raw)
        attest.assert_not_called()
        client, server = socket.socketpair()
        with (client, server, patch(MODULE + '.os', NS(geteuid=lambda: 983)),
              patch(MODULE + '.struct', NS(unpack=lambda *_: (1, 1000, 0), calcsize=lambda _: 12)),
              patch.object(terminal.os, 'geteuid', return_value=983),
              patch.object(terminal, '_peer_equals') as peer):
            client.sendall(raw)
            client.shutdown(socket.SHUT_WR)
            self.mounted.completion_ingress(server)
            returned = client.recv(65536)
            peer.assert_called_once_with(server, 1000)
        self.assertEqual(returned, terminal._reply(raw, result, expected))
        attest.assert_called_once_with(hint, expected)
        self.original.assert_not_called()
        with self.assertRaisesRegex(Hold, 'terminal_receipt'):
            terminal._reply(raw, result, 'd'*64)

    def test_terminal_client_checks_active_control_incarnation(self):
        from pathlib import Path
        import struct
        from uif import stokowski_foo_normal_terminal_transport as terminal
        from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint

        hint = OrdinaryAdmissionCandidate('UIF', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'b'*64)
        expected, release = 'c'*64, self.material.release_binding_sha256
        selected = ControlProcessIdentity(112, 'd'*32)
        incarnation = Mock(return_value=selected)
        result = {'completion':{'fence':{}, 'accepted':True, 'receipt_sha256':expected}}
        raw = terminal._request(release, hint, expected)
        read = terminal.bind_foo_native_normal_terminal_client(
            endpoint=OwnerEndpoint(Path('/run/control/completion.sock'), 983),
            release_sha256=release, native_uid=1000, observe_control_process=incarnation)
        with (patch.object(terminal.os, 'geteuid', return_value=1000),
              patch.object(terminal.socket, 'socket') as factory,
              patch.object(terminal, '_read_deadline', return_value=terminal._reply(raw, result, expected))):
            peer = factory.return_value.__enter__.return_value
            peer.getsockopt.return_value = struct.pack('iII', selected.pid, 983, 983)
            self.assertEqual(read(hint, expected), result)
            peer.sendall.assert_called_once_with(raw)
            incarnation.side_effect = [selected, ControlProcessIdentity(113, 'e'*32)]
            with self.assertRaisesRegex(Hold, 'control_changed'):
                read(hint, expected)

    def test_retired_terminal_round_trip_matches_exact_continuation(self):
        from pathlib import Path
        from uif import stokowski_foo_normal_terminal_transport as terminal
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
        from uif.stokowski_normal_terminal_completion import continuation_fingerprint
        import test_stokowski_normal_terminal_completion as fixtures

        f = fixtures.Fixture()
        f.setup(self)
        hint, proof = f.f.p.hint, f.proof
        fingerprint = continuation_fingerprint(proof)
        release = self.material.release_binding_sha256
        raw = terminal._read_request(release, hint, fingerprint)
        prior, capture = Mock(return_value=True), Mock(return_value=f.capture)
        receive = terminal.bind_foo_native_retired_terminal_ingress(
            native_uid=1000, control_uid=983, release_sha256=release, observe=capture, prior=prior)
        peer = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with patch.object(terminal.os, 'geteuid', return_value=1000), patch.object(terminal, '_peer_equals'):
            self.assertTrue(receive(peer, raw, decode(raw)))
            returned = peer.sendall.call_args.args[0]
            self.assertTrue(receive(peer, b'previous', {'schema':'previous'}))
            capture.assert_called_once_with(hint)
            different = terminal._read_request(release, hint, '7'*64)
            with self.assertRaisesRegex(Hold, 'read_original'):
                receive(peer, different, decode(different))
            self.assertEqual(peer.sendall.call_count, 1)
        read = terminal.bind_foo_control_retired_terminal_reader(
            endpoint=OwnerEndpoint(Path('/run/native/workspace-read.sock'), 1000),
            control_uid=983, release_sha256=release)
        with (patch.object(terminal.os, 'geteuid', return_value=983),
              patch.object(terminal.socket, 'socket'), patch.object(terminal, '_peer_equals'),
              patch.object(terminal, '_read_deadline', return_value=returned) as reply):
            self.assertEqual(read(hint, proof), f.capture)
            wrong = decode(returned)
            wrong['terminal']['terminal_receipt']['outcome'] = 'refused'
            reply.return_value = wire(wrong)
            with self.assertRaisesRegex(Hold, 'terminal_original_changed'):
                read(hint, proof)
