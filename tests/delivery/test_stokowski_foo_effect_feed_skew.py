"""Scheduler-only coverage for independently enrolled effect streams."""
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from uif import stokowski_foo_effect_feed as feed
from uif.handoff_store import Hold


class Reader:
    def __init__(self, name, frames):
        self.connection = object()
        self.name, self.frames = name, list(frames)

    def read_ready(self):
        value = self.frames.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value


class EffectFeedSkewTests(TestCase):
    def test_staggered_backlog_drains_both_peers_without_a_gap(self):
        native, probe = Reader('native', [None, {'subject': 'native'}]), Reader('probe', [{'subject': 'probe'}])
        stopped, sent = Event(), []
        rounds = iter(([native.connection], [native.connection, probe.connection]))
        def ready(*_):
            return next(rounds), [], []
        def forward(reader, packet, **kwargs):
            sent.append((reader.name, packet))
            if len(sent) == 2:
                stopped.set()
        with patch.object(feed, '_forward_packet', side_effect=forward):
            feed._drain_streams({'native': native, 'probe': probe}, endpoint=object(), owner=lambda: object(),
                                stopped=stopped, ready=ready, clock=lambda: 0)
        self.assertEqual(sent, [('native', {'subject': 'native'}), ('probe', {'subject': 'probe'})])

    def test_silent_peer_expires_while_another_peer_is_enrolled(self):
        native, probe = Reader('native', []), Reader('probe', [])
        now = [0]
        def ready(*_):
            now[0] = 5
            return [], [], []
        with self.assertRaisesRegex(Hold, 'effect_reader_timeout'):
            feed._drain_streams({'native': native, 'probe': probe}, endpoint=object(), owner=lambda: object(),
                                stopped=Event(), ready=ready, clock=lambda: now[0])

    def test_non_watermark_frames_reuse_the_pre_read_owner_observation(self):
        native, probe = Reader('native', [None, None, {'subject': 'native'}]), Reader('probe', [])
        stopped, selected = Event(), object()
        owner = Mock(return_value=selected)
        turns = iter(([native.connection], [native.connection], [native.connection]))
        with patch.object(feed, '_forward_packet', side_effect=lambda *_args, **_kwargs: stopped.set()):
            feed._drain_streams({'native': native, 'probe': probe}, endpoint=object(), owner=owner,
                                stopped=stopped, ready=lambda *_: (next(turns), [], []), clock=lambda: 0)
        self.assertEqual(owner.call_count, 1)

    def test_disconnect_ends_epoch_without_servicing_another_peer(self):
        native, probe = Reader('native', [OSError('closed')]), Reader('probe', [{'subject': 'probe'}])
        with self.assertRaises(OSError):
            feed._drain_streams({'native': native, 'probe': probe}, endpoint=object(), owner=lambda: object(),
                                stopped=Event(), ready=lambda *_: ([native.connection], [], []), clock=lambda: 0)
        self.assertEqual(probe.frames, [{'subject': 'probe'}])

    def test_lost_ack_ends_epoch_without_replaying_packet(self):
        native, probe = Reader('native', [{'subject': 'native'}]), Reader('probe', [])
        called = []
        def lost_ack(reader, packet, **kwargs):
            called.append(packet)
            raise Hold('effect_reader_ingest_unknown')
        with patch.object(feed, '_forward_packet', side_effect=lost_ack), \
             self.assertRaisesRegex(Hold, 'ingest_unknown'):
            feed._drain_streams({'native': native, 'probe': probe}, endpoint=object(), owner=lambda: object(),
                                stopped=Event(), ready=lambda *_: ([native.connection], [], []), clock=lambda: 0)
        self.assertEqual(called, [{'subject': 'native'}])
