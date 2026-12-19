"""Use real descriptor locks, crash recovery and original retention offline."""
from contextlib import contextmanager
from dataclasses import asdict
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_writer_barrier as gate
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_provisioning as provision
from uif.stokowski_foo_effect_feed import observe_attempt
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_held_cutover import HeldReservation
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


def owner_directory(test, directory, intent):
    # Only substitute host UID and protected ancestry. Use real file checks,
    # inode validation, atomic publication, flock and reread on every attempt.
    directory.mkdir(mode=0o755)
    st = directory.stat()
    @contextmanager
    def opened(path, uid):
        test.assertEqual((path, uid), (directory, 0))
        fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            yield fd
        finally:
            os.close(fd)
    read = provision._read_record_at
    test.enterContext(patch.object(provision, '_protected_directory', opened))
    test.enterContext(patch.object(provision, '_read_record_at',
                            side_effect=lambda fd, name, uid: read(fd, name, os.geteuid())))
    test.enterContext(patch.object(gate, 'os', wraps=os, getresuid=lambda: (0,0,0)))
    return gate.WriterBarrier(directory, st.st_dev, st.st_ino, intent.installation_sha256,
                              intent.operation_sha256)


class WriterTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.intent = HeldOverlayIntent('a'*64, 'b'*64, 'c'*64, 'predecessor', 'd'*64, 'e'*64, 'f'*64)
        self.barrier = owner_directory(self, root/'writers', self.intent)
        self.manifest = '1'*64
        self.enterContext(patch.object(gate, '_active', None))
        self.enterContext(patch.object(gate, '_pending_successor', None))
        self.enterContext(patch.object(gate, '_active_successor', None))

    def seal(self):
        self.barrier.seal(self.intent, self.manifest, lambda: True)

    def test_measured_and_unmeasured_attempts_hold_lock(self):
        gate.enroll_writer(self.barrier)
        for context in (observe_attempt(), observe_attempt(model=True), gate.guard_send()):
            with context, self.assertRaisesRegex(Hold,'writer_busy'):
                self.seal()
        self.seal()
        for context in (observe_attempt(), observe_attempt(model=True), gate.guard_send()):
            with self.assertRaisesRegex(Hold,'writer_sealed'), context:
                self.fail('send after seal')
        with self.assertRaisesRegex(Hold, 'enrollment'):
            gate.enroll_writer(self.barrier)

    def test_cooperative_admission_is_closed_independently_of_reporting(self):
        from uif.stokowski_foo_retirement_fence import shared_retirement_fence
        gate.enroll_writer(self.barrier)
        with shared_retirement_fence(), self.assertRaisesRegex(Hold, 'writer_busy'):
            self.seal()
        self.seal()
        with self.assertRaisesRegex(Hold, 'writer_sealed'), shared_retirement_fence():
            self.fail('entered admission after seal')

    def test_exclusion_loss_identity_and_operation_drift(self):
        with self.assertRaisesRegex(Hold, 'writer_owner'):
            self.barrier.seal(self.intent, self.manifest, lambda: False)
        self.assertFalse(self.barrier.sealed(self.intent, self.manifest))
        self.seal()
        with self.assertRaisesRegex(Hold, 'writer_intent'):
            self.barrier.seal(replace(self.intent, operation_sha256='2'*64), self.manifest, lambda: True)
        with self.assertRaisesRegex(Hold, 'writer_sealed'), replace(
                self.barrier, operation_sha256='2'*64).sending():
            self.fail()
        self.assertFalse(self.barrier.sealed(self.intent, '3'*64))
        with self.assertRaisesRegex(Hold, 'directory_changed'):
            replace(self.barrier, inode=self.barrier.inode+1).sealed(self.intent, self.manifest)
        with self.assertRaisesRegex(Hold, 'original_changed'):
            self.barrier.seal(self.intent, '3'*64, lambda: True)

    def test_lost_ack_persists_under_fresh_reader(self):
        answers = iter((True, False))
        with self.assertRaisesRegex(Hold,'seal_changed'):
            self.barrier.seal(self.intent, self.manifest, lambda: next(answers))
        restarted = replace(self.barrier)
        self.assertTrue(restarted.sealed(self.intent, self.manifest))
        before = (restarted.directory/restarted.leaf).stat()
        self.seal()
        self.assertEqual((restarted.directory/restarted.leaf).stat().st_ino, before.st_ino)
        gate.enroll_writer(restarted)
        with self.assertRaisesRegex(Hold,'writer_sealed'), observe_attempt():
            self.fail()

    def test_immutable_seal_evidence_reads_under_real_exclusive_lock_without_successor_access(self):
        self.seal()
        expected = self.barrier.read_immutable_seal_evidence(self.intent, self.manifest)
        self.assertEqual(expected.barrier_sha256, self.barrier.pin)
        self.assertEqual(expected.operation_sha256, self.intent.operation_sha256)
        self.assertEqual(expected.manifest_sha256, self.manifest)
        with self.barrier._lock(gate.fcntl.LOCK_EX):
            # sealed() would acquire a second shared lock and report busy.
            self.assertEqual(self.barrier.read_immutable_seal_evidence(self.intent, self.manifest), expected)
        with patch.object(gate.WriterBarrier, '_successor_record', side_effect=AssertionError('successor read')):
            self.assertEqual(self.barrier.read_immutable_seal_evidence(self.intent, self.manifest), expected)
        with self.assertRaisesRegex(Hold, 'directory_changed'):
            replace(self.barrier, inode=self.barrier.inode + 1).read_immutable_seal_evidence(
                self.intent, self.manifest)

    def test_corrupt_seal_does_not_reopen_writes(self):
        self.seal()
        leaf = self.barrier.directory/self.barrier.leaf
        leaf.chmod(0o644)
        with self.assertRaisesRegex(Hold, 'custody'), self.barrier.sending():
            self.fail()

    def test_exact_successor_admission_retains_seal_and_rechecks_every_send(self):
        reservation = HeldReservation('2'*64, '3'*64, '4'*64, '5'*64)
        projects = ('ANQR', 'CIX', 'OffMenu', 'UIF')
        self.intent = replace(self.intent, custody_sha256=digest(dict(projects=projects,
            reservations=[asdict(reservation)])))
        self.seal()
        selected = gate.SuccessorSendReadback(self.intent.operation_sha256, '6'*64,
            self.intent.successor_release_sha256, ControlProcessIdentity(101, '7'*32),
            ('ANQR', 'CIX', 'OffMenu'), (reservation,))
        observations = [selected] * 5
        binding = self.barrier.activate_successor(self.intent, self.manifest, '6'*64,
            expected_projects=projects,
            read_successor=lambda: observations.pop(0), verify_exclusion=lambda: True)
        self.assertTrue((self.barrier.directory/self.barrier.leaf).exists())
        self.assertTrue((self.barrier.directory/self.barrier.successor_leaf).exists())
        with binding.sending():
            pass

    def test_successor_send_refuses_stale_identity_or_non_uif_unpause(self):
        reservation = HeldReservation('2'*64, '3'*64, '4'*64, '5'*64)
        projects = ('ANQR', 'CIX', 'OffMenu', 'UIF')
        self.intent = replace(self.intent, custody_sha256=digest(dict(projects=projects,
            reservations=[asdict(reservation)])))
        self.seal()
        original = gate.SuccessorSendReadback(self.intent.operation_sha256, '6'*64,
            self.intent.successor_release_sha256, ControlProcessIdentity(101, '7'*32),
            ('ANQR', 'CIX', 'OffMenu'), (reservation,))
        changed = replace(original, identity=ControlProcessIdentity(102, '8'*32))
        values = [original, changed]
        with self.assertRaisesRegex(Hold, 'successor_changed'):
            self.barrier.activate_successor(self.intent, self.manifest, '6'*64,
                expected_projects=projects, read_successor=lambda: values.pop(0), verify_exclusion=lambda: True)
        self.assertFalse(self.barrier.successor_entered())
        values = [original, original, original, original, changed]
        binding = self.barrier.activate_successor(self.intent, self.manifest, '6'*64,
            expected_projects=projects,
            read_successor=lambda: values.pop(0), verify_exclusion=lambda: True)
        with self.assertRaisesRegex(Hold, 'successor_changed'), binding.sending():
            pass
        unsafe = replace(original, paused_projects=('ANQR', 'OffMenu'))
        with self.assertRaisesRegex(Hold, 'successor_eligibility'):
            self.barrier.activate_successor(self.intent, self.manifest, '6'*64,
                expected_projects=projects,
                read_successor=lambda: unsafe, verify_exclusion=lambda: True)

    def test_new_process_binding_enrolls_guard_send_only_for_exact_successor(self):
        reservation = HeldReservation('2'*64, '3'*64, '4'*64, '5'*64)
        projects = ('ANQR', 'CIX', 'OffMenu', 'UIF')
        self.intent = replace(self.intent, custody_sha256=digest(dict(projects=projects,
            reservations=[asdict(reservation)])))
        self.seal()
        selected = gate.SuccessorSendReadback(self.intent.operation_sha256, '6'*64,
            self.intent.successor_release_sha256, ControlProcessIdentity(101, '7'*32),
            ('ANQR', 'CIX', 'OffMenu'), (reservation,))
        self.barrier.activate_successor(self.intent, self.manifest, '6'*64,
            expected_projects=projects, read_successor=lambda: selected, verify_exclusion=lambda: True)
        self.assertTrue(self.barrier.successor_entered())
        binding = self.barrier.bind_successor(self.intent, self.manifest,
            expected_projects=projects, read_successor=lambda: selected, verify_exclusion=lambda: True)
        with self.assertRaisesRegex(Hold, 'successor_enrollment'):
            gate.enroll_successor_writer(binding)
        gate.enroll_writer(self.barrier)
        gate.enroll_successor_writer(binding)
        with gate.guard_send(self.barrier):
            pass
        # Native's actual measured send boundary uses the no-argument form.
        with observe_attempt():
            pass

    def test_seventeen_held_reservations_are_pinned_without_storing_them(self):
        reservations = tuple(HeldReservation(f'{index:064x}', f'{index + 20:064x}',
            f'{index + 40:064x}', f'{index + 60:064x}') for index in range(1, 18))
        projects = ('ANQR', 'CIX', 'OffMenu', 'UIF')
        self.intent = replace(self.intent, custody_sha256=digest(dict(projects=projects,
            reservations=[asdict(row) for row in reservations])))
        self.seal()
        selected = gate.SuccessorSendReadback(self.intent.operation_sha256, '6'*64,
            self.intent.successor_release_sha256, ControlProcessIdentity(101, '7'*32),
            ('ANQR', 'CIX', 'OffMenu'), reservations)
        self.barrier.activate_successor(self.intent, self.manifest, '6'*64,
            expected_projects=projects, read_successor=lambda: selected, verify_exclusion=lambda: True)
        self.assertTrue(self.barrier.successor_entered())
        self.assertLess((self.barrier.directory/self.barrier.successor_leaf).stat().st_size, 4096)
        (self.barrier.directory/self.barrier.successor_leaf).chmod(0o644)
        with self.assertRaises(Hold):
            self.barrier.successor_entered()

    def test_cold_then_admitted_in_same_process(self):
        from types import SimpleNamespace
        reservation = HeldReservation('1'*64,'2'*64,'3'*64,'4'*64)
        projects = ('CIX', 'UIF')
        self.intent = replace(self.intent, custody_sha256=digest(dict(projects=projects,
            reservations=[asdict(reservation)])))
        self.seal()
        selected = gate.SuccessorSendReadback(self.intent.operation_sha256, '6'*64,
            self.intent.successor_release_sha256, ControlProcessIdentity(101, '7'*32),
            ('CIX',), (reservation,))
        called = []
        def readers():
            called.append(True)
            return (lambda: selected, lambda: True)
        pending = gate.DeferredSuccessor(self.barrier, self.intent, self.manifest,
            selected.selection_sha256, projects, readers)
        row = dict(isolated_direction='forward', installation_sha256=self.intent.installation_sha256,
                   operation_sha256=self.intent.operation_sha256, release_sha256=selected.release_sha256,
                   selection_sha256=selected.selection_sha256)
        config = SimpleNamespace(writer_barrier=self.barrier, release_sha256=selected.release_sha256,
                                 installation_sha256=self.intent.installation_sha256)
        self.assertFalse(gate.successor_ready())
        pending.check_scope(SimpleNamespace(barrier=self.barrier, row=row), config)
        for key, value in (('isolated_direction','rollback'),('release_sha256','8'*64),
                           ('selection_sha256','9'*64), ('operation_sha256','0'*64)):
            with self.assertRaisesRegex(Hold, 'successor_scope'):
                pending.check_scope(SimpleNamespace(barrier=self.barrier,row={**row,key:value}), config)
        from uif.stokowski_foo_normal_owner_configuration import enroll_configured_writer
        from uif.stokowski_foo_held_transport import HeldReadBinding
        binding = object.__new__(HeldReadBinding)
        binding.row, binding.barrier = row, self.barrier
        with self.assertRaisesRegex(Hold, 'configured_writer_ports'):
            enroll_configured_writer(config, (binding, object()))
        with self.assertRaisesRegex(Hold, 'successor_scope'):
            enroll_configured_writer(config, (binding, replace(pending, selection='9'*64)))
        self.assertIsNone(gate._active)
        enroll_configured_writer(config, (binding, pending))
        with self.assertRaisesRegex(Hold, 'successor_missing'), observe_attempt():
            self.fail('send before distinct admission')
        self.assertFalse(gate.successor_ready())
        self.assertEqual(called, [])
        self.barrier.activate_successor(self.intent, self.manifest, '6'*64,
            expected_projects=projects, read_successor=lambda: selected, verify_exclusion=lambda: True)
        self.assertTrue(gate.successor_ready())
        with observe_attempt(), pending.sending():
            self.assertEqual(len(called), 3)
        with self.assertRaisesRegex(Hold, 'successor_scope'), replace(pending, selection='9'*64).sending():
            self.fail('send under wrong selection')
        selected = replace(selected, identity=ControlProcessIdentity(102, '8'*32))
        with self.assertRaises(Hold), observe_attempt():
            self.fail('send under new invocation')
