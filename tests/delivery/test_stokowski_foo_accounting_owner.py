"""Synthetic instrumentation only; no host service or model calls."""
from dataclasses import asdict
import json
import multiprocessing
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
from threading import Event
from time import monotonic_ns
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_accounting_owner import FooAccountingOwner, INGEST, COVERAGE, SNAPSHOT, _startup_sha256
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity as Identity
from uif.stokowski_foo_independent_observers import bind_foo_accounted_read_trace
from uif.stokowski_foo_production_readbacks import FooSelectedDestination
from uif.stokowski_foo_effect_feed import _forward_packet
from uif.stokowski_foo_accounting_owner import _manager_observation_failure


def observation(subject, selected, start, through, sequence=1, calls=7, effects=11):
    return dict(schema=INGEST, subject=subject, selected=asdict(selected), sequence=sequence,
                coverage=list(COVERAGE), coverage_start_ns=start, from_ns=start, through_ns=through,
                startup_sha256=_startup_sha256(subject, selected, start),
                lost_events=0, model_calls=calls, live_effects=effects,
                pending_model_calls=0, pending_live_effects=0)


def synthetic_server(path, pipe, probe_pid, effect):
    owner = Identity(os.getpid(), 'a'*32)
    native, probe, feed = Identity(999991, 'b'*32), Identity(probe_pid, 'c'*32), Identity(999992, 'd'*32)
    start = monotonic_ns()

    class SyntheticOwner(FooAccountingOwner):
        def snapshot(self, request, peer):
            # Explicit synthetic lossless source, refreshed at each requested barrier.
            for subject, selected in [('native', native), ('probe', probe)]:
                previous = self.rows.get(subject)
                row = observation(subject, selected, start, monotonic_ns(),
                                  sequence=previous['sequence']+1 if previous else 1,
                                  effects=11 + (effect if request['phase'] == 'after' else 0))
                row['from_ns'] = previous['through_ns'] if previous else start
                self.ingest(row, (feed.pid, os.getuid()))
            return super().snapshot(request, peer)

    service = SyntheticOwner(owner=lambda: owner, native=lambda: native, probe=lambda: probe,
        feed=lambda: feed, probe_uid=os.getuid(), feed_uid=os.getuid(), check_enrollment=lambda: None)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(path)
        listener.listen()
        pipe.send(asdict(owner))
        for _ in range(2):
            conn, _ = listener.accept()
            service.serve_connection(conn)


def _paired_ingest_server(path, report, feed_pid):
    """Real Unix peer. Lose the second ACK only after both streams commit."""
    owner = Identity(os.getpid(), 'a'*32)
    native, probe = Identity(901, 'b'*32), Identity(902, 'c'*32)
    feed = Identity(feed_pid, 'd'*32)
    calls = 0

    def observe():
        nonlocal calls
        calls += 1
        if calls == 2:
            raise _manager_observation_failure(subprocess.TimeoutExpired('systemctl', 1))
        return owner, native, probe, feed

    class LostReply(socket.socket):
        def sendall(self, data):
            raise BrokenPipeError()

    service = FooAccountingOwner(owner=lambda: owner, native=lambda: native,
        probe=lambda: probe, feed=lambda: feed, probe_uid=os.getuid(), feed_uid=os.getuid(),
        check_enrollment=lambda: None, observe_identities=observe)
    initial = service.epoch
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(path)
        server.listen()
        report.send(owner)
        first, _ = server.accept()
        service.serve_connection(first, ingest=True, stopped=Event())
        report.send((initial == service.epoch, sorted(service.pending_rows)))
        second, _ = server.accept()
        try:
            service.serve_connection(LostReply(fileno=second.detach()), ingest=True, stopped=Event())
        except BrokenPipeError:
            report.send((initial != service.epoch, {k: v['sequence'] for k, v in service.rows.items()}))
        # Wait for the sender to observe EOF before looking for an unsolicited replay.
        report.recv()
        server.setblocking(False)
        try:
            extra, _ = server.accept()
        except BlockingIOError:
            report.send(False)
        else:
            extra.close()
            report.send(True)


