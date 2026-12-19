"""Read Foo's enrolled project pause inventory without granting any control.

The live path binds the loopback dashboard to the selected Native PID through
the kernel TCP inode, as the staged verifier does.  An absent listener is not
treated as a quiet system: only a protected, matching Native-stop receipt plus
persistent exclusion can describe an intentionally stopped Native.
"""
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from pathlib import Path
import os
import re
import subprocess
from time import time

from uif.effect_authority import pinned_sha
from uif.handoff_store import Hold, decode, require
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_isolation_control import _validate_control
from uif.stokowski_foo_isolation_issuer import IsolationProjectInventory
from uif.stokowski_cloudflare.remote_authority import protected_record


@dataclass(frozen=True)
class NativeManagerState:
    active_state: str
    identity: ControlProcessIdentity | None


def _manager(unit):
    raw = subprocess.check_output(('/usr/bin/systemctl', 'show', unit,
        '--property=MainPID,InvocationID,ActiveState', '--no-pager', '--all'), text=True,
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        env={'PATH':'/usr/bin:/bin', 'LANG':'C', 'LC_ALL':'C'})
    rows = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
    require(set(rows) == {'MainPID','InvocationID','ActiveState'}
            and rows['ActiveState'] in ('active','inactive','activating','deactivating','failed')
            and rows['MainPID'].isdecimal(), 'foo_bootstrap_native_manager')
    if rows['ActiveState'] == 'active':
        require(int(rows['MainPID']) > 0, 'foo_bootstrap_native_manager')
        return NativeManagerState('active', ControlProcessIdentity(int(rows['MainPID']), rows['InvocationID']))
    require(int(rows['MainPID']) == 0 and (rows['InvocationID'] == ''
            or re.fullmatch(r'[0-9a-f]{32}', rows['InvocationID'])),
            'foo_bootstrap_native_manager')
    return NativeManagerState(rows['ActiveState'], None)


def _listener(identity):
    sockets = set()
    for line in Path('/proc/net/tcp').read_bytes().splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 10 and fields[1] == b'0100007F:1075' and fields[3] == b'0A':
            sockets.add('socket:[' + fields[9].decode('ascii') + ']')
    try:
        owned = any(os.readlink(fd) in sockets for fd in (Path('/proc')/str(identity.pid)/'fd').iterdir()
                    if fd.is_symlink())
    except (FileNotFoundError, PermissionError) as error:
        raise Hold('foo_bootstrap_native_listener') from error
    require(len(sockets) == 1 and owned, 'foo_bootstrap_native_listener')


def _sample(identity):
    _listener(identity)
    connection = HTTPConnection('127.0.0.1', 4213, timeout=4)
    try:
        connection.connect()
        _listener(identity)
        connection.request('GET', '/api/v1/state')
        response = connection.getresponse()
        require(response.status == 200, 'foo_bootstrap_native_status')
        raw = response.read(4 * 1024 * 1024 + 1)
        result = decode(raw, limit=4 * 1024 * 1024)
        _listener(identity)
        return result
    except (HTTPException, OSError) as error:
        raise Hold('foo_bootstrap_native_status') from error
    finally:
        connection.close()


def _enrollment(path, pin, binding, intent, projects):
    row = protected_record(path)
    return _validate_control(row, pin, binding, intent, projects)


def _paused(state, projects):
    require(type(state) is dict and type(state.get('projects')) is list, 'foo_bootstrap_native_sample')
    rows = state['projects']
    require(len(rows) == len(projects) and all(type(row) is dict
            and set(row) >= {'name','paused'} and type(row['name']) is str
            and type(row['paused']) is bool for row in rows), 'foo_bootstrap_native_sample')
    names = tuple(sorted(row['name'] for row in rows))
    require(names == projects and len(set(names)) == len(names), 'foo_bootstrap_native_projects')
    return tuple(sorted(row['name'] for row in rows if row['paused']))


