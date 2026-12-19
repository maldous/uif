"""Cooperative local retirement exclusion for the single-host Foo edition.

The enrolled file is the lock object itself. Never create, replace or truncate
it. Open a new description per operation, including on concurrent coroutines.
Closing one holder must never release another participant's lock.
"""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import stat

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, require, wire

FILE_ENV = 'UIF_FOO_RETIREMENT_FENCE'
PIN_ENV = FILE_ENV + '_SHA256'
SCHEMA = 'uif.foo-retirement-fence/1'


def _metadata(path, fd):
    info = os.fstat(fd)
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_gid > 0
            and stat.S_IMODE(info.st_mode) == 0o440 and info.st_nlink == 1
            and 0 < info.st_size <= 1024 and os.path.samestat(path.lstat(), info),
            'foo_retirement_fence_custody')
    for parent in path.parents:
        item = parent.lstat()
        require(stat.S_ISDIR(item.st_mode) and item.st_uid == 0 and not item.st_mode & 0o022,
                'foo_retirement_fence_parent')
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read(path, fd, pin):
    before = _metadata(path, fd)
    raw = os.pread(fd, 1025, 0)
    require(sha256(raw).hexdigest() == pinned_sha(pin), 'foo_retirement_fence_digest')
    row = decode(raw, limit=1024)
    require(set(row) == {'schema', 'installation_sha256', 'release_sha256'}
            and row['schema'] == SCHEMA and wire(row) == raw and _metadata(path, fd) == before,
            'foo_retirement_fence_record')
    for name in ('installation_sha256', 'release_sha256'):
        pinned_sha(row[name])
    return row


@contextmanager
def retirement_lock(*, exclusive):
    path_text, pin = os.environ.get(FILE_ENV), os.environ.get(PIN_ENV)
    if not exclusive and path_text is None and pin is None:
        yield None
        return
    require(path_text and pin, 'foo_retirement_fence_enrollment')
    path = Path(path_text)
    require(path.is_absolute() and path.anchor == '/' and '..' not in path.parts
            and str(path) == path_text and path != Path('/'), 'foo_retirement_fence_path')
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        original = _read(path, fd, pin)
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Hold('foo_retirement_fence_busy') from exc

        def current():
            require((os.environ.get(FILE_ENV), os.environ.get(PIN_ENV)) == (path_text, pin)
                    and _read(path, fd, pin) == original, 'foo_retirement_fence_changed')
            return original.copy()

        current()
        yield current
        current()
    finally:
        os.close(fd)


@contextmanager
def shared_retirement_fence():
    # Only map acquisition errors. An error from the operation itself must
    # remain attributable to that operation for same-original recovery.
    from contextlib import ExitStack
    with ExitStack() as stack:
        try:
            from .stokowski_foo_writer_barrier import guard_send
            stack.enter_context(guard_send())
            stack.enter_context(retirement_lock(exclusive=False))
        except OSError as exc:
            raise Hold('foo_retirement_fence_unavailable') from exc
        yield
