"""Native service start originals after verified selection and listening observer.

One durable manager request per direction. An ambiguous acknowledgement permits
only observation. Completed forward receipts survive a reviewed inverse; they
are historical originals rather than assertions that forward is still active.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation
from .stokowski_foo_held_installer import _port_identity
from .stokowski_foo_isolation_issuer import validate_isolation_entry
from .stokowski_foo_isolation_stop_owner import NativeUnitState, _read_native_unit
from .stokowski_foo_production_readbacks import FooSelectedDestination, bind_foo_live_destination_observer


def _start_native_unit(unit):
    # The enrolled systemd manager owns start deadlines.  A locally imposed
    # subprocess budget can cut off an accepted manager job and turn its
    # acknowledgement into an avoidable ambiguous original.
    subprocess.run(('/usr/bin/systemctl','start','--job-mode=fail',unit),check=True,
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        env={'PATH':'/usr/bin:/bin','LANG':'C','LC_ALL':'C'})


def _read_active(destination):
    return bind_foo_live_destination_observer(destination)(destination)


@dataclass(frozen=True)
class NativeStartController:
    read_stopped: Callable = _read_native_unit
    start_unit: Callable = _start_native_unit
    read_active: Callable = _read_active


@dataclass(frozen=True)
class NativeIsolationStartOwner:
    start: Callable
    observe_start: Callable


def _path(value):
    require(type(value) is str and value.startswith('/') and value != '/'
            and str(Path(value)) == value and '..' not in Path(value).parts,
            'foo_isolation_start_path')
    return Path(value)


def bind_foo_isolation_start_owner(*, enrollment_path, enrollment_sha256, intent, manifest_sha256,
        operation_directory, barrier, verify_installer_exclusion, verify_persistent_exclusion,
        read_reservations, observe_stop, verify_selected, verify_observer_ready, controller=None):
    """Return start(direction,entry_pin) and the transaction's observe_start port.

    verify_selected(intent,manifest,direction,switch_record) authenticates the
    effective selected files, unit and configuration. verify_observer_ready(
    intent,manifest,direction,entry_pin) verifies the operation's installer
    startup socket is listening. Both return True only for that exact scope.
    They must be independent of observing a successful service start.
    """
    manager = NativeStartController() if controller is None else controller
    require(type(manager) is NativeStartController and type(intent) is HeldOverlayIntent
            and isinstance(operation_directory,Path) and operation_directory.is_absolute()
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256,
            'foo_isolation_start_binding')
    readers = (manager.read_stopped,manager.read_active,verify_installer_exclusion,
               verify_persistent_exclusion,read_reservations,observe_stop,verify_selected,verify_observer_ready)
    require(all(callable(port) for port in (manager.start_unit,*readers))
            and _port_identity(manager.start_unit) not in {_port_identity(port) for port in readers}
            and _port_identity(verify_persistent_exclusion) != _port_identity(verify_installer_exclusion),
            'foo_isolation_start_ports')
    manifest = pinned_sha(manifest_sha256)
    enrollment = pinned_sha(enrollment_sha256)
    profile = protected_record(enrollment_path)
    require(type(profile) is dict and digest(profile) == enrollment and set(profile) == {
        'schema','role','installation_sha256','operation_sha256','intent_sha256','original_sha256',
        'manifest_sha256','writer_barrier_sha256','stop_enrollment_sha256','native_unit',
        'control_group','projects','directions'} and profile['schema'] == 'uif.foo-isolation-native-start/1'
        and profile['role'] == 'native' and profile['installation_sha256'] == intent.installation_sha256
        and profile['operation_sha256'] == intent.operation_sha256
        and profile['intent_sha256'] == digest(asdict(intent)) and profile['manifest_sha256'] == manifest
        and profile['writer_barrier_sha256'] == barrier.pin
        and type(profile['native_unit']) is str
        and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service',profile['native_unit'])
        and type(profile['projects']) is list and len(profile['projects']) == 6
        and profile['projects'] == sorted(set(profile['projects'])) and 'UIF' in profile['projects']
        and type(profile['directions']) is dict and set(profile['directions']) == {'forward','rollback'},
        'foo_isolation_start_enrollment')
    pinned_sha(profile['original_sha256']); pinned_sha(profile['stop_enrollment_sha256'])
    group = str(_path(profile['control_group']))
    destinations = {}
    for direction,row in profile['directions'].items():
        require(type(row) is dict and set(row) == {'destination','launcher_sha256'}
                and type(row['destination']) is dict and set(row['destination']) == {
                    'repository','unit','selection_path','receipt_root','entry_path'}
                and row['destination']['repository'] == 'maldous/uif'
                and row['destination']['unit'] == profile['native_unit'], 'foo_isolation_start_direction')
        pinned_sha(row['launcher_sha256'])
        destinations[direction] = FooSelectedDestination(**{key:value if key in ('repository','unit') else _path(value)
                                                           for key,value in row['destination'].items()})
    identity = operation_directory.lstat()

    def fenced(stop_pin):
        current = operation_directory.lstat()
        require(os.getresuid() == (0,0,0) and verify_installer_exclusion() is True
                and (current.st_dev,current.st_ino,current.st_uid,current.st_mode) ==
                    (identity.st_dev,identity.st_ino,identity.st_uid,identity.st_mode)
                and protected_record(enrollment_path) == profile
                and digest(protected_record(operation_directory/'intent.json')) == profile['original_sha256']
                and barrier.sealed(intent,manifest) and not barrier.successor_entered()
                and verify_persistent_exclusion(intent,manifest,stop_pin) is True,
                'foo_isolation_start_exclusion')
        claims = read_reservations()
        require(type(claims) is tuple and claims and all(type(row) is HeldReservation for row in claims)
                and tuple(row.fence_sha256 for row in claims) == tuple(sorted({row.fence_sha256 for row in claims}))
                and digest(dict(projects=tuple(profile['projects']),reservations=[asdict(row) for row in claims]))
                    == intent.custody_sha256 and read_reservations() == claims, 'foo_isolation_start_claims')
        return claims

    def read(fd,name):
        raw = _retained_handoff_bytes(fd,name,8192)
        row = decode(raw,limit=8192)
        require(type(row) is dict and raw == wire(row),'foo_isolation_start_original')
        return row

    def inputs(fd,direction,entry_pin):
        require(direction in destinations,'foo_isolation_start_direction')
        record = read(fd,'held-switch-'+direction+'.json')
        require(set(record) == {'schema','direction','operation_sha256','original_sha256','intent_sha256',
                'manifest_sha256','stop_entry_sha256','stop_receipt_sha256','predecessor_invocation',
                'binding_sha256','checkpoint_sha256','selection_sha256','release_sha256'}
                and digest(record) == entry_pin,'foo_isolation_start_original')
        fenced(record['stop_entry_sha256'])
        original = protected_record(operation_directory/'intent.json')
        reader = original['isolated_readers'][direction]
        release = intent.successor_release_sha256 if direction == 'forward' else intent.inverse_release
        require(record == dict(record,schema='uif.foo-isolation-switch/1',direction=direction,
                operation_sha256=intent.operation_sha256,original_sha256=digest(original),
                intent_sha256=digest(asdict(intent)),manifest_sha256=manifest,release_sha256=release,
                binding_sha256=reader['binding_sha256'],checkpoint_sha256=reader['checkpoint_sha256']),
                'foo_isolation_start_original')
        pinned_sha(record['selection_sha256'])
        stop_entry = read(fd,'held-'+('apply' if direction=='forward' else 'rollback')+'.json')
        validate_isolation_entry(stop_entry,intent=intent,manifest=manifest,original=original,barrier=barrier,
                                 phase='apply' if direction=='forward' else 'rollback')
        # Inverse lookup follows only that inverse stop. A cached forward lookup
        # never consults rollback and so cannot recurse through its observer.
        receipt = observe_stop(intent.operation_sha256,direction,digest(stop_entry))
        require(type(receipt) is dict and receipt.get('stopped') is True and receipt == dict(
                operation_sha256=intent.operation_sha256,direction=direction,entry_sha256=digest(stop_entry),
                stopped=True,custody_sha256=intent.custody_sha256,
                predecessor_invocation=stop_entry['predecessor_invocation'])
                and digest(stop_entry) == record['stop_entry_sha256']
                and digest(receipt) == record['stop_receipt_sha256']
                and stop_entry['predecessor_invocation'] == record['predecessor_invocation'],
                'foo_isolation_start_stop_original')
        stop_action = read(fd,'native-stop-'+direction+'.json')
        terminal = read(fd,'native-stopped-'+direction+'.json')
        require(stop_action.get('schema') == 'uif.foo-isolation-native-stop-action/2'
                and stop_action.get('operation_sha256') == intent.operation_sha256
                and stop_action.get('direction') == direction and stop_action.get('unit') == profile['native_unit']
                and stop_action.get('entry_sha256') == record['stop_entry_sha256']
                and stop_action.get('invocation') == record['predecessor_invocation']
                and stop_action.get('control_group') == group
                and stop_action.get('enrollment_sha256') == profile['stop_enrollment_sha256']
                and type(stop_action.get('manager')) is dict
                and type(stop_action['manager'].get('main_pid')) is int and stop_action['manager']['main_pid'] > 0
                and terminal == dict(schema='uif.foo-isolation-native-stopped/1',
                    action_sha256=digest(stop_action),receipt=receipt), 'foo_isolation_start_stop_original')
        fenced(record['stop_entry_sha256'])
        return record,stop_action['manager']['main_pid']

    def selected(direction,record,ready):
        destination = destinations[direction]
        selection = protected_record(destination.selection_path)
        require(type(selection) is dict and digest(selection) == record['selection_sha256']
                and selection.get('unit') == profile['native_unit']
                and selection.get('release_sha256') == record['release_sha256']
                and selection.get('launcher_sha256') == profile['directions'][direction]['launcher_sha256']
                and verify_selected(intent,manifest,direction,record) is True,
                'foo_isolation_start_selection')
        if ready:
            require(verify_observer_ready(intent,manifest,direction,digest(record)) is True,
                    'foo_isolation_start_observer')

    def action(direction,record,old_pid):
        return dict(schema='uif.foo-isolation-native-start-action/1',operation_sha256=intent.operation_sha256,
            direction=direction,entry_sha256=digest(record),enrollment_sha256=enrollment,
            stop_entry_sha256=record['stop_entry_sha256'],stop_receipt_sha256=record['stop_receipt_sha256'],
            unit=profile['native_unit'],previous_pid=old_pid,previous_invocation=record['predecessor_invocation'],
            launcher_sha256=profile['directions'][direction]['launcher_sha256'])

    def receipt(direction,record,process):
        return dict(operation_sha256=intent.operation_sha256,direction=direction,entry_sha256=digest(record),
            invocation=process.invocation,**{key:record[key] for key in ('release_sha256','selection_sha256',
                'binding_sha256','checkpoint_sha256','stop_entry_sha256','stop_receipt_sha256')})

    def observation(direction,record,old_pid):
        selected(direction,record,False)
        observed = manager.read_active(destinations[direction])
        require(type(observed) is tuple and len(observed) == 3 and type(observed[0]) is ControlProcessIdentity,
                'foo_isolation_start_identity')
        process,argv,launcher = observed
        require(process.pid != old_pid and process.invocation not in (
                intent.predecessor_invocation,record['predecessor_invocation'])
                and launcher == profile['directions'][direction]['launcher_sha256'],
                'foo_isolation_start_identity')
        pinned_sha(argv)
        return process,argv,launcher

    def observe(operation,direction,entry_pin):
        require(operation == intent.operation_sha256,'foo_isolation_start_operation')
        with _handoff_directory(operation_directory) as fd:
            record,old_pid = inputs(fd,direction,entry_pin)
            expected = action(direction,record,old_pid)
            require(read(fd,'native-start-'+direction+'.json') == expected,'foo_isolation_start_original')
            leaf = 'native-started-'+direction+'.json'
            if leaf in os.listdir(fd):
                saved = read(fd,leaf)
                require(set(saved) == {'schema','action_sha256','process','argv_sha256','launcher_sha256','receipt'}
                        and saved['schema'] == 'uif.foo-isolation-native-started/1'
                        and saved['action_sha256'] == digest(expected)
                        and type(saved['process']) is dict and set(saved['process']) == {'pid','invocation'},
                        'foo_isolation_start_original')
                process = ControlProcessIdentity(**saved['process'])
                require(process.pid != old_pid and process.invocation not in (
                    intent.predecessor_invocation,record['predecessor_invocation'])
                    and saved['launcher_sha256'] == expected['launcher_sha256']
                    and saved['receipt'] == receipt(direction,record,process),'foo_isolation_start_original')
                pinned_sha(saved['argv_sha256'])
                fenced(record['stop_entry_sha256'])
                return saved['receipt']
            claims = fenced(record['stop_entry_sha256'])
            process,argv,launcher = observation(direction,record,old_pid)
            saved = dict(schema='uif.foo-isolation-native-started/1',action_sha256=digest(expected),
                process=asdict(process),argv_sha256=argv,launcher_sha256=launcher,
                receipt=receipt(direction,record,process))
            def final_check():
                require(inputs(fd,direction,entry_pin) == (record,old_pid)
                        and fenced(record['stop_entry_sha256']) == claims
                        and observation(direction,record,old_pid) == (process,argv,launcher),
                        'foo_isolation_start_changed')
            _publish_private_original(fd,leaf,wire(saved),prefix='.native-started-',before_publish=final_check)
            fenced(record['stop_entry_sha256'])
            return saved['receipt']

    def start(direction,entry_pin):
        with _handoff_directory(operation_directory) as fd:
            record,old_pid = inputs(fd,direction,entry_pin)
            require('native-start-'+direction+'.json' not in os.listdir(fd),'foo_isolation_start_replay')
            claims = fenced(record['stop_entry_sha256'])
            def ready():
                require(inputs(fd,direction,entry_pin) == (record,old_pid)
                        and fenced(record['stop_entry_sha256']) == claims,'foo_isolation_start_changed')
                selected(direction,record,True)
                state = manager.read_stopped(profile['native_unit'],group)
                require(type(state) is NativeUnitState and state.unit == profile['native_unit']
                        and state.active_state == 'inactive' and state.sub_state == 'dead'
                        and state.main_pid == state.control_pid == 0 and not state.processes
                        and state.job in ('','0') and state.control_group in ('',group)
                        and state.invocation in ('',record['predecessor_invocation']),
                        'foo_isolation_start_not_stopped')
            ready()
            expected = action(direction,record,old_pid)
            _publish_private_original(fd,'native-start-'+direction+'.json',wire(expected),
                                      prefix='.native-start-',before_publish=ready)
            ready()
            manager.start_unit(profile['native_unit'])
            fenced(record['stop_entry_sha256'])
        return observe(intent.operation_sha256,direction,entry_pin)

    return NativeIsolationStartOwner(start,observe)