def bind_foo_bootstrap_projects(*, enrollment_path, enrollment_sha256, binding, intent, projects,
                                native_unit, read_manager=_manager, sample=_sample,
                                read_stop_receipt=None, verify_persistent_exclusion=None,
                                read_forward_invocation=None, clock=time, cold_recovery=None):
    """Return read-only ``read_inventory`` and ``read_paused_projects`` ports.

    The stopped fallback is intentionally unavailable unless both supplied
    readers prove the same operation's Native stop and its ongoing exclusion.
    read_stop_receipt must authenticate the current operation entry and its
    action before returning the stop owner's receipt. Rollback additionally
    requires the verified forward-start invocation. No cached sample is reused.
    """
    require(type(projects) is tuple and projects == tuple(sorted(set(projects))) and len(projects) == 6
            and 'UIF' in projects and type(native_unit) is str and native_unit.endswith('.service')
            and all(callable(port) for port in (read_manager, sample, clock)),
            'foo_bootstrap_projects_binding')
    require(getattr(binding, 'units', (None,))[0] == native_unit,
            'foo_bootstrap_projects_native_unit')
    stopped_ports = (read_stop_receipt, verify_persistent_exclusion)
    require((all(callable(port) for port in stopped_ports) or stopped_ports == (None, None) or (cold_recovery is not None
                and read_stop_receipt is None and callable(verify_persistent_exclusion))),
            'foo_bootstrap_projects_stopped_ports')

    def read():
        enrollment = _enrollment(enrollment_path, enrollment_sha256, binding, intent, projects)
        state = read_manager(native_unit)
        require(type(state) is NativeManagerState, 'foo_bootstrap_native_manager')
        if state.active_state == 'active':
            before = state.identity
            require(type(before) is ControlProcessIdentity, 'foo_bootstrap_native_manager')
            paused = _paused(sample(before), projects)
            after = read_manager(native_unit)
            require(after == state, 'foo_bootstrap_native_changed')
            # A new read of protected enrollment prevents a sample from being
            # carried across selection/enrollment drift.
            require(_enrollment(enrollment_path, enrollment_sha256, binding, intent, projects) == enrollment,
                    'foo_bootstrap_projects_changed')
            return paused, int(clock())
        if cold_recovery is not None:
            from tools.delivery.recover_foo_cold import ColdRecovery
            require(type(cold_recovery) is ColdRecovery and state.active_state=='inactive'
                    and cold_recovery.directory.name==cold_recovery.approval['operation']
                    and cold_recovery.old['receipt']['operation_sha256']==intent.operation_sha256
                    and cold_recovery.group.units['native']==native_unit
                    and cold_recovery.stopped() and callable(verify_persistent_exclusion)
                    and verify_persistent_exclusion(intent,cold_recovery.originals['held-apply']) is True
                    and _enrollment(enrollment_path,enrollment_sha256,binding,intent,projects)==enrollment
                    and read_manager(native_unit)==state and cold_recovery.stopped(),'foo_bootstrap_cold_stopped')
            return projects,int(clock())
        require(state.active_state == 'inactive' and all(callable(port) for port in stopped_ports),
                'foo_bootstrap_native_startup')
        receipt = read_stop_receipt()
        require(type(receipt) is dict and set(receipt) == {
            'operation_sha256','direction','entry_sha256','stopped','custody_sha256','predecessor_invocation'}
            and receipt['operation_sha256'] == intent.operation_sha256 and receipt['stopped'] is True
            and receipt['direction'] in ('forward','rollback')
            and all(pinned_sha(receipt[key]) == receipt[key]
                    for key in ('entry_sha256','custody_sha256'))
            and type(receipt['predecessor_invocation']) is str
            and receipt['custody_sha256'] == intent.custody_sha256
            and re.fullmatch(r'[0-9a-f]{32}',receipt['predecessor_invocation'])
            and (receipt['predecessor_invocation'] == intent.predecessor_invocation
                 if receipt['direction'] == 'forward' else
                 callable(read_forward_invocation)
                 and receipt['predecessor_invocation'] != intent.predecessor_invocation
                 and receipt['predecessor_invocation'] == read_forward_invocation())
            and verify_persistent_exclusion(intent, receipt['entry_sha256']) is True
            and read_stop_receipt() == receipt and read_manager(native_unit) == state
            and _enrollment(enrollment_path, enrollment_sha256, binding, intent, projects) == enrollment,
            'foo_bootstrap_native_stopped')
        return projects, int(clock())

    def read_inventory():
        paused, observed_at = read()
        require(paused == projects, 'foo_bootstrap_projects_not_paused')
        return IsolationProjectInventory(intent.installation_sha256, enrollment_sha256, projects,
                                         paused, True, observed_at)

    def read_paused_projects():
        paused, _ = read()
        return paused

    return read_inventory, read_paused_projects
