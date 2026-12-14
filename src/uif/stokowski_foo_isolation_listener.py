"""Publish the manifest-dependent role handoff after placing its six inputs."""
from contextlib import contextmanager
import os
import stat

from .handoff_store import require, wire
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_isolation_site import ROLES, _enrollment, role_handoff
from .stokowski_foo_isolated_startup import IsolatedStartupOwners


def _verify_existing(target, value, verify):
    # No creation or repair on continuation, even if a file has disappeared.
    require(verify() is True and os.getresuid() == (0,)*3, 'foo_isolation_listener_scope')
    before = target.lstat()
    require(stat.S_ISREG(before.st_mode) and stat.S_IMODE(before.st_mode) == 0o444
            and before.st_uid == 0 and before.st_nlink == 1 and target.resolve(strict=True) == target
            and before.st_size == len(wire(value)) and protected_record(target) == value
            and target.read_bytes() == wire(value) and verify() is True
            and os.path.samestat(before, target.lstat()) and before.st_ctime_ns == target.lstat().st_ctime_ns,
            'foo_isolation_listener_handoff')


def _publish(target, value, verify):
    # The six enrollment reads validated the parent chain. Bind the write to
    # the same root-owned directory and never truncate an existing original.
    parent = target.parent
    fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        def check():
            info = os.fstat(fd)
            require(verify() is True and os.getresuid() == (0,)*3
                    and info.st_uid == 0 and not info.st_mode & 0o022
                    and os.path.samestat(info, parent.lstat()) and parent.resolve(strict=True) == parent,
                    'foo_isolation_listener_directory')
        check()
        output = os.open(target.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=fd)
        with os.fdopen(output, 'wb') as stream:
            stream.write(wire(value))
            stream.flush()
            os.fchmod(output, 0o444)
            os.fsync(output)
        os.fsync(fd)
        check()
        require(protected_record(target) == value and stat.S_IMODE(target.lstat().st_mode) == 0o444,
                'foo_isolation_listener_handoff')
    finally:
        os.close(fd)


@contextmanager
def serve_switch_observers(*, serve_coupled_owner, site_paths, site_pins, owners, intent,
                           manifest_sha256, peer_gid, read_successor, verify_writer_scope,
                           startup_server, control_directory, read_resume=None, verify_existing=False):
    require(type(owners) is IsolatedStartupOwners and set(site_paths) == set(site_pins) == set(ROLES)
            and all(callable(p) for p in (serve_coupled_owner, read_successor, verify_writer_scope,
                                          startup_server)), 'foo_isolation_listener_binding')
    sites = {role: _enrollment(site_paths[role], site_pins[role], role) for role in ROLES}
    target = owners.checkpoint_path.parent / 'handoff.json'
    require(all(site['handoff_path'] == str(target)
                and site_paths[role] == target.parent/'roles'/(role+'.json')
                for role,site in sites.items()), 'foo_isolation_listener_paths')
    handoff = role_handoff(sites=sites, binding=owners.binding, intent=intent, manifest_sha256=manifest_sha256)
    require(type(verify_existing) is bool, 'foo_isolation_listener_scope')
    (_verify_existing if verify_existing else _publish)(target, handoff, verify_writer_scope)
    with serve_coupled_owner(site_paths=site_paths, handoff=handoff, owners=owners,
            intent=intent, manifest_sha256=manifest_sha256, peer_gid=peer_gid,
            read_successor=read_successor, verify_writer_scope=verify_writer_scope,
            startup_server=startup_server, control_directory=control_directory, read_resume=read_resume) as ready:
        yield lambda: ready() is True and verify_writer_scope() is True and protected_record(target) == handoff
