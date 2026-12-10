from contextlib import contextmanager
import json
from pathlib import Path
from types import SimpleNamespace as Row
from unittest import TestCase
from unittest.mock import Mock, patch

from uif import stokowski_foo_openrouter_relay as site


class FakePeer:
    def __init__(self, frame, pid=432):
        self.raw = bytearray(site._MAGIC.pack(len(frame)) + frame)
        self.sent = []
        self.pid = pid

    def getsockopt(self, *_):
        return site._PEER.pack(self.pid, 771, 772)

    def recv(self, count):
        chunk = self.raw[:count]
        del self.raw[:count]
        return bytes(chunk)

    def settimeout(self, timeout):
        assert timeout > 0

    def sendall(self, data):
        self.sent.append(data)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class FooAuthorRelayTest(TestCase):
    def run_fixture(self, pid=432, command_model="demo/model:free", request="a"*32):
        inv = "a"*32
        peer = FakePeer(json.dumps({"purpose": "main", "request": {"model": command_model}}).encode(), pid)
        relay = object.__new__(site.AuthorRelay)
        relay._journal = Row(binding={"original":{"invocation": inv},"max_requests":2},
                             offer=Row(model="demo/model:free"))
        relay.completion = Mock(return_value=b"known bounded fixture response")
        listener = Mock()
        listener.accept.return_value = peer, None

        @contextmanager
        def mounted(**kw):
            self.assertEqual(kw["endpoint"].path, Path("/run/uif-ordinary-author-relay", inv, "peer.sock"))
            self.assertEqual(kw["approved_peer_uid"], 771)
            yield listener

        ready = Mock()
        with patch.object(site, "open_enrolled_listener", mounted), \
             patch.object(site, "_receipt") as receipts, patch.object(site.os, "getuid", return_value=0), \
             patch.object(site.os, "geteuid", return_value=0):
            kwargs = dict(invocation=request, relay=relay, child_uid=771, child_gid=772,
                          read_current_peer=lambda:(432,771,772), expected_model="demo/model:free",
                          ready=ready, max_requests=2, timeout=3)
            if pid != 432 or command_model != "demo/model:free" or request != inv:
                with self.assertRaises(site.ListenerError):
                    site.serve_isolated_author_relay(**kwargs)
                relay.completion.assert_not_called()
                self.assertFalse(peer.sent)
                return
            self.assertEqual(site.serve_isolated_author_relay(**kwargs), 1)
            ready.assert_called_once_with(Path("/run/uif-ordinary-author-relay", inv, "peer.sock"))
            self.assertEqual([c.args[1] for c in receipts.call_args_list], [0, 1])
            self.assertEqual(peer.sent[0][4:], b"known bounded fixture response")

    def test_exact_child_and_original(self):
        self.run_fixture()

    def test_reject_wrong_child_model_or_original_before_forwarding(self):
        self.run_fixture(pid=433)
        self.run_fixture(command_model="demo/other:free")
        self.run_fixture(request="b"*32)
