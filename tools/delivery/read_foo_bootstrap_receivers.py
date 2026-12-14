"""Verify local receiver drain under an independent paired lock holder."""
from dataclasses import asdict
import os
from pathlib import Path
import stat
import subprocess

from uif.effect_authority import pinned_sha
from uif.handoff_store import require, digest
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_isolation_control import _validate_control
from uif.stokowski_foo_isolation_service_owner import _read_unit
from uif.stokowski_foo_admission_publication_transport import (
    bind_control_systemd_identity, ControlProcessIdentity,
)
from tools.delivery.bind_foo_bootstrap_exclusion import _pair, _owns_pair, _selected_installer


ROLES = ('accounting', 'custody', 'installer', 'probe')


def _roots(install, custody):
    roots = {k: Path(install[k]) for k in ('input_root', 'preparation_root', 'install_root',
                                          'probe_root', 'evidence_root', 'fence_root')}
    roots['destination_receipts'] = Path(install['destination']['receipt_root'])
    roots['freeze_journal'] = Path(custody['journal_root'])
    paths = list(roots.values())
    require(all(not a.is_relative_to(b) and not b.is_relative_to(a)
                for i, a in enumerate(paths) for b in paths[i+1:]), 'foo_bootstrap_receiver_alias')
    return roots


def _empty(name, root, lock):
    require(root.is_absolute() and root != Path('/') and root == root.resolve(strict=True),
            'foo_bootstrap_receiver_root')
    before = root.lstat()
    require(stat.S_ISDIR(before.st_mode) and before.st_uid == 0 and not before.st_mode & 0o022,
            'foo_bootstrap_receiver_root')
    expected = ['installer.lock'] if name == 'install_root' else []
    # Explicit listdir, so an unreadable or disappearing root can never appear empty.
    require(os.listdir(root) == expected, 'foo_bootstrap_receiver_pending')
    if expected:
        file = root / expected[0]
        item = file.lstat()
        require((file, (item.st_dev, item.st_ino)) == lock and stat.S_ISREG(item.st_mode)
                and item.st_uid == 0 and item.st_nlink == 1 and stat.S_IMODE(item.st_mode) == 0o600,
                'foo_bootstrap_receiver_lock')
    after = root.lstat()
    require(os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns,
            'foo_bootstrap_receiver_changed')
    return before.st_dev, before.st_ino, before.st_ctime_ns


def _fd_set(pid):
    sockets = set()
    for fd in (Path('/proc') / str(pid) / 'fd').iterdir():
        target = os.readlink(fd)
        if target.startswith('socket:['):
            require(target.endswith(']') and target[8:-1].isdecimal(), 'foo_bootstrap_receiver_fd')
            sockets.add(target[8:-1])
    return sockets


def _channels(states, endpoints):
    """Reject unknown sockets, backlogged listeners and non-local connected peers."""
    fds = {role: _fd_set(state.pid) for role, state in states.items()}
    raw = subprocess.check_output(('/usr/bin/ss', '-xanH'), timeout=3)
    rows = [line.split() for line in raw.decode('ascii', 'surrogateescape').splitlines()]
    result = {}
    for role, inodes in fds.items():
        matches = [r for r in rows if len(r) >= 8 and r[5] in inodes]
        require(len(matches) == len(inodes) and {r[5] for r in matches} == inodes,
                'foo_bootstrap_receiver_fd')
        listeners, channels = [], []
        for row in matches:
            kind, state, received, sent, local, inode, _, peer = row[:8]
            require(kind == 'u_str' and received == '0', 'foo_bootstrap_receiver_backlog')
            if state == 'LISTEN':
                listeners.append(local)
                channels.append((inode, 'listener', local))
                continue
            peers = [r for r in rows if len(r) >= 8 and r[5] == peer and r[7] == inode
                     and r[:2] == ['u_str', 'ESTAB']]
            require(state == 'ESTAB' and sent == '0' and len(peers) == 1,
                    'foo_bootstrap_receiver_connection')
            journal = peers[0][4] == '/run/systemd/journal/stdout'
            require(journal or peer in inodes, 'foo_bootstrap_receiver_peer')
            channels.append((inode, 'journald' if journal else 'internal', peer))
        require(sorted(listeners) == sorted(endpoints[role]) and _fd_set(states[role].pid) == inodes,
                'foo_bootstrap_receiver_listeners')
        result[role] = digest(sorted(channels))
    return result


