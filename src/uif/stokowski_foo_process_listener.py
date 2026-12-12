"""Process-owned sockets for roles whose clients authenticate systemd MainPID."""
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import stat

from .handoff_store import require
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_foo_normal_git_custody_ingress import _socket_custody

_RUN = Path('/run')


@contextmanager
def owner_listener(endpoint, peer_gid):
    """Use a dedicated systemd RuntimeDirectory with RuntimeDirectoryPreserve=no.

    Normal shutdown unlinks only our own inode. Systemd removes the private
    directory on abrupt termination. Never take over a pre-existing socket.
    """
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == 0
            and type(peer_gid) is int and peer_gid > 0
            and os.getresuid() == (0, 0, 0) and os.getegid() == peer_gid
            and not os.environ.get('LISTEN_FDS'), 'foo_process_listener_role')
    path = endpoint.path
    require(path.parent.parent == _RUN and path.parent.resolve(strict=True) == path.parent,
            'foo_process_listener_path')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            parent = os.fstat(directory)
            require((parent.st_uid, parent.st_gid, stat.S_IMODE(parent.st_mode)) == (0, peer_gid, 0o710)
                    and os.path.samestat(parent, path.parent.lstat()), 'foo_process_listener_directory')
            server.bind(str(path))
            node = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            require(stat.S_ISSOCK(node.st_mode) and (node.st_uid, node.st_gid) == (0, peer_gid)
                    and os.path.samestat(parent, path.parent.lstat()), 'foo_process_listener_node')
            try:
                os.chmod(path.name, 0o660, dir_fd=directory)
                require(_socket_custody(endpoint, peer_gid) == (node.st_dev, node.st_ino),
                        'foo_process_listener_identity')
                server.listen(8)
                yield server
            finally:
                try:
                    current = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    require(os.path.samestat(parent, path.parent.lstat())
                            and os.path.samestat(node, current)
                            and (current.st_uid, current.st_gid) == (0, peer_gid),
                            'foo_process_listener_replaced')
                    os.unlink(path.name, dir_fd=directory)
        finally:
            os.close(directory)
