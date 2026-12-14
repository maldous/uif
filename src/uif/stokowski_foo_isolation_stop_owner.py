"""Enrolled Native-only systemd stop owner for the coupled isolation installer.

No pause, restart, selection or other role control is exposed. Persistent
exclusion must attest already sealed writers independently of stop observation.
An entered manager request is never retried, including after a transport loss.
Mixed mode requires the main PID to be the sole original-cgroup process. Both
modes retain their measured manager policy through verified exit.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass
from decimal import Decimal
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
from .stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation
from .stokowski_foo_held_installer import _port_identity
from .stokowski_foo_isolation_issuer import validate_isolation_entry


@dataclass(frozen=True)
class NativeUnitState:
    unit: str
    invocation: str
    active_state: str
    sub_state: str
    main_pid: int
    control_pid: int
    control_group: str
    processes: tuple[int, ...]
    kill_mode: str
    send_sigkill: bool
    restart: str
    timeout_stop_usec: int
    job: str

    def __post_init__(self):
        require(type(self.unit) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service',self.unit)
                and type(self.invocation) is str
                and (self.invocation == '' or re.fullmatch('[0-9a-f]{32}',self.invocation))
                and all(type(pid) is int and pid >= 0 for pid in (self.main_pid,self.control_pid))
                and type(self.processes) is tuple and all(type(pid) is int and pid > 0 for pid in self.processes)
                and self.processes == tuple(sorted(set(self.processes)))
                and self.kill_mode in ('control-group','mixed')
                and type(self.send_sigkill) is bool and type(self.restart) is str
                and type(self.timeout_stop_usec) is int and self.timeout_stop_usec > 0
                and type(self.job) is str, 'foo_isolation_native_state')


def _group(value):
    require(type(value) is str and value.startswith('/') and value != '/'
            and '..' not in Path(value).parts and str(Path(value)) == value,
            'foo_isolation_native_cgroup')
    return value


def _processes(group):
    """The kernel's enrolled cgroup and all child cgroups, never a process count."""
    root = Path('/sys/fs/cgroup') / _group(group).lstrip('/')
    if not root.exists():
        # A removed cgroup cannot contain a process. Missing/unreadable controller
        # mounts or parent hierarchies remain unavailable rather than empty.
        require(Path('/sys/fs/cgroup/cgroup.controllers').is_file()
                and root.parent.is_dir(), 'foo_isolation_native_cgroup_unavailable')
        return ()
    pids = set()
    def unavailable(error):
        raise error
    for path, dirs, _ in os.walk(root, followlinks=False, onerror=unavailable):
        require(not Path(path).is_symlink() and all(not (Path(path)/name).is_symlink() for name in dirs),
                'foo_isolation_native_cgroup')
        for pid in (Path(path)/'cgroup.procs').read_text().split():
            require(pid.isdecimal() and int(pid) > 0, 'foo_isolation_native_cgroup')
            pids.add(int(pid))
    return tuple(sorted(pids))


def _timeout_usec(value):
    require(type(value) is str and value and value != 'infinity', 'foo_isolation_native_timeout')
    scales = {'us':1,'ms':1000,'s':1000000,'min':60000000,'h':3600000000,'d':86400000000}
    total = Decimal(0)
    for token in value.split():
        matched = re.fullmatch(r'([0-9]+(?:[.][0-9]+)?)(us|ms|s|min|h|d)',token)
        require(matched is not None, 'foo_isolation_native_timeout')
        total += Decimal(matched[1]) * scales[matched[2]]
    require(total == int(total) and total > 0, 'foo_isolation_native_timeout')
    return int(total)


def _manager_policy(state):
    return dict(kill_mode=state.kill_mode,send_sigkill=state.send_sigkill,
                restart=state.restart,timeout_stop_usec=state.timeout_stop_usec)


def _safe_policy(policy):
    require(type(policy) is dict and set(policy) == {
        'kill_mode','send_sigkill','restart','timeout_stop_usec'}
        and policy['kill_mode'] in ('control-group','mixed') and policy['send_sigkill'] is True
        and policy['restart'] == 'no' and type(policy['timeout_stop_usec']) is int
        and 0 < policy['timeout_stop_usec'] <= 90000000, 'foo_isolation_native_manager_policy')