class AccountingOwnerTests(unittest.TestCase):
    def setUp(self):
        self.owner = Identity(os.getpid(), 'a'*32)
        self.native, self.probe, self.feed = [Identity(n, c*32) for n, c in [(901, 'b'), (902, 'c'), (903, 'd')]]
        self.service = FooAccountingOwner(owner=lambda: self.owner, native=lambda: self.native,
            probe=lambda: self.probe, feed=lambda: self.feed, probe_uid=1, feed_uid=2,
            check_enrollment=lambda: None)
        self.start = monotonic_ns()

    def test_ingest_authentication_continuity_and_counters(self):
        row = observation('native', self.native, self.start, monotonic_ns())
        with self.assertRaisesRegex(Hold, 'feed_peer'):
            self.service.ingest(row, (self.probe.pid, 2))
        self.service.ingest(row, (self.feed.pid, 2))
        for change in ({'sequence': 3}, {'sequence': 2, 'from_ns': row['through_ns']+1},
                       {'sequence': 2, 'from_ns': row['through_ns'], 'model_calls': 6},
                       {'sequence': 2, 'from_ns': row['through_ns'], 'live_effects': False}):
            with self.subTest(change=change), self.assertRaises(Hold):
                self.service.ingest(dict(row, **change), (self.feed.pid, 2))
        self.assertEqual(self.service.pending_rows['native']['model_calls'], 7)

    def test_snapshot_socket_diagnostics_use_the_canonical_request_digest(self):
        module = 'uif.stokowski_foo_accounting_owner.'
        request = dict(schema=SNAPSHOT, nonce='a'*32, phase='before',
            continuation_sha256='1'*64, deployment_sha256='2'*64, selected=asdict(self.native),
            probe_pid=self.probe.pid, through_ns=self.start)
        raw = wire(request)
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.family, connection.type = socket.AF_UNIX, socket.SOCK_STREAM
        connection.getsockopt.return_value = struct.pack('iII', self.probe.pid, 1, 0)
        with patch(module+'_read_deadline', return_value=raw), \
             patch.object(self.service, 'snapshot', return_value={'schema': SNAPSHOT}), \
             patch(module+'held_read_diagnostic') as observed:
            self.service.serve_connection(connection)
        observed.assert_called_once()
        self.assertEqual(observed.call_args.args[:3], ('accounting', 'authenticated', 'response_verified'))
        from hashlib import sha256
        self.assertEqual(observed.call_args.kwargs['operation'], sha256(raw).hexdigest())

    def test_snapshot_socket_eof_is_observed_once_without_a_frame_digest(self):
        module = 'uif.stokowski_foo_accounting_owner.'
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.family, connection.type = socket.AF_UNIX, socket.SOCK_STREAM
        connection.getsockopt.return_value = struct.pack('iII', self.probe.pid, 1, 0)
        with patch(module+'_read_deadline', return_value=b''), \
             patch(module+'held_read_diagnostic') as observed:
            with self.assertRaises(Hold):
                self.service.serve_connection(connection)
        observed.assert_called_once()
        self.assertEqual(observed.call_args.args[:3], ('accounting', 'eof', 'evidence_missing'))
        self.assertIsNone(observed.call_args.kwargs['operation'])

    def test_snapshot_socket_malformed_frame_is_redacted_as_encoding(self):
        module = 'uif.stokowski_foo_accounting_owner.'
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.family, connection.type = socket.AF_UNIX, socket.SOCK_STREAM
        connection.getsockopt.return_value = struct.pack('iII', self.probe.pid, 1, 0)
        with patch(module+'_read_deadline', return_value=b'{not-json'), \
             patch(module+'held_read_diagnostic') as observed:
            with self.assertRaises(Hold):
                self.service.serve_connection(connection)
        self.assertEqual(observed.call_args.args[:3],
                         ('accounting', 'invalid_response', 'response_encoding'))
        self.assertIsNone(observed.call_args.kwargs['operation'])

    def test_paired_telemetry_requires_two_successful_acks_and_post_pair_progress(self):
        peer = self.feed.pid, 2
        start = monotonic_ns()
        initial = {}
        for subject, identity in (('native', self.native), ('probe', self.probe)):
            row = observation(subject, identity, start, monotonic_ns())
            self.service.ingest(row, peer)
            self.service._acknowledge_ingest(row)
            initial[subject] = row
        observed = self.service.pair_observed_ns
        self.assertIsNotNone(observed)
        self.assertEqual(self.service.pair_acknowledged, {'native', 'probe'})
        self.assertIsNone(self.service.pair_logged_epoch)

        native = observation('native', self.native, start, monotonic_ns(), sequence=2,
                             calls=12, effects=17)
        native.update(from_ns=initial['native']['through_ns'], pending_model_calls=2,
                      pending_live_effects=3, lost_events=4)
        self.service.ingest(native, peer)
        self.service._acknowledge_ingest(native)
        self.assertIsNone(self.service.pair_logged_epoch)

        probe = observation('probe', self.probe, start, monotonic_ns(), sequence=2,
                            calls=13, effects=19)
        probe.update(from_ns=initial['probe']['through_ns'], pending_model_calls=5,
                     pending_live_effects=7, lost_events=11)
        with self.assertLogs('uif.stokowski_foo_accounting_owner', 'INFO') as logs:
            self.service.ingest(probe, peer)
            self.service._acknowledge_ingest(probe)
        self.assertEqual(len(logs.output), 1)
        prefix, raw = logs.output[0].split('UIF_ACCOUNTING_PAIR ', 1)
        self.assertIn('WARNING:uif.stokowski_foo_accounting_owner:', prefix)
        record = json.loads(raw)
        self.assertEqual(record, {
            'schema': 'uif.accounting-pair/1', 'epoch': self.service.epoch,
            'peers_sha256': digest([asdict(self.owner), asdict(self.native),
                                    asdict(self.probe), asdict(self.feed)]),
            'native_startup_sha256': native['startup_sha256'],
            'probe_startup_sha256': probe['startup_sha256'],
            'coverage_start_ns': start, 'observed_ns': observed,
            'covered_through_ns': min(native['through_ns'], probe['through_ns']),
            'model_calls': 25, 'live_effects': 36, 'pending_model_calls': 7,
            'pending_live_effects': 10, 'lost_events': 15,
        })
        self.assertEqual(self.service.pair_logged_epoch, self.service.epoch)
        # A later acknowledged update cannot emit another row for this epoch.
        later = dict(probe, sequence=3, from_ns=probe['through_ns'], through_ns=monotonic_ns(),
                     model_calls=14, live_effects=20)
        with self.assertNoLogs('uif.stokowski_foo_accounting_owner', 'INFO'):
            self.service.ingest(later, peer)
            self.service._acknowledge_ingest(later)

    def test_pair_survives_manager_refresh_and_lost_second_ack_is_never_replayed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'ingest.sock')
            parent, child = multiprocessing.Pipe()
            server = multiprocessing.Process(target=_paired_ingest_server,
                                             args=(path, child, os.getpid()))
            server.start()
            child.close()
            try:
                identity = parent.recv()
                def send(subject, selected):
                    packet = observation(subject, selected, self.start, monotonic_ns())
                    _forward_packet(None, packet, endpoint=SimpleNamespace(path=path, uid=os.getuid()),
                                    owner=lambda: identity, selected=identity, stopped=Event())
                send('native', self.native)
                self.assertEqual(parent.recv(), (True, ['native']))
                with self.assertRaisesRegex(Hold, 'effect_reader_ingest_eof'):
                    send('probe', self.probe)
                self.assertEqual(parent.recv(), (True, {'native': 1, 'probe': 1}))
                parent.send('observed')
                self.assertFalse(parent.recv())
                server.join(5)
                self.assertEqual(server.exitcode, 0)
            finally:
                parent.close()
                if server.is_alive():
                    server.terminate()
                    server.join()

    def test_startup_evidence_is_required_distinct_and_continuous(self):
        peer = self.feed.pid, 2
        self.probe = Identity(self.probe.pid, self.native.invocation)
        native = observation('native', self.native, self.start, monotonic_ns())
        missing = dict(native)
        del missing['startup_sha256']
        with self.assertRaisesRegex(Hold, 'feed_shape'):
            self.service.ingest(missing, peer)
        with self.assertRaisesRegex(Hold, 'feed_shape'):
            self.service.ingest(dict(native, schema='uif.foo-effect-accounting-observation/1'), peer)
        self.service.ingest(native, peer)
        changed = dict(native, sequence=2, from_ns=native['through_ns'], through_ns=monotonic_ns(),
                       startup_sha256='f'*64)
        with self.assertRaisesRegex(Hold, 'startup_frame'):
            self.service.ingest(changed, peer)
        probe = observation('probe', self.probe, self.start, monotonic_ns())
        self.service.ingest(probe, peer)
        request = dict(schema=SNAPSHOT, nonce='b'*32, phase='before',
            continuation_sha256='1'*64, deployment_sha256='2'*64, selected=asdict(self.native),
            probe_pid=self.probe.pid, through_ns=self.start)
        with self.assertRaisesRegex(Hold, 'startup_pair'):
            self.service.snapshot(request, (self.probe.pid, 1))

    def test_actual_client_before_after_and_detects_effect(self):
        with tempfile.TemporaryDirectory() as check_dir:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as check_socket:
                try:
                    check_socket.bind(str(Path(check_dir)/'check.sock'))
                except PermissionError as exc:
                    self.skipTest(f'Unix listener prohibited by executor sandbox: {exc}')
        module = 'uif.stokowski_foo_independent_observers.'
        for effect in (0, 1):
            with self.subTest(effect=effect), tempfile.TemporaryDirectory() as directory:
                path = str(Path(directory)/'accounting.sock')
                parent, child = multiprocessing.Pipe()
                process = multiprocessing.Process(target=synthetic_server, args=(path, child, os.getpid(), effect))
                process.start()
                self.addCleanup(lambda p=process: p.kill() if p.is_alive() else None)
                self.assertTrue(parent.poll(3))
                owner = Identity(**parent.recv())
                enrollment = dict(schema='uif.foo-effect-accounting-enrollment/1', unit='accounting.service',
                    uid=os.getuid(), socket=path, destination_unit='native.service', coverage=list(COVERAGE))
                destination = FooSelectedDestination('fixture/repo', 'native.service',
                    Path('/fixture/selector'), Path('/fixture/receipts'), Path('/fixture/entry'))
                selected = Identity(999991, 'b'*32)
                with patch(module+'protected_record', return_value=enrollment), \
                     patch(module+'bind_control_systemd_identity', return_value=lambda: owner), \
                     patch(module+'bind_foo_live_destination_observer', return_value=lambda _: (selected, 'e'*64, 'f'*64)):
                    trace = bind_foo_accounted_read_trace(enrollment_path=Path('/fixture/enrollment'),
                        enrollment_sha256=digest(enrollment), destination=destination, include_coverage=True)
                    if effect:
                        with self.assertRaisesRegex(Hold, 'discontinuous_or_effect'):
                            trace(lambda: (selected, '1'*64), '2'*64, '3'*64)
                    else:
                        result, epoch, baseline, calls, effects = trace(lambda: (selected, '1'*64), '2'*64, '3'*64)
                        self.assertEqual((calls, effects), (14, 22))
                        self.assertRegex(epoch, '^[a-f0-9]{64}$')
                        self.assertRegex(baseline, '^[a-f0-9]{64}$')
                        self.assertEqual((result.model_calls, result.live_effects), (0, False))
                process.join(3)
                self.assertEqual(process.exitcode, 0)

    def test_missing_lost_and_pending_coverage(self):
        request = dict(schema=SNAPSHOT, nonce='a'*32, phase='before',
            continuation_sha256='1'*64, deployment_sha256='2'*64, selected=asdict(self.native),
            probe_pid=self.probe.pid, through_ns=self.start)
        with self.assertRaisesRegex(Hold, 'missing_coverage'):
            self.service.snapshot(request, (self.probe.pid, 1))
        for subject, selected in [('native', self.native), ('probe', self.probe)]:
            self.service.ingest(observation(subject, selected, self.start, monotonic_ns()), (self.feed.pid, 2))
        with self.assertRaisesRegex(Hold, 'probe_peer'):
            self.service.snapshot(request, (self.native.pid, 1))
        self.service.rows['native']['lost_events'] = 1
        with self.assertRaisesRegex(Hold, 'incomplete_coverage'):
            self.service.snapshot(request, (self.probe.pid, 1))
        self.service.rows['native']['lost_events'] = 0
        self.service.rows['probe']['pending_model_calls'] = 1
        with self.assertRaisesRegex(Hold, 'incomplete_coverage'):
            self.service.snapshot(request, (self.probe.pid, 1))

    def test_snapshot_preserves_measured_nonzero_baselines_and_identity(self):
        request = dict(schema=SNAPSHOT, nonce='e'*32, phase='before',
            continuation_sha256='1'*64, deployment_sha256='2'*64, selected=asdict(self.native),
            probe_pid=self.probe.pid, through_ns=self.start)
        for subject, selected in [('native', self.native), ('probe', self.probe)]:
            self.service.ingest(observation(subject, selected, self.start, monotonic_ns()), (self.feed.pid, 2))
        before = self.service.snapshot(request, (self.probe.pid, 1))
        after = self.service.snapshot(dict(request, phase='after'), (self.probe.pid, 1))
        self.assertEqual((before['model_calls'], before['live_effects']), (14, 22))
        self.assertEqual(after['epoch'], before['epoch'])
        self.assertGreater(after['sequence'], before['sequence'])
        with self.assertRaisesRegex(Hold, 'bracket'):
            self.service.snapshot(dict(request, phase='after'), (self.probe.pid, 1))
        self.native = Identity(904, 'f'*32)
        with self.assertRaises(Hold):
            self.service.snapshot(request, (self.probe.pid, 1))

    def test_native_restart_requires_two_fresh_coverage_streams(self):
        peer = self.feed.pid, 2
        reader = self.probe.pid, 1
        request = dict(schema=SNAPSHOT, nonce='a'*32, phase='before',
            continuation_sha256='1'*64, deployment_sha256='2'*64, selected=asdict(self.native),
            probe_pid=self.probe.pid, through_ns=self.start)
        for name, identity in [('native', self.native), ('probe', self.probe)]:
            self.service.ingest(observation(name, identity, self.start, monotonic_ns()), peer)
        previous = self.service.snapshot(request, reader)
        self.native = Identity(self.native.pid, 'f'*32)
        start = monotonic_ns()
        fresh = dict(request, selected=asdict(self.native), through_ns=start)
        row = observation('native', self.native, start, monotonic_ns())
        with self.assertRaises(Hold):
            self.service.ingest(dict(row, sequence=2), peer)
        with self.assertRaises(Hold):
            self.service.ingest(row, (self.probe.pid, 2))
        self.assertEqual(self.service.epoch, previous['epoch'])
        self.service.ingest(row, peer)
        with self.assertRaisesRegex(Hold, 'missing_coverage'):
            self.service.snapshot(fresh, reader)
        self.service.ingest(observation('probe', self.probe, start, monotonic_ns()), peer)
        with self.assertRaisesRegex(Hold, 'bracket'):
            self.service.snapshot(dict(fresh, phase='after'), reader)
        new = self.service.snapshot(fresh, reader)
        self.assertNotEqual(new['epoch'], previous['epoch'])
        self.assertEqual(self.service.snapshot(dict(fresh, phase='after'), reader)['epoch'], new['epoch'])

    def test_feed_replacement_with_same_native_probe_requires_paired_sequence_one(self):
        peer, reader = (self.feed.pid, 2), (self.probe.pid, 1)
        request = dict(schema=SNAPSHOT, nonce='a'*32, phase='before',
            continuation_sha256='1'*64, deployment_sha256='2'*64, through_ns=self.start,
            selected=asdict(self.native), probe_pid=self.probe.pid)
        for subject, identity in [('native', self.native), ('probe', self.probe)]:
            self.service.ingest(observation(subject, identity, self.start, monotonic_ns()), peer)
        prior = self.service.snapshot(request, reader)
        old_feed = self.feed
        self.feed = Identity(self.feed.pid + 1, 'd'*31 + 'e')
        fresh_peer = self.feed.pid, 2
        start = monotonic_ns()
        native = observation('native', self.native, start, monotonic_ns())
        probe = observation('probe', self.probe, start, monotonic_ns())
        with self.assertRaisesRegex(Hold, 'feed_peer'):
            self.service.ingest(native, (old_feed.pid, 2))
        with self.assertRaisesRegex(Hold, 'feed_initial'):
            self.service.ingest(dict(native, sequence=2), fresh_peer)
        with self.assertRaisesRegex(Hold, 'startup_replayed'):
            self.service.ingest(observation('native', self.native, self.start, monotonic_ns()), fresh_peer)
        self.service.ingest(native, fresh_peer)
        self.assertEqual(self.service.generation[3], old_feed)
        self.assertEqual(self.service.epoch, prior['epoch'])
        with self.assertRaisesRegex(Hold, 'missing_coverage'):
            self.service.snapshot(request, reader)
        with self.assertRaisesRegex(Hold, 'feed_initial'):
            self.service.ingest(dict(probe, sequence=2), fresh_peer)
        self.service.ingest(probe, fresh_peer)
        current = self.service.snapshot(dict(request, nonce='b'*32, through_ns=start), reader)
        self.assertNotEqual(current['epoch'], prior['epoch'])
        self.assertEqual(self.service.generation[1:3], (self.native, self.probe))

    def test_paired_epoch_with_unresolved_work_never_qualifies(self):
        peer, reader = (self.feed.pid, 2), (self.probe.pid, 1)
        start = monotonic_ns()
        for subject, identity in [('native', self.native), ('probe', self.probe)]:
            row = observation(subject, identity, start, monotonic_ns())
            row['pending_live_effects'] = 1
            self.service.ingest(row, peer)
        request = dict(schema=SNAPSHOT, nonce='a'*32, phase='before',
            continuation_sha256='1'*64, deployment_sha256='2'*64, through_ns=start,
            selected=asdict(self.native), probe_pid=self.probe.pid)
        with self.assertRaisesRegex(Hold, 'incomplete_coverage'):
            self.service.snapshot(request, reader)
