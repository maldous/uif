"""Unwired Linux worker primitive, not a Windmill script, issuer or admission API.

The normal-user host adapter must resolve a FILE (not a directory) under its
independently authenticated release binding and supply a non-readable O_PATH
handle. No CLI, path argument, body read, hashing, migration, fetch or output
writer exists here. A caller's JSON cannot authorize an operation.
"""
import fcntl
import os
import stat
from dataclasses import dataclass

NORMAL_FOO_USER = 1000


@dataclass(frozen=True)
class ExpectedFile:
    device: int
    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int


def compare_open_file(fd: int, expected: ExpectedFile) -> str:
    """One fstat of an already-held object; report no host identity or raw bytes."""
    if os.getuid() != NORMAL_FOO_USER or os.geteuid() != NORMAL_FOO_USER:
        return 'worker-identity-refused'
    if type(fd) is not int or fd < 0 or type(expected) is not ExpectedFile:
        return 'binding-refused'
    parts = (expected.device, expected.inode, expected.size, expected.mtime_ns, expected.ctime_ns)
    if any(type(n) is not int or n < 0 for n in parts) or expected.inode == 0:
        return 'binding-refused'
    try:
        if not hasattr(os, 'O_PATH') or not (fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_PATH):
            return 'readable-handle-refused'
        s = os.fstat(fd)
    except OSError:
        return 'handle-unavailable'
    if not stat.S_ISREG(s.st_mode) or s.st_uid != NORMAL_FOO_USER or s.st_nlink != 1:
        return 'type-owner-or-alias-refused'
    if (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns) != parts:
        return 'metadata-mismatch'
    return 'metadata-match-only'