def _read_native_unit(unit, group):
    fields = ('Id','LoadState','ActiveState','SubState','MainPID','ControlPID','InvocationID',
              'ControlGroup','KillMode','SendSIGKILL','Restart','TimeoutStopUSec','Job')
    raw = subprocess.check_output(('/usr/bin/systemctl','show',unit,
        '--property='+','.join(fields),'--no-pager','--all'), text=True,
        stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,
        env={'PATH':'/usr/bin:/bin','LANG':'C','LC_ALL':'C'})
    require(0 < len(raw) <= 16384, 'foo_isolation_native_manager')
    rows = {}
    for line in raw.splitlines():
        key, separator, value = line.partition('=')
        require(separator and key in fields and key not in rows, 'foo_isolation_native_manager')
        rows[key] = value
    require(set(rows) == set(fields) and rows['Id'] == unit and rows['LoadState'] == 'loaded'
            and rows['Job'] in ('','0') and rows['ControlGroup'] in ('',group)
            and rows['MainPID'].isdecimal() and rows['ControlPID'].isdecimal()
            and rows['SendSIGKILL'] in ('yes','no'),
            'foo_isolation_native_manager')
    return NativeUnitState(unit,rows['InvocationID'],rows['ActiveState'],rows['SubState'],
        int(rows['MainPID']),int(rows['ControlPID']),rows['ControlGroup'],_processes(group),rows['KillMode'],
        rows['SendSIGKILL'] == 'yes',rows['Restart'],_timeout_usec(rows['TimeoutStopUSec']),rows['Job'])


def _stop_native_unit(unit):
    # Qualified manager timeouts are at most 90s. Allow transport/manager margin
    # while preserving one request even if this client eventually times out.
    subprocess.run(('/usr/bin/systemctl','stop','--job-mode=fail',unit), check=True,
                   stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=120,
                   env={'PATH':'/usr/bin:/bin','LANG':'C','LC_ALL':'C'})


@dataclass(frozen=True)
class NativeStopController:
    read_unit: Callable = _read_native_unit
    stop_unit: Callable = _stop_native_unit


@dataclass(frozen=True)
class NativeIsolationStopOwner:
    stop: Callable
    observe_stop: Callable


