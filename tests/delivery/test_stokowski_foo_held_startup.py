"""Offline startup check over a real Unix stream, with isolated role identities."""
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread, current_thread, main_thread
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import AsyncMock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif import stokowski_foo_held_startup as startup
from uif.stokowski_foo_held_checkpoint import HeldNativeFailedCheckpoint

try:
    from stokowski.pool import ConcurrencyPool
except ModuleNotFoundError:
    ConcurrencyPool = None


@skipUnless(ConcurrencyPool, 'requires pinned Core')
class HeldStartupTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.profile = self.root / 'profile'
        self.ref = self.root / 'ref'
        self.pins = {name + '_sha256': c*64 for name, c in zip(
            ('claim', 'fence', 'journal', 'replay_fence', 'owner', 'workspace', 'original'), '1234567')}
        self.row = dict(issue_id='4d77dd5b-3953-471f-aecc-a0ba78deeef1', issue_identifier='UIF-1',
                        attempt=None, state_name='investigate', status='failed', session_id=None,
                        error='uncertain', **self.pins)
        self.retry = dict(issue_id='04c15ed4-5893-4561-a2f0-61970af302dd', issue_identifier='UIF-2',
                          attempt=1, session_id=None, state_name=None, status=None, error='paused')
        self.original = HeldNativeFailedCheckpoint(dict(self.row))
        self.operation = 'a'*64
        self.refdoc = dict(schema='uif.foo-held-startup-checkpoint/2', settlements=[],
                           settlement_originals=[], settlements_sha256=digest([]), operation_sha256=self.operation,
                           native_unit='native.service', native_uid=1000, installer_unit='installer.service',
                           socket=str(self.root/'reader.sock'), project='UIF',
                           failed_sha256=digest([self.row]), retrying_sha256=digest([self.retry]),
                           predecessor_invocation='c'*32)
        self.doc = dict(schema='uif.native-retained-startup/2', project='UIF', failed=[dict(self.row)],
                        checkpoint_sha256=digest(self.refdoc), paused_projects=['UIF', 'Other'],
                        retrying=[dict(self.retry)])
        read = {self.profile: self.doc, self.ref: self.refdoc}.__getitem__
        self.enterContext(patch.object(startup, 'protected_record', side_effect=read))
        self.enterContext(patch('uif.stokowski_cloudflare.remote_authority.protected_record', side_effect=read))
        self.ids = {'installer.service': ControlProcessIdentity(101, '1'*32),
                    'native.service': ControlProcessIdentity(102, '2'*32)}
        self.enterContext(patch.object(startup, 'bind_control_systemd_identity', lambda unit: lambda: self.ids[unit]))
        client = lambda: current_thread() is main_thread()
        uid = lambda: 1000 if client() else 0
        self.enterContext(patch.object(startup, 'os', SimpleNamespace(getuid=uid, geteuid=uid,
                          getpid=lambda: 102 if client() else 101)))
        def check(conn, uid, pid):
            self.assertEqual((uid, pid), (0, 101) if client() else (1000, 102))
        self.peer = self.enterContext(patch.object(startup, '_peer_equals', side_effect=check))
        self.excluded = True
        self.reads = []
        self.errors = []
        self.server = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        self.server.bind(self.refdoc['socket'])
        self.server.listen(1)
        self.server.settimeout(3)
        self.owner = SimpleNamespace(project_name='UIF', _running=False, _tasks={}, _slot_held=set(),
            running={}, retry_attempts={}, _retry_timers={}, claimed=set(),
            pool=ConcurrencyPool(global_cap=3, per_project_caps={'UIF': 1, 'Other': 2}, paused=set()),
            _is_eligible=self.fail, _dispatch=self.fail, _schedule_retry=self.fail,
            _handle_retry=self.fail, _release_slot=self.fail, _startup_cleanup=self.fail, _tick=AsyncMock())

    def bind(self):
        return startup.bind_verified_held_startup(self.profile, digest(self.doc),
            checkpoint_path=self.ref, checkpoint_sha256=digest(self.refdoc))

    def serve(self):
        def custody(key):
            self.reads.append(key)
            return dict(self.pins)
        handler = startup.bind_held_startup_read(checkpoint_path=self.ref, checkpoint_sha256=digest(self.refdoc),
            operation_sha256=self.operation, read_captures=lambda inv: (self.original,) if inv == 'c'*32 else (),
            read_custody=custody, verify_exclusion=lambda: self.excluded)
        try:
            handler(self.server.accept()[0])
        except Hold as exc:
            self.errors.append(str(exc))

    def start(self):
        register = self.bind()
        thread = Thread(target=self.serve)
        thread.start()
        try:
            register(self.owner)
        finally:
            thread.join(5)
            self.assertFalse(thread.is_alive())

    def test_original_verified_across_owners_before_projection(self):
        self.start()
        self.assertEqual(self.reads, [self.row['issue_id']])
        self.assertEqual(self.errors, [])
        self.assertEqual(self.peer.call_count, 2)
        self.assertEqual(self.owner.pool.total_running(), 1)
        self.assertIsNone(self.owner.running[self.row['issue_id']].attempt)
        self.assertEqual(self.owner._tasks, {})

    def test_no_receipt_after_custody_change(self):
        self.pins['claim_sha256'] = 'f'*64
        with self.assertRaisesRegex(Hold, 'unverified'):
            self.start()
        self.assertIn('foo_held_checkpoint_custody_changed', self.errors)
        self.assertFalse(self.owner.running or self.owner.retry_attempts)

    def test_lost_exclusion_never_authorizes(self):
        self.excluded = False
        with self.assertRaisesRegex(Hold, 'unverified'):
            self.start()
        self.assertIn('foo_held_startup_request', self.errors)
        self.assertFalse(self.reads or self.owner.running)

    def test_predecessor_cannot_request_its_own_restore(self):
        self.ids['native.service'] = ControlProcessIdentity(102, 'c'*32)
        with self.assertRaisesRegex(Hold, 'identity'):
            self.bind()(self.owner)
        self.assertFalse(self.reads or self.owner.running)

    def test_altered_retry_value_or_unrelated_checkpoint_refused(self):
        self.doc['failed'][0]['attempt'] = 1
        with self.assertRaisesRegex(Hold, 'profile'):
            self.bind()
        self.doc['failed'][0]['attempt'] = None
        self.doc['checkpoint_sha256'] = digest(self.refdoc)
        self.doc['retrying'][0]['attempt'] = 2
        with self.assertRaisesRegex(Hold, 'profile'):
            self.bind()
        self.doc['retrying'][0]['attempt'] = 1
        self.doc['checkpoint_sha256'] = 'f'*64
        with self.assertRaisesRegex(Hold, 'profile'):
            self.bind()

    def test_old_checkpoint_cannot_certify_settlements(self):
        self.refdoc['schema'] = 'uif.foo-held-startup-checkpoint/1'
        del self.refdoc['settlements_sha256']
        self.doc['checkpoint_sha256'] = digest(self.refdoc)
        with self.assertRaisesRegex(Hold, 'startup_enrollment'):
            self.bind()

    def test_wrong_operation_refused(self):
        self.operation = 'b'*64
        with self.assertRaisesRegex(Hold, 'operation'):
            self.serve()

    def test_invalid_predecessor_invocation_refused_even_with_matching_digest(self):
        self.refdoc['predecessor_invocation'] = 'z'*32
        self.doc['checkpoint_sha256'] = digest(self.refdoc)
        with self.assertRaisesRegex(Hold, 'enrollment'):
            self.bind()

    def test_other_paused_project_never_receives_recovery(self):
        self.refdoc['project'] = self.doc['project'] = 'Other'
        self.doc['checkpoint_sha256'] = digest(self.refdoc)
        with self.assertRaisesRegex(Hold, 'enrollment'):
            self.bind()

    def isolated(self, direction):
        from dataclasses import asdict
        from time import time
        from unittest.mock import Mock
        from uif.handoff_store import decode, wire
        from uif.stokowski_foo_isolated_startup import IsolatedStartupOwners, bind_verified_isolated_startup
        from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation, HeldReadback
        from uif.stokowski_foo_held_transport import HeldReadBinding, _failed_row
        from uif.stokowski_foo_isolated_hold import parse_inert_original
        row = dict(self.row, direction=direction, attempt={'unavailable':'attempt'}, error={'unavailable':'error'})
        hold = parse_inert_original(wire(dict(schema='uif.isolated-failed-original/1', hold=row)),
                                    direction=direction)
        from hashlib import sha256
        from uif.stokowski_foo_held_installer import bind_foo_isolated_startup_reads
        self.directory = self.root / 'operation'
        self.directory.mkdir(mode=0o700)
        self.operation = self.refdoc['operation_sha256'] = sha256(b'operation').hexdigest()
        self.projects = ('Other', 'UIF')
        self.refdoc['failed_sha256'] = digest([row])
        self.doc.update(schema='uif.native-isolated-startup/1', failed=[row], direction=direction,
                        paused_projects=list(self.projects), checkpoint_sha256=digest(self.refdoc))
        reservation = HeldReservation('2'*64, '1'*64, '3'*64, '4'*64)
        intent = HeldOverlayIntent('0'*64, '1'*64, '2'*64, 'c'*32, self.operation,
            digest(dict(projects=self.projects, reservations=[asdict(reservation)])), '3'*64)
        binding = object.__new__(HeldReadBinding)
        release = '2'*64 if direction == 'forward' else '3'*64
        binding.row = dict(isolated_direction=direction, installation_sha256='0'*64,
                           operation_sha256=self.operation, release_sha256=release,
                           selection_sha256=digest({'release':release}))
        binding.pin = digest(binding.row)
        binding.units = ('native.service', 'probe.service', 'installer.service')
        binding.uids = (1000, 0, 0)
        binding.path = self.root/'binding'
        binding.destination = SimpleNamespace(selection_path=self.root/'selection')
        binding.barrier = SimpleNamespace(pin='7'*64, sealed=lambda *_: True, successor_entered=lambda: False)
        binding.verify = lambda: self.excluded
        startup.protected_record.side_effect = {self.profile:self.doc, self.ref:self.refdoc,
            binding.path: binding.row, binding.destination.selection_path:{'release':release}}.__getitem__
        native = self.ids['native.service']
        projection = digest(dict(operation_sha256=self.operation, invocation=native.invocation, project='UIF',
            failed_sha256=self.refdoc['failed_sha256'], retrying_sha256=self.refdoc['retrying_sha256']))
        activity = HeldReadback('0'*64, release, native.invocation, int(time()), self.projects, 0, 0, (),
                                'b'*64, 'c'*64, 0, 0, projection, digest([]))
        binding.read = lambda role: (native, dict(activity=decode(wire(asdict(activity))),
            failed=_failed_row(hold), retrying=[self.retry]))
        self.review = Mock(return_value=True)
        self.ports = IsolatedStartupOwners(self.ref, digest(self.refdoc), binding,
            lambda op, inv, way: hold if (op, inv, way) == (self.operation, 'c'*32, direction) else None,
            lambda key: dict(self.pins) if key == self.row['issue_id'] else {}, lambda: (reservation,), self.review)
        other = 'forward' if direction == 'rollback' else 'rollback'
        original = dict(operation='operation', manifest='9'*64, held_intent_sha256=digest(asdict(intent)),
            writer_barrier_sha256=binding.barrier.pin, isolated_readers={
                direction:dict(binding_sha256=binding.pin, checkpoint_sha256=self.ports.checkpoint_sha256),
                other:dict(binding_sha256='2'*64, checkpoint_sha256='3'*64)})
        self.enterContext(patch('uif.stokowski_foo_held_installer.protected_record',return_value=original))
        def write(phase, epoch):
            path = self.directory / ('held-' + phase + '.json')
            path.write_bytes(wire(dict(schema='uif.foo-coupled-held-intent/1', direction=phase,
                manifest_sha256='9'*64, intent=asdict(intent), original_sha256=digest(original),
                writer_barrier_sha256=binding.barrier.pin, capture_sha256='8'*64,
                accounting_epoch=epoch, accounting_baseline='4'*64)))
            path.chmod(0o600)
        self.write_marker = write
        write('apply','1'*64)
        if direction == 'rollback':
            write('rollback','2'*64)
        self.reads_port = lambda: bind_foo_isolated_startup_reads(intent=intent, manifest_sha256='9'*64,
            operation_directory=self.directory, projects=self.projects, owners=self.ports,
            verify_installer_exclusion=lambda: self.excluded)
        self.handler, self.observe = self.reads_port()
        self.owner._observe_terminal = self.owner._claim_slot = self.owner._retains_recipient_entry = self.fail
        self.register = lambda way: bind_verified_isolated_startup(self.profile, digest(self.doc),
            checkpoint_path=self.ref, checkpoint_sha256=digest(self.refdoc), direction=way)

    def start_isolated(self, direction):
        handler = self.handler
        def serve():
            try:
                handler(self.server.accept()[0])
            except Hold as exc:
                self.errors.append(str(exc))
        register = self.register(direction)
        thread = Thread(target=serve)
        thread.start()
        try:
            register(self.owner)
        finally:
            thread.join(5)
            self.assertFalse(thread.is_alive())

    def check_isolated(self, direction):
        self.isolated(direction)
        with self.assertRaises(Hold):
            self.bind()
        with self.assertRaises(Hold):
            self.register('rollback' if direction == 'forward' else 'forward')
        self.start_isolated(direction)
        self.assertEqual(self.errors, [])
        self.assertEqual(self.owner.pool.total_running(), 1)
        self.assertEqual(self.owner.claimed, {self.row['issue_id']})
        self.assertFalse(self.owner.running or self.owner._tasks or self.owner._retry_timers)
        self.assertEqual(set(self.owner.retry_attempts), {self.retry['issue_id']})
        self.assertFalse(self.owner._claim_slot(self.row['issue_id']))
        observed = self.observe()
        self.assertEqual(observed.reservations, self.ports.read_reservations())
        self.write_marker('apply', 'b'*64)
        with self.assertRaisesRegex(Hold, 'installer_changed'):
            self.observe()
        with self.assertRaisesRegex(Hold, 'readback'):
            self.reads_port()[1]()
        if direction == 'rollback':
            self.write_marker('apply', '2'*64)
            with self.assertRaisesRegex(Hold, 'installer_history'):
                self.reads_port()
            (self.directory/'held-rollback.json').unlink()
            with self.assertRaisesRegex(Hold, 'installer_missing'):
                self.reads_port()

    def test_slow_custody_check_keeps_one_original_and_correlates_both_peers(self):
        from threading import Event
        from dataclasses import replace

        self.isolated('forward')
        refresh = Event()
        original = self.ports.verify_reviewed_start

        def slow(*args):
            self.assertTrue(refresh.wait(5))
            return original(*args)

        self.ports = replace(self.ports, verify_reviewed_start=slow)
        self.handler, self.observe = self.reads_port()
        events = []

        def capture(role, stage, outcome, reason, started, **kw):
            events.append((role, outcome, kw['operation']))
            if role == 'native' and outcome == 'timeout':
                refresh.set()

        with patch.object(startup, '_REFRESH_SECONDS', 0.02), \
             patch.object(startup, 'record_diagnostic', side_effect=capture):
            self.start_isolated('forward')
        self.assertTrue(refresh.is_set())
        self.assertFalse(self.errors)
        self.assertIn(('installer', 'observed'), [e[:2] for e in events])
        self.assertEqual(events[-1][:2], ('native', 'authenticated'))
        self.assertEqual(len({e[2] for e in events}), 1)
        self.assertEqual(self.owner.pool.total_running(), 1)

    def test_isolated_forward(self):
        self.check_isolated('forward')

    def test_isolated_inverse(self):
        self.check_isolated('rollback')

    def test_isolated_no_ack_on_custody_drift(self):
        self.isolated('forward')
        self.pins['journal_sha256'] = 'f'*64
        with self.assertRaisesRegex(Hold, 'unverified'):
            self.start_isolated('forward')
        self.assertIn('foo_isolated_startup_custody', self.errors)
        self.assertFalse(self.owner.claimed or self.owner.retry_attempts)

    def test_isolated_no_ack_without_review_or_after_admission(self):
        self.isolated('rollback')
        self.review.return_value = False
        with self.assertRaisesRegex(Hold, 'unverified'):
            self.start_isolated('rollback')
        self.assertIn('foo_isolated_startup_selection', self.errors)
        self.assertFalse(self.owner.claimed or self.owner.retry_attempts)
        self.review.return_value = True
        self.ports.binding.barrier.successor_entered = lambda: True
        with self.assertRaisesRegex(Hold, 'selection'):
            self.observe()
