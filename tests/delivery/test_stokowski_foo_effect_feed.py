"""Local sockets and synthetic activity. No live model, authority or Git traffic."""
from dataclasses import asdict
import multiprocessing as mp
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif import stokowski_foo_effect_feed as feed
from uif.stokowski_foo_accounting_owner import FooAccountingOwner, COVERAGE, COUNTERS, INGEST, SNAPSHOT
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity as Identity
from uif.stokowski_foo_independent_observers import bind_foo_accounted_read_trace
from uif.stokowski_foo_production_readbacks import FooSelectedDestination


def listen(path, kind=socket.SOCK_STREAM):
    sock = socket.socket(socket.AF_UNIX, kind)
    sock.bind(str(path))
    sock.listen()
    return sock


def accounting_process(root, pipe, stopped):
    with listen(root/'read') as read, listen(root/'ingest') as ingest:
        pipe.send(os.getpid())
        roles = pipe.recv()
        owner = FooAccountingOwner(**{role:lambda r=role:roles[r] for role in roles},
            probe_uid=os.getuid(), feed_uid=os.getuid(), check_enrollment=lambda:None)
        receiver = threading.Thread(target=owner.serve, args=(ingest,),
                                    kwargs=dict(ingest=True, stopped=stopped), daemon=True)
        receiver.start()
        owner.serve(read, stopped=stopped)
        receiver.join(2)


def feed_process(root, pipe, stopped):
    with listen(root/'events', socket.SOCK_SEQPACKET) as server:
        pipe.send(os.getpid())
        roles = pipe.recv()
        row = {('accounting' if k=='owner' else k):dict(unit=k+'.service', uid=os.getuid()) for k in roles}
        row.update(socket=str(root/'events'), ingest=str(root/'ingest'))
        def resolve(unit):
            return lambda:roles[unit.split('.')[0]]
        with patch('uif.stokowski_foo_admission_publication_transport.bind_control_systemd_identity',
                   side_effect=resolve), patch.object(feed, 'read_stream_profile', return_value=row):
            feed.serve_feed({}, server, stopped)


def native_process(root, pipe, stopped):
    pipe.send(os.getpid())
    roles = pipe.recv()
    feed.start_reporting(path=root/'events', feed=lambda:roles['feed'], feed_uid=os.getuid())
    pipe.send(True)
    while not stopped.is_set():
        if pipe.poll(.1):
            with feed.observe_attempt(model=pipe.recv()):
                pass
            pipe.send(True)


