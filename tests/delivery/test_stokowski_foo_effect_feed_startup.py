"""Offline regressions for delayed Feed startup and admission preservation."""
import socket
import threading
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold
from uif import stokowski_foo_effect_feed as feed


class DelayedFeedStartupTests(unittest.TestCase):
    def tearDown(self):
        feed._stream = None

    def test_startup_is_disconnected_and_effects_refuse_before_start_frame(self):
        with patch.object(feed.threading, "Thread") as thread:
            feed.start_reporting(path="/fixture/feed.sock", feed=lambda: (_ for _ in ()).throw(OSError()),
                                 feed_uid=1000)
        self.assertIsNone(feed._stream.connection)
        with self.assertRaisesRegex(Hold, "effect_stream_unavailable"):
            with feed.observe_attempt():
                self.fail("a disconnected stream must not permit an effect")
        thread.assert_called_once()

    def test_reconnect_emits_start_before_an_attempt_is_allowed(self):
        selected = type("Identity", (), {"pid": 91})()
        connection = unittest.mock.Mock()
        connection.send.return_value = feed._FRAME.size
        stream = feed.EventStream(None, path="/fixture/feed.sock", feed=lambda: selected, feed_uid=1000)
        with patch.object(feed.socket, "socket", return_value=connection), patch.object(feed, "_peer_equals"):
            self.assertTrue(stream.reconnect_if_idle())
            with patch.object(feed, "_stream", stream):
                with feed.observe_attempt():
                    pass
        frames = [feed._FRAME.unpack(call.args[0])[:2] for call in connection.send.call_args_list]
        self.assertEqual(frames, [(b"S", 1), (b"W", 2), (b"w", 3)])

    def test_failed_start_and_concurrent_begin_never_admits(self):
        selected = type("Identity", (), {"pid": 91})()
        entered, release, outcome = threading.Event(), threading.Event(), []
        connection = unittest.mock.Mock()

        def send(_frame):
            entered.set()
            release.wait(1)
            raise OSError("initial start lost")

        connection.send.side_effect = send
        stream = feed.EventStream(None, path="/fixture/feed.sock", feed=lambda: selected, feed_uid=1000)
        with patch.object(feed.socket, "socket", return_value=connection), patch.object(feed, "_peer_equals"):
            reconnect = threading.Thread(target=stream.reconnect_if_idle)
            reconnect.start()
            self.assertTrue(entered.wait(1))

            def begin():
                try:
                    stream.begin(b"W")
                except Exception as exc:
                    outcome.append(exc)

            contender = threading.Thread(target=begin)
            contender.start()
            release.set()
            reconnect.join(1)
            contender.join(1)
        self.assertFalse(reconnect.is_alive())
        self.assertFalse(contender.is_alive())
        self.assertIsInstance(outcome[0], Hold)
        self.assertEqual(str(outcome[0]), "effect_stream_unavailable")
        self.assertEqual(stream.pending, 0)
