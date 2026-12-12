"""Isolated fence behavior and real interprocess flock contention.

Only the fixture metadata reader relaxes root ownership and parent modes; it
retains regular-file, inode, no-alias, link-count and metadata-change checks.
No enrolled path or privileged operation is used.
"""
import asyncio
from hashlib import sha256
import multiprocessing
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_retirement_fence as fence
from uif.handoff_store import Hold, require, wire


def _fixture_metadata(path, fd):
    info = os.fstat(fd)
    require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1 and path.lstat() == info,
            'foo_retirement_fence_custody')
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _child_holder(connection, exclusive):
    try:
        with fence.retirement_lock(exclusive=exclusive):
            connection.send('held')
            connection.recv()
        connection.send('released')
    except BaseException as error:
        connection.send(('error', type(error).__name__, str(error)))
    finally:
        connection.close()


class RetirementFenceTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / 'fence.json'
        self.record = dict(schema=fence.SCHEMA, installation_sha256='a' * 64,
                           release_sha256='b' * 64)
        self.raw = wire(self.record)
        self.path.write_bytes(self.raw)
        self.pin = sha256(self.raw).hexdigest()
        self.enterContext(patch.dict(os.environ, {
            fence.FILE_ENV: str(self.path), fence.PIN_ENV: self.pin}))
        self.enterContext(patch.object(fence, '_metadata', side_effect=_fixture_metadata))

    def child(self, exclusive):
        context = multiprocessing.get_context('fork')
        parent, child = context.Pipe()
        process = context.Process(target=_child_holder, args=(child, exclusive))
        process.start()
        child.close()
        self.addCleanup(parent.close)
        def reap():
            if process.is_alive():
                process.terminate()
            process.join(5)
            if process.is_alive():
                process.kill()
                process.join(5)
        self.addCleanup(reap)
        self.assertTrue(parent.poll(5), 'child did not acquire or refuse within timeout')
        self.assertEqual(parent.recv(), 'held')
        return process, parent

    def test_shared_and_exclusive_read_exact_record_without_changes(self):
        before = self.path.stat()
        for exclusive in (False, True):
            with self.subTest(exclusive=exclusive), fence.retirement_lock(exclusive=exclusive) as current:
                self.assertEqual(current(), self.record)
                copied = current()
                copied['schema'] = 'changed'
                self.assertEqual(current(), self.record)
        self.assertEqual(self.path.read_bytes(), self.raw)
        after = self.path.stat()
        self.assertEqual((before.st_ino, before.st_size, before.st_mtime_ns),
                         (after.st_ino, after.st_size, after.st_mtime_ns))

    def test_unenrolled_shared_is_noop_but_exclusive_refuses(self):
        os.environ.pop(fence.FILE_ENV)
        os.environ.pop(fence.PIN_ENV)
        with fence.retirement_lock(exclusive=False) as current:
            self.assertIsNone(current)
        with fence.shared_retirement_fence():
            pass
        with self.assertRaisesRegex(Hold, 'enrollment'):
            with fence.retirement_lock(exclusive=True):
                self.fail('exclusive operation entered without enrollment')

    def test_partial_enrollment_refuses_every_mode(self):
        for missing in (fence.FILE_ENV, fence.PIN_ENV):
            for exclusive in (False, True):
                with self.subTest(missing=missing, exclusive=exclusive), patch.dict(os.environ):
                    os.environ.pop(missing)
                    with self.assertRaisesRegex(Hold, 'enrollment'):
                        with fence.retirement_lock(exclusive=exclusive):
                            self.fail('partial enrollment entered')

    def test_digest_and_record_schema_fail_closed(self):
        with patch.dict(os.environ, {fence.PIN_ENV: 'c' * 64}):
            with self.assertRaisesRegex(Hold, 'digest'):
                with fence.retirement_lock(exclusive=True):
                    pass
        invalid = wire(self.record | {'extra': True})
        self.path.write_bytes(invalid)
        with patch.dict(os.environ, {fence.PIN_ENV: sha256(invalid).hexdigest()}):
            with self.assertRaisesRegex(Hold, 'record'):
                with fence.retirement_lock(exclusive=True):
                    pass

    def test_noncanonical_json_refuses(self):
        invalid = self.raw + b'\n'
        self.path.write_bytes(invalid)
        with patch.dict(os.environ, {fence.PIN_ENV: sha256(invalid).hexdigest()}):
            with self.assertRaisesRegex(Hold, 'record'):
                with fence.retirement_lock(exclusive=True):
                    pass

    def test_noncanonical_or_relative_paths_refuse(self):
        for value in ('relative', str(self.root) + '/./fence.json',
                      str(self.root) + '/../fence.json', '/'):
            with self.subTest(path=value), patch.dict(os.environ, {fence.FILE_ENV: value}):
                with self.assertRaisesRegex(Hold, 'path'):
                    with fence.retirement_lock(exclusive=True):
                        pass

    def test_symlink_and_hardlink_aliases_refuse(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.path)
        with patch.dict(os.environ, {fence.FILE_ENV: str(alias)}):
            with self.assertRaisesRegex(Hold, 'unavailable'):
                with fence.shared_retirement_fence():
                    pass
        alias.unlink()
        os.link(self.path, alias)
        with self.assertRaisesRegex(Hold, 'custody'):
            with fence.retirement_lock(exclusive=True):
                pass

    def test_replaced_inode_with_identical_bytes_refuses(self):
        with self.assertRaisesRegex(Hold, 'custody'):
            with fence.retirement_lock(exclusive=True) as current:
                replacement = self.root / 'replacement'
                replacement.write_bytes(self.raw)
                replacement.replace(self.path)
                current()

    def test_environment_and_in_place_changes_refuse_on_exit(self):
        with patch.dict(os.environ):
            with self.assertRaisesRegex(Hold, 'changed'):
                with fence.retirement_lock(exclusive=True):
                    os.environ[fence.PIN_ENV] = 'c' * 64
        with self.assertRaisesRegex(Hold, 'digest'):
            with fence.retirement_lock(exclusive=True):
                self.path.write_bytes(wire(self.record | {'release_sha256': 'c' * 64}))

    def test_shared_child_allows_shared_but_excludes_exclusive(self):
        process, channel = self.child(False)
        with fence.retirement_lock(exclusive=False):
            pass
        with self.assertRaisesRegex(Hold, 'busy'):
            with fence.retirement_lock(exclusive=True):
                pass
        channel.send('release')
        self.assertTrue(channel.poll(5))
        self.assertEqual(channel.recv(), 'released')
        process.join(5)
        self.assertEqual(process.exitcode, 0)
        with fence.retirement_lock(exclusive=True):
            pass

    def test_exclusive_child_excludes_both_modes(self):
        _, channel = self.child(True)
        for exclusive in (False, True):
            with self.subTest(exclusive=exclusive), self.assertRaisesRegex(Hold, 'busy'):
                with fence.retirement_lock(exclusive=exclusive):
                    pass
        channel.send('release')
        self.assertTrue(channel.poll(5))
        self.assertEqual(channel.recv(), 'released')

    def test_closing_one_shared_description_does_not_release_another(self):
        first = fence.retirement_lock(exclusive=False)
        second = fence.retirement_lock(exclusive=False)
        with first:
            with second:
                pass
            with self.assertRaisesRegex(Hold, 'busy'):
                with fence.retirement_lock(exclusive=True):
                    pass
        with fence.retirement_lock(exclusive=True):
            pass

    def test_operation_exception_and_cancellation_release_lock_without_remapping(self):
        for error in (RuntimeError('operation failed'), asyncio.CancelledError('cancelled')):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(type(error)) as observed:
                    with fence.shared_retirement_fence():
                        raise error
                self.assertIs(observed.exception, error)
                with fence.retirement_lock(exclusive=True):
                    pass

    def test_exclusive_cancellation_releases_description(self):
        cancellation = asyncio.CancelledError('retirement cancelled')
        with self.assertRaises(asyncio.CancelledError) as observed:
            with fence.retirement_lock(exclusive=True):
                raise cancellation
        self.assertIs(observed.exception, cancellation)
        with fence.retirement_lock(exclusive=True):
            pass

    def test_killed_holder_releases_kernel_lock(self):
        process, _ = self.child(True)
        process.terminate()
        process.join(5)
        self.assertFalse(process.is_alive())
        self.assertNotEqual(process.exitcode, 0)
        with fence.retirement_lock(exclusive=True):
            pass

    def test_missing_enrolled_file_is_never_created(self):
        self.path.unlink()
        with self.assertRaisesRegex(Hold, 'unavailable'):
            with fence.shared_retirement_fence():
                pass
        self.assertFalse(self.path.exists())

    def test_operation_oserror_is_not_mapped_as_acquisition_failure(self):
        error = PermissionError('operation-owned error')
        with self.assertRaises(PermissionError) as observed:
            with fence.shared_retirement_fence():
                raise error
        self.assertIs(observed.exception, error)


class ActualCustodyTests(TestCase):
    def test_unprotected_fixture_fails_real_custody_check(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'fence'
            path.write_bytes(b'{}')
            with path.open('rb') as stream:
                with self.assertRaisesRegex(Hold, 'custody'):
                    fence._metadata(path, stream.fileno())
