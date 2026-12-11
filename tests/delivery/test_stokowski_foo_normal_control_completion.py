from dataclasses import replace
import socket
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, wire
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