class EffectEvents(unittest.TestCase):
    def setUp(self):
        try:
            left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        except (PermissionError, OSError) as exc:
            self.skipTest(str(exc))
        self.enterContext(left)
        self.enterContext(right)
        self.selected = Identity(os.getpid(), 'e'*32)
        self.reader = feed.EventReader(right, subject='native', uid=os.getuid(), identity=lambda:self.selected)
        self.stream = feed.EventStream(left)
        self.enterContext(patch.object(feed, '_stream', self.stream))

    def sample(self):
        self.stream.emit(b'T')
        return self.reader.read()

    def test_counts_pending_failures_and_finished_activity(self):
        first = self.sample()
        with self.assertRaises(OSError):
            with feed.observe_attempt():
                pending = self.sample()
                raise OSError('synthetic denied write')
        with feed.observe_attempt(model=True):
            active = self.sample()
        final = self.sample()
        self.assertEqual(pending['from_ns'], first['through_ns'])
        self.assertEqual((pending['pending_live_effects'], active['pending_model_calls']), (1, 1))
        self.assertEqual([final[k] for k in feed.COUNTERS], [1, 1, 0, 0])

    def test_gap_poison_and_identity_change(self):
        self.stream.sequence += 1
        with self.assertRaisesRegex(Hold, 'gap'):
            self.sample()
        with self.assertRaisesRegex(Hold, 'closed'):
            self.sample()

    def test_process_change_and_lost_connection_never_count_as_idle(self):
        self.sample()
        self.selected = Identity(os.getpid(), 'a'*32)
        with self.assertRaisesRegex(Hold, 'restarted'):
            self.sample()
        self.reader.connection.close()
        with feed.observe_attempt():
            pass
        self.assertIsNone(self.stream.connection)

    def test_replacement_epoch_requires_fresh_native_and_probe_before_exact_readback(self):
        pid, uid = os.getpid(), os.getuid()
        roles = dict(owner=Identity(pid, 'a'*32), native=Identity(pid+1, 'b'*32),
                     probe=Identity(pid+2, 'c'*32), feed=Identity(pid+3, 'd'*32))
        owner = FooAccountingOwner(**{role: lambda r=role: roles[r] for role in roles},
                                   probe_uid=uid, feed_uid=uid, check_enrollment=lambda: None)

        def packet(subject, identity=None):
            return dict(schema=INGEST, subject=subject, sequence=1, coverage=list(COVERAGE),
                        selected=asdict(identity or roles[subject]), coverage_start_ns=10,
                        from_ns=10, through_ns=30, lost_events=0, **dict.fromkeys(COUNTERS, 0))

        def snapshot(phase, nonce):
            return owner.snapshot(dict(schema=SNAPSHOT, phase=phase, nonce=nonce,
                continuation_sha256='1'*64, deployment_sha256='2'*64, through_ns=20,
                selected=asdict(roles['native']), probe_pid=roles['probe'].pid),
                (roles['probe'].pid, uid))

        for subject in ('native', 'probe'):
            owner.ingest(packet(subject), (roles['feed'].pid, uid))
        before = snapshot('before', '0'*32)
        old = dict(roles)
        roles.update(native=Identity(pid+5, 'e'*32), probe=Identity(pid+6, 'f'*32),
                     feed=Identity(pid+7, '1'*32))
        with self.assertRaisesRegex(Hold, 'accounting_missing_coverage'):
            snapshot('before', '3'*32)
        with self.assertRaisesRegex(Hold, 'accounting_feed_peer'):
            owner.ingest(packet('native'), (old['feed'].pid, uid))
        owner.ingest(packet('native'), (roles['feed'].pid, uid))
        with self.assertRaisesRegex(Hold, 'accounting_feed_subject'):
            owner.ingest(packet('probe', old['probe']), (roles['feed'].pid, uid))
        with self.assertRaisesRegex(Hold, 'accounting_missing_coverage'):
            snapshot('before', '3'*32)
        owner.ingest(packet('probe'), (roles['feed'].pid, uid))
        with self.assertRaisesRegex(Hold, 'accounting_bracket'):
            snapshot('after', '0'*32)
        current = snapshot('before', '4'*32)
        after = snapshot('after', '4'*32)
        self.assertNotEqual(current['epoch'], before['epoch'])
        self.assertEqual(after['epoch'], current['epoch'])
        self.assertEqual(after['selected'], asdict(roles['native']))
        self.assertEqual(after['request_sha256'], digest(dict(schema=SNAPSHOT, phase='after', nonce='4'*32,
                         continuation_sha256='1'*64, deployment_sha256='2'*64, through_ns=20,
                         selected=asdict(roles['native']), probe_pid=roles['probe'].pid)))

    def test_real_independent_peer_streams(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        try:
            with listen(root/'check'):
                pass
        except PermissionError as exc:
            self.skipTest(str(exc))
        ctx = mp.get_context('spawn')
        stopped = ctx.Event()
        roles = dict(probe=Identity(os.getpid(), 'a'*32))
        peers, children = {}, []
        try:
            for role, target, char in (('owner', accounting_process, 'b'), ('feed', feed_process, 'c'),
                                        ('native', native_process, 'd')):
                parent, child = ctx.Pipe()
                self.enterContext(parent)
                proc = ctx.Process(target=target, args=(root, child, stopped))
                proc.start()
                children.append(proc)
                child.close()
                self.assertTrue(parent.poll(8))
                roles[role] = Identity(parent.recv(), char*32)
                peers[role] = parent
            for peer in peers.values():
                peer.send(roles)
            self.assertTrue(peers['native'].poll(5))
            self.assertTrue(peers['native'].recv())
            # Only report on a connected socket.
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as events:
                events.connect(str(root/'events'))
                probe = feed.EventStream(events)
                self.enterContext(patch.object(feed, '_stream', probe))
                heartbeat = threading.Thread(target=probe.pulse, daemon=True)
                heartbeat.start()
                enrollment = dict(schema='uif.foo-effect-accounting-enrollment/1', unit='owner.service',
                    uid=os.getuid(), socket=str(root/'read'), destination_unit='native.service',
                    coverage=list(COVERAGE))
                dest = FooSelectedDestination('fixture/repo', 'native.service', root/'selector',
                                              root/'receipts', root/'entry')
                module = 'uif.stokowski_foo_independent_observers.'
                with patch(module+'protected_record', return_value=enrollment), \
                     patch(module+'bind_control_systemd_identity', return_value=lambda:roles['owner']), \
                     patch(module+'bind_foo_live_destination_observer',
                           return_value=lambda _:(roles['native'], 'e'*64, 'f'*64)):
                    trace = bind_foo_accounted_read_trace(enrollment_path=root/'enrollment',
                        enrollment_sha256=digest(enrollment), destination=dest)
                    time.sleep(.55)
                    def sample():
                        return roles['native'], '1'*64
                    clean = trace(sample, '2'*64, '3'*64)
                    self.assertEqual((clean.model_calls, clean.live_effects), (0, False))
                    def model():
                        peers['native'].send(True)
                        self.assertTrue(peers['native'].poll(3))
                        self.assertTrue(peers['native'].recv())
                        return sample()
                    def failed():
                        with self.assertRaises(OSError):
                            with feed.observe_attempt():
                                raise OSError('synthetic write refused')
                        return sample()
                    for activity in (model, failed):
                        with self.assertRaisesRegex(Hold, 'discontinuous_or_effect'):
                            trace(activity, '2'*64, '3'*64)
                    stopped.set()
                    for proc in children:
                        proc.join(4)
                        self.assertEqual(proc.exitcode, 0)
                heartbeat.join(.4)
        finally:
            stopped.set()
            for proc in children:
                if proc.is_alive():
                    proc.terminate()
                proc.join(4)