def bind_foo_isolation_stop_owner(*, enrollment_path, enrollment_sha256, intent, manifest_sha256,
        operation_directory, barrier, verify_installer_exclusion, verify_persistent_exclusion,
        read_reservations, observe_start=None, controller=None):
    """Supply stop/observe_stop directly to bind_coupled_isolation.

    Enrollment is independently protected and pinned. Forward uses the pinned
    predecessor invocation. Inverse resolves the authenticated forward start
    original; the future invocation is never invented at enrollment. The
    exclusion owner must fence competing systemd starts as well as writer sends.
    """
    manager = NativeStopController() if controller is None else controller
    require(type(manager) is NativeStopController and type(intent) is HeldOverlayIntent
            and isinstance(operation_directory,Path) and operation_directory.is_absolute()
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256,
            'foo_isolation_native_binding')
    readers = (manager.read_unit,verify_installer_exclusion,verify_persistent_exclusion,read_reservations)
    require(all(callable(port) for port in (manager.stop_unit,*readers))
            and _port_identity(manager.stop_unit) not in {_port_identity(port) for port in readers}
            and (observe_start is None or callable(observe_start)
                 and _port_identity(observe_start) != _port_identity(manager.stop_unit)),
            'foo_isolation_native_ports')
    require(_port_identity(verify_persistent_exclusion) != _port_identity(verify_installer_exclusion),
            'foo_isolation_native_persistent_reader')
    manifest = pinned_sha(manifest_sha256)
    profile = protected_record(enrollment_path)
    require(type(profile) is dict and digest(profile) == pinned_sha(enrollment_sha256)
            and set(profile) == {'schema','role','installation_sha256','operation_sha256',
                'intent_sha256','original_sha256','manifest_sha256','writer_barrier_sha256',
                'native_unit','control_group','projects','directions'}
            and profile['schema'] == 'uif.foo-isolation-native-stop/1' and profile['role'] == 'native'
            and profile['installation_sha256'] == intent.installation_sha256
            and profile['operation_sha256'] == intent.operation_sha256
            and profile['intent_sha256'] == digest(asdict(intent)) and profile['manifest_sha256'] == manifest
            and profile['writer_barrier_sha256'] == barrier.pin
            and type(profile['native_unit']) is str
            and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service',profile['native_unit'])
            and type(profile['projects']) is list and len(profile['projects']) == 6
            and profile['projects'] == sorted(set(profile['projects'])) and 'UIF' in profile['projects']
            and type(profile['directions']) is dict and profile['directions']
            and set(profile['directions']) in ({'forward'},{'forward','rollback'}), 'foo_isolation_native_enrollment')
    pinned_sha(profile['original_sha256'])
    group = _group(profile['control_group'])
    for direction,row in profile['directions'].items():
        require(row == ({'invocation':intent.predecessor_invocation} if direction == 'forward'
                        else {'invocation_source':'forward-start-original'})
                and (direction != 'rollback' or callable(observe_start)), 'foo_isolation_native_direction')
    identity = operation_directory.lstat()

    def fenced(entry_pin):
        current = operation_directory.lstat()
        require(os.getresuid() == (0,0,0) and verify_installer_exclusion() is True
                and (current.st_dev,current.st_ino,current.st_uid,current.st_mode) ==
                    (identity.st_dev,identity.st_ino,identity.st_uid,identity.st_mode)
                and protected_record(enrollment_path) == profile
                and digest(protected_record(operation_directory/'intent.json')) == profile['original_sha256']
                and barrier.sealed(intent,manifest) and not barrier.successor_entered()
                and verify_persistent_exclusion(intent,manifest,entry_pin) is True,
                'foo_isolation_native_exclusion')
        rows = read_reservations()
        require(type(rows) is tuple and rows and all(type(row) is HeldReservation for row in rows)
                and tuple(row.fence_sha256 for row in rows) == tuple(sorted({row.fence_sha256 for row in rows}))
                and digest(dict(projects=tuple(profile['projects']),reservations=[asdict(row) for row in rows]))
                    == intent.custody_sha256 and read_reservations() == rows,
                'foo_isolation_native_claims')
        return rows

    def read(fd,name):
        raw = _retained_handoff_bytes(fd,name,8192)
        value = decode(raw,limit=8192)
        require(type(value) is dict and raw == wire(value), 'foo_isolation_native_original')
        return value

    def held(fd,direction,entry_pin):
        require(direction in profile['directions'], 'foo_isolation_native_direction')
        fenced(entry_pin)
        original = protected_record(operation_directory/'intent.json')
        phase = 'apply' if direction == 'forward' else 'rollback'
        row = read(fd,'held-'+phase+'.json')
        validate_isolation_entry(row,intent=intent,manifest=manifest,original=original,barrier=barrier,phase=phase)
        require(digest(row) == entry_pin, 'foo_isolation_native_original')
        invocation = intent.predecessor_invocation
        if direction == 'rollback':
            forward = read(fd,'held-switch-forward.json')
            forward_stop = read(fd,'held-apply.json')
            validate_isolation_entry(forward_stop,intent=intent,manifest=manifest,
                original=original,barrier=barrier,phase='apply')
            forward_receipt = observe(intent.operation_sha256,'forward',digest(forward_stop))
            expected_reader = original['isolated_readers']['forward']
            require(set(forward) == {'schema','direction','operation_sha256','original_sha256',
                    'intent_sha256','manifest_sha256','stop_entry_sha256','stop_receipt_sha256',
                    'predecessor_invocation','binding_sha256','checkpoint_sha256','selection_sha256',
                    'release_sha256'}
                    and forward.get('schema') == 'uif.foo-isolation-switch/1'
                    and forward.get('predecessor_invocation') == intent.predecessor_invocation
                    and forward.get('binding_sha256') == expected_reader['binding_sha256']
                    and forward.get('checkpoint_sha256') == expected_reader['checkpoint_sha256']
                    and forward.get('stop_entry_sha256') == digest(forward_stop)
                    and forward.get('stop_receipt_sha256') == digest(forward_receipt)
                    and forward.get('operation_sha256') == intent.operation_sha256
                    and forward.get('original_sha256') == digest(original)
                    and forward.get('intent_sha256') == digest(asdict(intent))
                    and forward.get('manifest_sha256') == manifest
                    and forward.get('direction') == 'forward'
                    and forward.get('release_sha256') == intent.successor_release_sha256,
                    'foo_isolation_native_forward_original')
            pinned_sha(forward['selection_sha256'])
            start = observe_start(intent.operation_sha256,'forward',digest(forward))
            require(type(start) is dict and set(start) == {'operation_sha256','direction','entry_sha256',
                'invocation','release_sha256','selection_sha256','binding_sha256','checkpoint_sha256',
                'stop_entry_sha256','stop_receipt_sha256'} and start == dict(start,
                    operation_sha256=intent.operation_sha256,direction='forward',entry_sha256=digest(forward),
                    **{key:forward[key] for key in ('release_sha256','selection_sha256','binding_sha256',
                        'checkpoint_sha256','stop_entry_sha256','stop_receipt_sha256')}),
                    'foo_isolation_native_forward_original')
            invocation = start['invocation']
        require(type(invocation) is str and re.fullmatch('[0-9a-f]{32}',invocation)
                and row['predecessor_invocation'] == invocation,
                'foo_isolation_native_invocation')
        fenced(entry_pin)
        return row,invocation

    def marker(direction,entry_pin,invocation,manager_state):
        return dict(schema='uif.foo-isolation-native-stop-action/2',operation_sha256=intent.operation_sha256,
            direction=direction,entry_sha256=entry_pin,invocation=invocation,
            enrollment_sha256=enrollment_sha256,unit=profile['native_unit'],control_group=group,
            manager=manager_state)

    def observe(operation,direction,entry_pin):
        require(operation == intent.operation_sha256,'foo_isolation_native_operation')
        with _handoff_directory(operation_directory) as fd:
            row,invocation = held(fd,direction,entry_pin)
            action = read(fd,'native-stop-'+direction+'.json')
            require(type(action.get('manager')) is dict and set(action['manager']) == {'policy','main_pid','processes'},
                    'foo_isolation_native_original')
            saved = action['manager']
            _safe_policy(saved['policy'])
            require(type(saved['main_pid']) is int and saved['main_pid'] > 0
                    and type(saved['processes']) is list and saved['processes']
                    and all(type(pid) is int and pid > 0 for pid in saved['processes'])
                    and saved['processes'] == sorted(set(saved['processes']))
                    and saved['main_pid'] in saved['processes']
                    and (saved['policy']['kill_mode'] != 'mixed' or saved['processes'] == [saved['main_pid']]),
                    'foo_isolation_native_original')
            expected = marker(direction,entry_pin,invocation,saved)
            require(action == expected,'foo_isolation_native_original')
            receipt = dict(operation_sha256=intent.operation_sha256,direction=direction,
                entry_sha256=entry_pin,stopped=True,custody_sha256=intent.custody_sha256,
                predecessor_invocation=invocation)
            leaf = 'native-stopped-'+direction+'.json'
            if leaf in os.listdir(fd):
                require(read(fd,leaf) == dict(schema='uif.foo-isolation-native-stopped/1',
                    action_sha256=digest(expected),receipt=receipt),'foo_isolation_native_original')
                fenced(entry_pin)
                return receipt
            before = fenced(entry_pin)
            def stopped():
                state = manager.read_unit(profile['native_unit'],group)
                require(type(state) is NativeUnitState and state.unit == profile['native_unit']
                        and state.invocation in ('',invocation)
                        and state.active_state == 'inactive' and state.sub_state == 'dead'
                        and state.main_pid == state.control_pid == 0 and not state.processes
                        and state.control_group in ('',group) and state.job in ('','0')
                        and _manager_policy(state) == saved['policy'],
                        'foo_isolation_native_not_stopped')
            stopped()
            def final_check():
                require(fenced(entry_pin) == before,'foo_isolation_native_claims')
                stopped()
            _publish_private_original(fd,leaf,wire(dict(schema='uif.foo-isolation-native-stopped/1',
                action_sha256=digest(expected),receipt=receipt)),prefix='.native-stopped-',before_publish=final_check)
            fenced(entry_pin)
            return receipt

    def stop(actual_intent,actual_manifest,direction,entry_pin):
        require(actual_intent == intent and actual_manifest == manifest,'foo_isolation_native_operation')
        with _handoff_directory(operation_directory) as fd:
            row,invocation = held(fd,direction,entry_pin)
            require('native-stop-'+direction+'.json' not in os.listdir(fd),'foo_isolation_native_replay')
            claims = fenced(entry_pin)
            def ready():
                require(fenced(entry_pin) == claims,'foo_isolation_native_claims')
                state = manager.read_unit(profile['native_unit'],group)
                require(type(state) is NativeUnitState and state.unit == profile['native_unit']
                        and state.invocation == invocation and state.active_state == 'active'
                        and state.sub_state == 'running' and state.main_pid > 0
                        and state.control_pid == 0 and state.control_group == group
                        and state.job in ('','0') and state.main_pid in state.processes,
                        'foo_isolation_native_invocation')
                _safe_policy(_manager_policy(state))
                require(state.kill_mode != 'mixed' or state.processes == (state.main_pid,),
                        'foo_isolation_native_mixed_descendants')
                return state
            before = ready()
            expected = marker(direction,entry_pin,invocation,dict(policy=_manager_policy(before),
                main_pid=before.main_pid,processes=list(before.processes)))
            def unchanged():
                require(ready() == before,'foo_isolation_native_manager_changed')
            _publish_private_original(fd,'native-stop-'+direction+'.json',wire(expected),
                                      prefix='.native-stop-',before_publish=unchanged)
            unchanged()
            manager.stop_unit(profile['native_unit'])
            fenced(entry_pin)
        return observe(intent.operation_sha256,direction,entry_pin)

    return NativeIsolationStopOwner(stop,observe)
