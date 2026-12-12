from pathlib import Path
import socket
import unittest
from unittest.mock import Mock, patch

import test_stokowski_foo_restarted_publish_readback as readback_fixture
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
import uif.stokowski_foo_restarted_publish_transport as transport


class RestartedPublishTransportTest(unittest.TestCase):
    def setUp(self):
        fixture = readback_fixture.ReadbackTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.e = fixture.expected
        self.claim = fixture.claim
        self.pin = "8" * 64
        self.native = Mock(return_value=self.e.selected)
        self.installer = Mock(return_value=self.e.previous)
        self.verified = Mock(return_value=self.claim)
        self.connection = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        self.connection.__enter__ = Mock(return_value=self.connection)
        self.connection.__exit__ = Mock(return_value=False)

    def serve(self):
        return transport.bind_restarted_publish_ingress(installation_sha256=self.pin,
            native_uid=1000, installer_uid=0, observe_native=self.native, observe_installer=self.installer,
            read_verified=self.verified)

    def test_server_binds_both_processes_and_returns_only_verification(self):
        req = wire(transport._request(self.pin, self.e))
        with patch.object(transport.os, "geteuid", return_value=1000),              patch.object(transport.os, "getpid", return_value=self.e.selected.pid),              patch.object(transport, "_peer_equals") as peer,              patch.object(transport, "_read_deadline", return_value=req):
            self.serve()(self.connection)
        peer.assert_called_once_with(self.connection, 0, self.e.previous.pid)
        self.verified.assert_called_once_with(self.e)
        self.connection.sendall.assert_called_once_with(wire(transport._response(self.pin, self.e)))

    def test_server_refuses_wrong_peer_without_reading_claim(self):
        with patch.object(transport.os, "geteuid", return_value=1000),              patch.object(transport.os, "getpid", return_value=self.e.selected.pid),              patch.object(transport, "_peer_equals", side_effect=Hold("peer")):
            with self.assertRaises(Hold):
                self.serve()(self.connection)
        self.verified.assert_not_called()

    def test_server_refuses_wrong_installation_or_noncanonical_data(self):
        for invalid in (wire(transport._request("0"*64,self.e)),
                        wire(transport._request(self.pin,self.e))+b" "):
            with patch.object(transport.os, "geteuid", return_value=1000),                  patch.object(transport.os, "getpid", return_value=self.e.selected.pid),                  patch.object(transport, "_peer_equals"),                  patch.object(transport, "_read_deadline", return_value=invalid):
                with self.assertRaises(Hold):
                    self.serve()(self.connection)
        self.verified.assert_not_called()

    def test_client_rejects_success_followed_by_selected_invocation_drift(self):
        client = transport.bind_restarted_publish_client(installation_sha256=self.pin,
            endpoint=OwnerEndpoint(Path("/run/example/restarted.sock"), 1000), installer_uid=0,
            observe_native=self.native, observe_installer=self.installer)
        with patch.object(transport.os, "geteuid", return_value=0),              patch.object(transport.os, "getpid", return_value=self.e.previous.pid),              patch.object(transport.socket, "socket", return_value=self.connection),              patch.object(transport, "_peer_equals"),              patch.object(transport, "_read_deadline", return_value=wire(transport._response(self.pin, self.e))):
            self.native.side_effect = [self.e.selected, self.e.previous]
            with self.assertRaises(Hold):
                client(self.e)
