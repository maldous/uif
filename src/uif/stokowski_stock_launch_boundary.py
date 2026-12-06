"""Pin the launch directory of the separately enrolled Foo writer App Server."""

import os
from pathlib import Path
import re
import stat

from .stokowski_native_author_receipt import PreparedAuthorWorkspace


_RELEASE_ROOT = Path("/opt/uif-stokowski")
_CWD_NAME = "stock-writer-cwd"
# Codex 0.171.0 requires empty mount targets for this metadata when its
# launch directory is read-only. These are empty directories, never inputs.
_METADATA = (".agents", ".aws", ".codex", ".git")


def stock_writer_launch_directory(release):
    """Use the existing protected release root, with a fixed per-release name."""
    if not isinstance(release, str) or not re.fullmatch(r"uif1359-[a-z0-9-]{1,64}", release):
        raise ValueError("Expected the enrolled UIF-1359 release name")
    return _RELEASE_ROOT / release / _CWD_NAME


def verify_stock_writer_launch_directory(release):
    """Read back only the pinned layout without changing ownership or mode."""
    path = stock_writer_launch_directory(release)
    for ancestor in reversed(path.parents):
        info = ancestor.lstat()
        if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (0, 0) or info.st_mode & 0o022:
            raise ValueError("Stock writer launch directory has an unprotected ancestor")
    _verify_read_only_directory(path)
    if sorted(entry.name for entry in path.iterdir()) != list(_METADATA):
        raise ValueError("Stock writer launch directory contains unexpected entries")
    for name in _METADATA:
        marker = path / name
        _verify_read_only_directory(marker)
        if any(marker.iterdir()):
            raise ValueError("Stock writer launch metadata must be empty")
    return path


def _verify_read_only_directory(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (0, 0)
            or stat.S_IMODE(info.st_mode) != 0o555):
        raise ValueError("Stock writer launch directory must be root-owned and read-only")


def render_stock_writer_launch_dropin(release):
    """Render only the workdir for the separately pinned private writer unit.

    The existing owner supplies the base unit, credential and tool policy.
    This rendering neither defines nor starts a service.
    """
    return f"[Service]\nWorkingDirectory={stock_writer_launch_directory(release)}\n".encode("ascii")


def _directory_identity(path, *, dir_fd=None, follow_symlinks=False):
    flags = os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC
    if not follow_symlinks:
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, dir_fd=dir_fd)
    try:
        info = os.fstat(fd)
        if info.st_nlink == 0:
            raise ValueError("Stock writer directory was removed")
        return info.st_dev, info.st_ino
    finally:
        os.close(fd)


def bind_stock_writer_isolation(release, *, owner_pid, verify_enrolled_policy):
    """Corroborate the stock author's authenticated peer with current host evidence.

    The stock sender supplies its Unix peer PID. The protected owner supplies
    the live MainPID reader and an async tool, credential, and workspace
    confinement check for the exact prepared author operation.
    """
    launch_directory = stock_writer_launch_directory(release)
    if not callable(owner_pid) or not callable(verify_enrolled_policy):
        raise ValueError("Expected the enrolled stock writer's owner and policy readers")

    def matches(prepared, pid, proc_fd):
        return (
            owner_pid() == pid
            and verify_stock_writer_launch_directory(release) == launch_directory
            and _directory_identity(prepared.workspace) == prepared.directory
            and _directory_identity("cwd", dir_fd=proc_fd, follow_symlinks=True)
            == _directory_identity(launch_directory)
        )

    async def assert_isolated(prepared, peer_pid, **thread_readback):
        if type(prepared) is not PreparedAuthorWorkspace or type(peer_pid) is not int or peer_pid <= 0:
            return False
        try:
            # Keep this proc directory open across policy observation so a new
            # process reusing the PID cannot satisfy the second cwd check.
            proc_fd = os.open(f"/proc/{peer_pid}", os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                return (
                    matches(prepared, peer_pid, proc_fd)
                    and await verify_enrolled_policy(prepared, peer_pid, **thread_readback) is True
                    and matches(prepared, peer_pid, proc_fd)
                )
            finally:
                os.close(proc_fd)
        except (OSError, ValueError):
            return False

    return assert_isolated