def _argument(state, option):
    args = (Path('/proc') / str(state.pid) / 'cmdline').read_bytes().rstrip(b'\0').decode().split('\0')
    values = []
    for name in (option, option + '-sha256'):
        require(args.count(name) == 1 and args.index(name)+1 < len(args)
                and not any(a.startswith(name+'=') for a in args), 'foo_bootstrap_receiver_command')
        values.append(args[args.index(name)+1])
    path, pin = values
    row = protected_record(Path(path))
    require(digest(row) == pinned_sha(pin), 'foo_bootstrap_receiver_command')
    return Path(path), pin, row


def bind_foo_bootstrap_receivers(*, enrollment_path, enrollment_sha256, binding, intent, projects,
                                 role_units, installer_profile_path, installer_profile_sha256,
                                 custody_profile_path, custody_profile_sha256, holder_identity,
                                 holder_unit, retirement_path, retirement_sha256):
    """Read only the local component. No stop permission or external disposition."""
    require(type(role_units) is dict and tuple(sorted(role_units)) == ROLES
            and all(u.endswith('.service') for u in role_units.values())
            and len(set(role_units.values()) | {holder_unit, binding.units[0]}) == 6
            and type(holder_identity) is ControlProcessIdentity and holder_identity.pid != os.getpid(),
            'foo_bootstrap_receiver_binding')
    units = dict(role_units)
    owner = bind_control_systemd_identity(holder_unit)

    def locks():
        return _pair(retirement_path=retirement_path, retirement_sha256=retirement_sha256,
                     installation_sha256=intent.installation_sha256, installer_profile=installer_profile_path,
                     installer_profile_sha256=installer_profile_sha256, installer_unit=units['installer'])

    pair = locks()

    def guard():
        require(owner() == holder_identity and locks() == pair and _owns_pair(holder_identity.pid, pair),
                'foo_bootstrap_receiver_holder')
        _validate_control(protected_record(enrollment_path), enrollment_sha256, binding, intent, projects)

    def sample():
        guard()
        states = {k: _read_unit(v) for k, v in units.items()}
        require(all(s.active == 'active' and s.sub == 'running' and s.pid > 0 and s.invocation
                    and s.processes == (s.pid,) and not s.job for s in states.values())
                and len({s.pid for s in states.values()} | {holder_identity.pid}) == 5,
                'foo_bootstrap_receiver_roles')
        installed = _selected_installer(units['installer'], installer_profile_path, installer_profile_sha256)
        require((installed.pid, installed.invocation) ==
                (states['installer'].pid, states['installer'].invocation), 'foo_bootstrap_receiver_installer')
        install = protected_record(installer_profile_path)
        path, pin, custody = _argument(states['custody'], '--custody-profile')
        ppath, ppin, probe = _argument(states['probe'], '--profile')
        _, _, accounting = _argument(states['accounting'], '--enrollment')
        _, _, stream = _argument(states['accounting'], '--stream')
        require((path, pin) == (custody_profile_path, custody_profile_sha256)
                and (str(ppath), ppin) == (install['probe_profile_path'], install['probe_profile_sha256'])
                and digest(install) == installer_profile_sha256
                and install['native_unit'] == custody['native_unit'] == probe['peer_unit']
                    == accounting['destination_unit'] == binding.units[0]
                and install['installation_sha256'] == custody['installation_sha256'] == intent.installation_sha256
                and install['release_sha256'] == custody['release_sha256']
                and probe['owner_unit'] == units['probe'] and accounting['unit'] == units['accounting']
                and probe['receipt_root'] == install['probe_root']
                and all(probe[k] == install[k] for k in ('input_root', 'install_root', 'destination')),
                'foo_bootstrap_receiver_profiles')
        endpoints = dict(installer=[install['socket']], custody=[custody['socket']],
                         probe=[probe['socket']], accounting=[accounting['socket'], stream['ingest']])
        require(len({p for values in endpoints.values() for p in values}) == 5,
                'foo_bootstrap_receiver_listeners')
        channels = _channels(states, endpoints)
        roots = {k: _empty(k, v, pair[1]) for k, v in _roots(install, custody).items()}
        require(len({item[:2] for item in roots.values()}) == len(roots), 'foo_bootstrap_receiver_alias')
        guard()
        return dict(schema='uif.foo-bootstrap-receiver-coverage/1', local_only=True,
                    units=digest({k: asdict(v) for k, v in states.items()}), channels=channels, roots=roots,
                    profiles_sha256=digest([install, custody, probe, accounting, stream]),
                    holder=asdict(holder_identity))

    def read():
        result = sample()
        require(result == sample(), 'foo_bootstrap_receiver_changed')
        return result

    return read
