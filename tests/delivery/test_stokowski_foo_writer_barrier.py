"""Use real descriptor locks, crash recovery and original retention offline."""
from contextlib import contextmanager
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_writer_barrier as gate
from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_provisioning as provision
from uif.stokowski_foo_effect_feed import observe_attempt
from uif.stokowski_foo_held_cutover import HeldOverlayIntent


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

    def test_corrupt_seal_does_not_reopen_writes(self):
        self.seal()
        leaf = self.barrier.directory/self.barrier.leaf
        leaf.chmod(0o644)
        with self.assertRaisesRegex(Hold, 'custody'), self.barrier.sending():
            self.fail()
