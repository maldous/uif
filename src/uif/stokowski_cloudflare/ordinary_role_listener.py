"""Create a private listener under the enrolled role, not the service manager."""
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import stat

from ..handoff_store import require
from .ordinary_owner_transport import OwnerEndpoint


def _identity(info):
    return info.st_dev, info.st_ino, info.st_uid, info.st_gid


@contextmanager
def open_enrolled_listener(*, endpoint, group_id, backlog=16):
    """Bind only in a preprovisioned, protected role directory.

    The process that calls listen supplies the kernel peer identity. Never
    claim a manager-created listener as a non-root role by changing its mode.
    The host owner supplies the enrolled process, directory ACLs, and private
    process umask (such as 0007); this helper never chmods a socket path.
    """
    require(type(endpoint) is OwnerEndpoint and os.getuid() == os.geteuid() == endpoint.uid
            and type(group_id) is int and 0 <= group_id < 2**32-1 and os.getegid() == group_id
            and type(backlog) is int and 1 <= backlog <= 128,
            'ordinary_role_listener_identity')
    path = endpoint.path
    require(path != Path('/') and path.parent != Path('/') and path.parent.resolve(strict=True) == path.parent,
            'ordinary_role_listener_path')
    parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        parent = os.fstat(parent_fd)
        require(parent.st_uid == endpoint.uid and parent.st_gid == group_id
                and not parent.st_mode & 0o027 and stat.S_IMODE(parent.st_mode) in (0o710, 0o750),
                'ordinary_role_listener_directory')
        for ancestor in path.parent.parents:
            meta = ancestor.lstat()
            require(stat.S_ISDIR(meta.st_mode) and meta.st_uid in (0, endpoint.uid)
                    and not meta.st_mode & 0o022, 'ordinary_role_listener_ancestry')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            # Kernel bind refuses an occupied name. Never replace a stale or foreign inode.
            listener.bind(str(path))
            created = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
            try:
                require(stat.S_ISSOCK(created.st_mode) and created.st_uid == endpoint.uid
                        and created.st_gid == group_id and not created.st_mode & 0o007
                        and created.st_mode & 0o020
                        and _identity(parent) == _identity(path.parent.lstat()),
                        'ordinary_role_listener_socket')
                listener.listen(backlog)
                yield listener
            finally:
                try:
                    current = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
                except FileNotFoundError:
                    current = None
                if current is not None and stat.S_ISSOCK(current.st_mode) and (
                    current.st_dev, current.st_ino, current.st_uid
                ) == (created.st_dev, created.st_ino, endpoint.uid):
                    os.unlink(path.name, dir_fd=parent_fd)
    finally:
        os.close(parent_fd)
