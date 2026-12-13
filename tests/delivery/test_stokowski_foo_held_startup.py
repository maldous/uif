"""Offline startup check over a real Unix stream, with isolated role identities."""
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread, current_thread, main_thread
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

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
            _handle_retry=self.fail, _release_slot=self.fail, _startup_cleanup=self.fail)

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
