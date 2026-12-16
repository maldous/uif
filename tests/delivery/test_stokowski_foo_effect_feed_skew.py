"""Scheduler-only coverage for independently enrolled effect streams."""
from subprocess import TimeoutExpired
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


class AckConnection:
    def __init__(self, chunks=()):
        self.chunks = list(chunks)

    def recv(self, _limit):
        value = self.chunks.pop(0)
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

    def test_silent_peer_is_rechecked_but_does_not_expire_on_elapsed_time(self):
        native, probe = Reader('native', []), Reader('probe', [])
        stopped, turns = Event(), [0]
        def ready(*_):
            turns[0] += 1
            if turns[0] == 3:
                stopped.set()
            return [], [], []
        feed._drain_streams({'native': native, 'probe': probe}, endpoint=object(), owner=lambda: object(),
                            stopped=stopped, ready=ready, clock=lambda: 10_000)
        self.assertEqual(turns[0], 3)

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

    def test_slow_authenticated_ack_keeps_the_same_request_and_connection(self):
        packet, selected = {'subject': 'native'}, object()
        connection = AckConnection([feed.wire({'schema': feed.INGEST,
                                                'request_sha256': feed.digest(packet)}), b''])
        polls, owners = [0], []
        def ready(connections, *_):
            self.assertEqual(connections, [connection])
            polls[0] += 1
            return ([] if polls[0] < 3 else [connection]), [], []
        def owner():
            owners.append(selected)
            return selected
        feed._await_ingest_reply(connection, packet, owner=owner, selected=selected,
                                 stopped=Event(), ready=ready)
        self.assertGreaterEqual(len(owners), 3)
        self.assertEqual(connection.chunks, [])

    def test_ingest_reply_classifies_eof_malformed_refusal_and_lost_reply(self):
        packet, selected = {'subject': 'native'}, object()
        cases = (
            ([b''], 'eof'),
            ([b'{bad', b''], 'malformed'),
            ([feed.wire({'schema': feed.INGEST, 'request_sha256': '0'*64}), b''], 'unknown'),
            ([OSError('lost')], 'lost_reply'),
        )
        for chunks, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(Hold, 'effect_reader_ingest_' + reason):
                connection = AckConnection(chunks)
                feed._await_ingest_reply(connection, packet, owner=lambda: selected, selected=selected,
                                         stopped=Event(), ready=lambda connections, *_: (connections, [], []))

    def test_manager_timeout_during_wait_and_terminal_recheck_never_resends(self):
        packet, selected = {'subject': 'native'}, object()
        reply = feed.wire({'schema': feed.INGEST, 'request_sha256': feed.digest(packet)})
        conn = AckConnection([reply, b''])
        polls = iter(([], [conn], [conn]))
        slow = TimeoutExpired('systemctl', 5)
        owner = Mock(side_effect=[slow, selected, slow, selected])
        feed._await_ingest_reply(conn, packet, owner=owner, selected=selected, stopped=Event(),
                                 ready=lambda *_: (next(polls), [], []))
        self.assertEqual(owner.call_count, 4)
        self.assertFalse(conn.chunks)

    def test_stop_during_observation_never_accepts_an_unverified_reply(self):
        stopped = Event()
        def observe():
            stopped.set()
            raise TimeoutExpired('systemctl', 5)
        with self.assertRaisesRegex(Hold, 'ingest_cancelled'):
            feed._await_ingest_reply(AckConnection([]), {'subject': 'probe'},
                owner=observe, selected=object(), stopped=stopped, ready=lambda *_: ([], [], []))

    def test_connect_failure_and_ambiguous_send_are_distinct(self):
        for stage, reason in [('connect', 'unavailable'), ('sendall', 'lost_reply'),
                              ('shutdown', 'lost_reply')]:
            with self.subTest(stage=stage), patch.object(feed.socket, 'socket') as make, \
                    patch.object(feed, '_peer_equals'):
                conn = make.return_value.__enter__.return_value
                getattr(conn, stage).side_effect = OSError()
                selected = Mock()
                with self.assertRaisesRegex(Hold, 'effect_reader_ingest_' + reason):
                    feed._forward_packet(None, {'subject': 'native'}, endpoint=Mock(),
                                         owner=lambda: selected, selected=selected, stopped=Event())
                self.assertEqual(make.call_count, 1)
                self.assertEqual(conn.sendall.call_count, int(stage != 'connect'))

    def test_exact_authenticated_accounting_manager_refusal_is_not_malformed(self):
        packet, selected = {'subject': 'native'}, object()
        reply = {'schema': feed.INGEST, 'request_sha256': feed.digest(packet),
                 'refused': 'accounting_manager_observation_unavailable'}
        with self.assertRaisesRegex(Hold, 'effect_reader_ingest_accounting_unavailable'):
            connection = AckConnection([feed.wire(reply), b''])
            feed._await_ingest_reply(connection, packet, owner=lambda: selected, selected=selected,
                                     stopped=Event(), ready=lambda connections, *_: (connections, [], []))

    def test_waiting_ack_detects_identity_change_or_shutdown(self):
        packet, selected = {'subject': 'native'}, object()
        changed = iter((selected, object()))
        with self.assertRaisesRegex(Hold, 'effect_reader_accounting_changed'):
            feed._await_ingest_reply(AckConnection([]), packet, owner=lambda: next(changed), selected=selected,
                                     stopped=Event(), ready=lambda *_: ([], [], []))
        stopped = Event()
        stopped.set()
        with self.assertRaisesRegex(Hold, 'effect_reader_ingest_cancelled'):
            feed._await_ingest_reply(AckConnection([]), packet, owner=lambda: selected, selected=selected,
                                     stopped=stopped, ready=lambda *_: ([], [], []))
