"""Protected manager owner for the non-Native Foo isolation service group.

Native, Authority and standby are intentionally absent from this owner.  The
ordinary installer is replaced with its group. The separately enrolled bootstrap
observer remains alive across the switch.
"""
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import select
import subprocess

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.native_composition import _handoff_directory, _publish_private_original, _retained_handoff_bytes
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_cutover import HeldOverlayIntent
from .stokowski_foo_isolation_stop_owner import _processes


_ROLES = ('accounting', 'control', 'custody', 'feed', 'installer', 'probe', 'publisher', 'source')


@dataclass(frozen=True)
class ServiceState:
    unit: str
    invocation: str
    active: str
    sub: str
    pid: int
    group: str
    processes: tuple[int, ...]
    job: str
    part_of: tuple[str, ...]

    def __post_init__(self):
        require(type(self.unit) is str and self.unit.endswith(('.service', '.socket'))
                and (self.invocation == '' or re.fullmatch('[0-9a-f]{32}', self.invocation))
                and self.active in ('active', 'inactive', 'failed') and type(self.sub) is str
                and type(self.pid) is int and self.pid >= 0 and type(self.group) is str
                and (self.group == '' or self.group.startswith('/')) and type(self.processes) is tuple
                and all(type(pid) is int and pid > 0 for pid in self.processes)
                and self.processes == tuple(sorted(set(self.processes))) and type(self.job) is str
                and type(self.part_of) is tuple and self.part_of == tuple(sorted(set(self.part_of)))
                and all(type(unit) is str and unit.endswith('.service') for unit in self.part_of),
                'foo_isolation_service_state')


@dataclass(frozen=True)
class TransientHelper:
    """A kernel-bound, systemd-owned helper awaiting exit."""
    pid: int
    pidfd: int


@dataclass(frozen=True)
class TransientHelperGone:
    """A helper reported by the manager snapshot vanished before pidfd capture."""
    pid: int


def _read_unit(unit):
    fields = ('Id','InvocationID','ActiveState','SubState','ControlGroup','Job','PartOf')
    if unit.endswith('.service'):
        fields += ('MainPID',)
    raw = subprocess.check_output(('/usr/bin/systemctl','show',unit,
        '--property='+','.join(fields),'--no-pager','--all'), text=True,
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return _observed_unit(unit,fields,raw)


def read_service_group(units):
    """One fresh manager read, with the same per-service kernel observations."""
    require(type(units) is tuple and units and len(units)==len(set(units))
            and all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service', u) for u in units),
            'foo_isolation_service_manager')
    fields=('Id','InvocationID','ActiveState','SubState','ControlGroup','Job','PartOf','MainPID')
    raw=subprocess.check_output(('/usr/bin/systemctl','show',*units,
        '--property='+','.join(fields),'--no-pager','--all'), text=True,
        stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    blocks=raw.strip().split('\n\n')
    require(len(blocks)==len(units),'foo_isolation_service_manager')
    return {u:_observed_unit(u,fields,block) for u,block in zip(units,blocks,strict=True)}


def _observed_unit(unit,fields,raw):
    rows = dict(line.split('=',1) for line in raw.splitlines() if '=' in line)
    require(len(raw.splitlines())==len(fields),'foo_isolation_service_manager')
    require(set(rows) == set(fields) and rows['Id'] == unit
            and (unit.endswith('.socket') or rows['MainPID'].isdecimal()),
            'foo_isolation_service_manager')
    return ServiceState(unit, rows['InvocationID'], rows['ActiveState'], rows['SubState'],
        int(rows['MainPID']) if unit.endswith('.service') else 0, rows['ControlGroup'],
        () if rows['ControlGroup'] == '' else _processes(rows['ControlGroup']), rows['Job'],
        tuple(sorted(rows['PartOf'].split())))


def _stop(unit):
    # Await the manager job. A second local deadline can lose its outcome.
    subprocess.run(('/usr/bin/systemctl','stop','--job-mode=fail',unit), check=True,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _reload():
    subprocess.run(('/usr/bin/systemctl','daemon-reload'), check=True,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _start(unit):
    subprocess.run(('/usr/bin/systemctl','start','--job-mode=fail',unit), check=True,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _verified_transient_helper(current, previous, pid):
    """Bind the known systemd executor helper to its pidfd before waiting.

    This is intentionally narrower than a cgroup-membership check: an ordinary
    worker may be a child of the service main process and must be refused, even
    if it is short lived.  The supported helper is systemd's root-owned executor
    directly parented by PID 1 in the enrolled service control group.
    """
    require(type(current) is ServiceState and type(previous) is ServiceState
            and type(pid) is int and pid > 0 and pid != current.pid
            and current.invocation == previous.invocation and current.group == previous.group
            and current.pid == previous.pid and pid in current.processes
            and pid not in previous.processes, 'foo_isolation_service_unknown_process')
    root = Path('/proc') / str(pid)
    try:
        executable = root.joinpath('exe').resolve(strict=True)
        name = root.joinpath('comm').read_text(encoding='ascii').strip()
        status = root.joinpath('status').read_text(encoding='ascii')
        stat_row = root.joinpath('stat').read_text(encoding='ascii')
        cgroups = root.joinpath('cgroup').read_text(encoding='ascii').splitlines()
        _, _, tail = stat_row.rpartition(')')
        fields = tail.split()
        parent_pid = int(fields[1])
    except FileNotFoundError:
        return TransientHelperGone(pid)
    except (OSError, UnicodeError, ValueError, IndexError):
        return False
    uid_rows = [line.split() for line in status.splitlines() if line.startswith('Uid:')]
    exact_group = [line for line in cgroups if line == '0::' + current.group]
    if (name != 'systemd-executor' or parent_pid != 1 or len(uid_rows) != 1
            or uid_rows[0][1:] != ['0', '0', '0', '0']
            or str(executable) not in ('/usr/lib/systemd/systemd-executor', '/lib/systemd/systemd-executor')
            or len(exact_group) != 1):
        return False
    try:
        return TransientHelper(pid, os.pidfd_open(pid, 0))
    except ProcessLookupError:
        return TransientHelperGone(pid)
    except OSError:
        return False


def _wait_for_exit(helper):
    """Wait for one already-verified PID through its pidfd, without a deadline."""
    require(type(helper) is TransientHelper and helper.pidfd >= 0,
            'foo_isolation_service_helper_event')
    fd = helper.pidfd
    try:
        poller = select.poll()
        poller.register(fd, select.POLLIN | select.POLLHUP | select.POLLERR)
        events = poller.poll()
        require(events and all(event_fd == fd for event_fd, _ in events),
                'foo_isolation_service_helper_event')
        return True
    finally:
        os.close(fd)


@dataclass(frozen=True)
class ServiceController:
    read: object = _read_unit
    stop: object = _stop
    daemon_reload: object = _reload
    start: object = _start
    verify_transient_helper: object = _verified_transient_helper
    wait_for_exit: object = _wait_for_exit


@dataclass(frozen=True)
class IsolationServiceOwner:
    stop: object
    reconcile_stop: object
    start: object
    reconcile_start: object


def bind_foo_isolation_service_owner(*, enrollment_path, enrollment_sha256, intent,
        manifest_sha256, operation_directory, direction, verify_installer_exclusion,
        verify_persistent_exclusion, verify_files, verify_reloaded, read_switch_intent, read_prior_stop,
        controller=None):
    """Bind fixed manager actions to one protected coupled operation.

    The enrollment fixes every controlled service and socket unit, prior
    invocation and cgroup.  ``read_switch_intent`` and ``read_prior_stop`` are
    authenticated owner readers.  They prevent this group from becoming a
    general systemd control surface.
    """
    manager = ServiceController() if controller is None else controller
    require(type(intent) is HeldOverlayIntent and type(manager) is ServiceController
            and isinstance(operation_directory, Path) and operation_directory.is_absolute()
            and all(callable(port) for port in (manager.read, manager.stop, manager.daemon_reload,
                manager.start, verify_installer_exclusion, verify_persistent_exclusion, verify_files, verify_reloaded,
                read_switch_intent, read_prior_stop, manager.verify_transient_helper,
                manager.wait_for_exit)), 'foo_isolation_service_binding')
    profile = protected_record(enrollment_path)
    enrollment_sha256 = pinned_sha(enrollment_sha256)
    manifest_sha256 = pinned_sha(manifest_sha256)
    require(type(profile) is dict and digest(profile) == enrollment_sha256
            and set(profile) == {'schema','installation_sha256','operation_sha256','intent_sha256',
                'manifest_sha256','native_unit','roles','start_order'}
            and profile['schema'] == 'uif.foo-isolation-service-group/1'
            and profile['installation_sha256'] == intent.installation_sha256
            and profile['operation_sha256'] == intent.operation_sha256
            and profile['intent_sha256'] == digest(asdict(intent)) and profile['manifest_sha256'] == manifest_sha256
            and type(profile['native_unit']) is str
            and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service', profile['native_unit'])
            and type(profile['roles']) is dict and set(profile['roles']) == set(_ROLES)
            and direction in ('forward','rollback') and profile['start_order'][0:2] == ['accounting','feed']
            and len(profile['start_order']) == len(_ROLES) and set(profile['start_order']) == set(_ROLES) and profile['start_order'].index('probe') > 1,
            'foo_isolation_service_enrollment')
    controlled = []
    for role, row in profile['roles'].items():
        require(type(row) is dict and set(row) == {'unit','invocation','control_group','socket_units'}
                and type(row['unit']) is str and row['unit'].endswith('.service')
                and re.fullmatch('[0-9a-f]{32}', row['invocation'])
                and type(row['control_group']) is str and row['control_group'].startswith('/')
                and type(row['socket_units']) is list and len(row['socket_units']) == len(set(row['socket_units']))
                and all(type(unit) is str and unit.endswith('.socket') for unit in row['socket_units']),
                'foo_isolation_service_roles')
        controlled.extend((row['unit'], *row['socket_units']))
    require(len(controlled) == len(set(controlled))
            and profile['native_unit'] not in controlled,
            'foo_isolation_service_units')

    def approved():
        switch, prior = read_switch_intent(), read_prior_stop()
        require(type(switch) is dict and type(prior) is dict, 'foo_isolation_service_original')
        return digest(switch), digest(prior)

    def fenced(*, files=False):
        switch_pin, prior_pin = approved()
        require(os.getresuid() == (0,0,0) and verify_installer_exclusion() is True
                and (not files or verify_files() is True)
                and verify_persistent_exclusion(intent, manifest_sha256, prior_pin) is True
                and protected_record(enrollment_path) == profile,
                'foo_isolation_service_exclusion')
        return switch_pin, prior_pin

    def states(role):
        row = profile['roles'][role]
        values = (manager.read(row['unit']), *(manager.read(unit) for unit in row['socket_units']))
        require(all(type(value) is ServiceState for value in values)
                and tuple(value.unit for value in values) == (row['unit'], *row['socket_units'])
                and all(value.job in ('','0')
                        and (not value.group and not value.processes
                             or value.processes == _processes(value.group)) for value in values),
                'foo_isolation_service_manager')
        return values

    def snapshot():
        result = {}
        for role in _ROLES:
            result[role] = []
            for value in states(role):
                row = asdict(value)
                row['processes'] = list(value.processes)
                row['part_of'] = list(value.part_of)
                result[role].append(row)
        return result

    def parsed(raw):
        require(type(raw) is dict and set(raw) == set(_ROLES),
                'foo_isolation_service_states')
        result = {}
        for role in _ROLES:
            units = (profile['roles'][role]['unit'], *profile['roles'][role]['socket_units'])
            rows = raw[role]
            require(type(rows) is list and len(rows) == len(units),
                    'foo_isolation_service_states')
            fields = {'unit','invocation','active','sub','pid','group','processes','job','part_of'}
            require(all(type(row) is dict and set(row) == fields
                        and type(row['processes']) in (list, tuple)
                        and type(row['part_of']) in (list, tuple) for row in rows),
                    'foo_isolation_service_states')
            values = tuple(ServiceState(**dict(row, processes=tuple(row['processes']),
                                                part_of=tuple(row['part_of']))) for row in rows)
            require(all(type(value) is ServiceState for value in values)
                    and tuple(value.unit for value in values) == units,
                    'foo_isolation_service_states')
            result[role] = values
        return result

    def parked(value, previous):
        return (value.active in ('inactive','failed')
                and value.sub == ('dead' if value.active == 'inactive' else 'failed') and value.pid == 0
                and not value.processes and value.invocation in ('', previous.invocation)
                and value.group in ('', previous.group) and value.part_of == previous.part_of)

    def active_service(value, role, previous):
        return (value.active == 'active' and value.sub == 'running' and value.pid > 0
                and value.pid in value.processes and value.group == profile['roles'][role]['control_group']
                and value.invocation and value.invocation != previous.invocation
                and value.part_of == previous.part_of)

    def active_socket(value, previous):
        return (value.active == 'active' and value.sub in ('listening','running') and value.pid == 0
                and not value.processes and value.invocation and value.invocation != previous.invocation
                and (value.group in ('', previous.group)
                     or not previous.group and value.group.startswith('/'))
                and value.part_of == previous.part_of)

    def validated_started(raw, previous):
        current = parsed(raw)
        invocations, pids = [], []
        for role in _ROLES:
            require(active_service(current[role][0], role, previous[role][0]),
                    'foo_isolation_service_not_started')
            invocations.append(current[role][0].invocation)
            pids.append(current[role][0].pid)
            for value, old in zip(current[role][1:], previous[role][1:], strict=True):
                require(active_socket(value, old), 'foo_isolation_service_not_started')
                invocations.append(value.invocation)
        require(len(invocations) == len(set(invocations)) and len(pids) == len(set(pids)),
                'foo_isolation_service_identity')
        return current

    def action(fd, name):
        raw = _retained_handoff_bytes(fd, name, 65536)
        value = decode(raw, limit=65536)
        require(raw == wire(value), 'foo_isolation_service_original')
        return value

    def stop_marker(before, switch_pin, prior_pin):
        return dict(schema='uif.foo-isolation-service-stop/1', operation_sha256=intent.operation_sha256,
            enrollment_sha256=enrollment_sha256, manifest_sha256=manifest_sha256,
            direction=direction, switch_intent_sha256=switch_pin, prior_stop_sha256=prior_pin,
            states=before)

    def historical_stop(record, expected_direction):
        require(type(record) is dict and set(record) == {'schema','operation_sha256','enrollment_sha256',
                'manifest_sha256','direction','switch_intent_sha256','prior_stop_sha256','states'}
                and record['schema'] == 'uif.foo-isolation-service-stop/1'
                and record['operation_sha256'] == intent.operation_sha256
                and record['enrollment_sha256'] == enrollment_sha256
                and record['manifest_sha256'] == manifest_sha256
                and record['direction'] == expected_direction
                and all(re.fullmatch('[0-9a-f]{64}', record[key]) for key in (
                    'switch_intent_sha256','prior_stop_sha256')),
                'foo_isolation_service_original')
        return parsed(record['states'])

    def validate_stop(record):
        before = historical_stop(record, direction)
        switch_pin, prior_pin = fenced()
        require(record == stop_marker(record['states'], switch_pin, prior_pin),
                'foo_isolation_service_original')
        return before

    def validate_forward_terminal(fd):
        stop_record = action(fd, 'service-group-stop-forward.json')
        before = historical_stop(stop_record, 'forward')
        action_record = action(fd, 'service-group-start-forward.json')
        terminal = action(fd, 'service-group-started-forward.json')
        require(type(action_record) is dict and set(action_record) == {
                    'schema','operation_sha256','direction','stop_sha256','enrollment_sha256'}
                and action_record == dict(schema='uif.foo-isolation-service-start/1',
                    operation_sha256=intent.operation_sha256, direction='forward',
                    stop_sha256=digest(stop_record), enrollment_sha256=enrollment_sha256)
                and type(terminal) is dict and set(terminal) == {
                    'schema','action_sha256','states','receipt'}
                and terminal['schema'] == 'uif.foo-isolation-service-started/1'
                and terminal['action_sha256'] == digest(action_record)
                and terminal['receipt'] == dict(operation_sha256=intent.operation_sha256,
                    started=True, action_sha256=digest(action_record)),
                'foo_isolation_service_forward_original')
        return validated_started(terminal['states'], before)

    def validate_before(before, forward=None):
        for role in _ROLES:
            row = profile['roles'][role]
            values = before[role]
            if forward is not None:
                require(all(value == expected or profile['native_unit'] in expected.part_of
                            and parked(value, expected) for value, expected in zip(
                                values, forward[role], strict=True)),
                        'foo_isolation_service_forward_identity')
                continue
            service = values[0]
            enrolled = ServiceState(row['unit'], row['invocation'], 'active', 'running',
                                    service.pid, row['control_group'], service.processes,
                                    service.job, service.part_of)
            require((service.invocation == row['invocation'] and service.active == 'active'
                    and service.sub == 'running' and service.pid > 0
                    and service.pid in service.processes and service.group == row['control_group'])
                    or (profile['native_unit'] in service.part_of and parked(service, enrolled)),
                    'foo_isolation_service_invocation')
            for value in values[1:]:
                require((value.active == 'active' and value.sub in ('listening','running') and value.pid == 0
                         and not value.processes and value.invocation)
                        or (profile['native_unit'] in value.part_of and parked(value, value)),
                        'foo_isolation_service_socket')

    def stopped(record):
        before = validate_stop(record)
        for role in _ROLES:
            value = states(role)
            require(all(parked(current, previous) for current, previous in zip(
                        value, before[role], strict=True)), 'foo_isolation_service_not_stopped')
        fenced()
        return dict(operation_sha256=intent.operation_sha256, stopped=True, action_sha256=digest(record))

    def do_stop():
        with _handoff_directory(operation_directory) as fd:
            leaf = 'service-group-stop-'+direction+'.json'
            require(leaf not in os.listdir(fd), 'foo_isolation_service_replay')
            switch_pin, prior_pin = fenced()
            before_raw = snapshot()
            before = parsed(before_raw)
            forward = validate_forward_terminal(fd) if direction == 'rollback' else None
            validate_before(before, forward)
            record = stop_marker(before_raw, switch_pin, prior_pin)
            def ready_to_stop():
                require(fenced() == (switch_pin, prior_pin) and snapshot() == before_raw,
                        'foo_isolation_service_changed')
                validate_before(parsed(before_raw), forward)
            _publish_private_original(fd, leaf, wire(record), prefix='.service-stop-',
                                      before_publish=ready_to_stop)
            ready_to_stop()
            require(action(fd, leaf) == record, 'foo_isolation_service_original')
            validate_stop(record)
            for role in reversed(profile['start_order']):
                for unit in profile['roles'][role]['socket_units']:
                    manager.stop(unit)
                manager.stop(profile['roles'][role]['unit'])
            return stopped(record)

    def reconcile_stop():
        with _handoff_directory(operation_directory) as fd:
            record = action(fd, 'service-group-stop-'+direction+'.json')
            return stopped(record)

    def start_marker(stopped_record):
        return dict(schema='uif.foo-isolation-service-start/1', operation_sha256=intent.operation_sha256,
            direction=direction, stop_sha256=digest(stopped_record), enrollment_sha256=enrollment_sha256)

    def validate_start(fd, record):
        stopped_record = action(fd, 'service-group-stop-'+direction+'.json')
        validate_stop(stopped_record)
        require(type(record) is dict and set(record) == {
                    'schema','operation_sha256','direction','stop_sha256','enrollment_sha256'}
                and record == start_marker(stopped_record), 'foo_isolation_service_original')
        return stopped_record

    def started_state(fd, record):
        stopped_record = validate_start(fd, record)
        previous = parsed(stopped_record['states'])
        current_raw = snapshot()
        validated_started(current_raw, previous)
        require(verify_reloaded() is True and fenced(files=True), 'foo_isolation_service_reload')
        return current_raw

    def receipt(record):
        return dict(operation_sha256=intent.operation_sha256, started=True,
                    action_sha256=digest(record))

    def terminal(record, current):
        return dict(schema='uif.foo-isolation-service-started/1', action_sha256=digest(record),
                    states=current, receipt=receipt(record))

    def validate_terminal(fd, record, saved):
        current = started_state(fd, record)
        if type(saved) is dict and 'states' in saved:
            expected = parsed(saved['states'])
            while current != saved['states']:
                live = parsed(current)
                helpers = []
                for key, values in live.items():
                    old = expected[key]
                    if values == old:
                        continue
                    current_service, expected_service = values[0], old[0]
                    extra = set(current_service.processes) - set(expected_service.processes)
                    require(values[1:] == old[1:]
                        and dict(asdict(current_service), processes=expected_service.processes)
                            == asdict(expected_service)
                        and extra and current_service.processes
                            == tuple(sorted((*expected_service.processes, *extra))),
                        'foo_isolation_service_original')
                    for pid in sorted(extra):
                        helper = manager.verify_transient_helper(current_service, expected_service, pid)
                        if type(helper) is TransientHelperGone and helper.pid == pid:
                            # The manager's authenticated cgroup snapshot saw
                            # this candidate, but it exited before proc/pidfd
                            # capture.  Do not treat that as permission to
                            # wait or retry: one fresh full read must already
                            # equal the saved terminal receipt.
                            require(not helpers and fenced(files=True),
                                    'foo_isolation_service_exclusion')
                            fresh = started_state(fd, record)
                            require(fresh == saved['states']
                                    and saved == terminal(record, fresh),
                                    'foo_isolation_service_unknown_process')
                            return saved['receipt']
                        require(type(helper) is TransientHelper and helper.pid == pid,
                                'foo_isolation_service_unknown_process')
                        helpers.append(helper)
                # Wait only on authenticated, identity-bound pidfds. A fresh
                # manager/exclusion read is required after every observed exit.
                require(len(helpers) == 1 and manager.wait_for_exit(helpers[0]) is True,
                        'foo_isolation_service_helper_event')
                require(fenced(files=True), 'foo_isolation_service_exclusion')
                current = started_state(fd, record)
        require(type(saved) is dict and saved == terminal(record, current),
                'foo_isolation_service_original')
        return saved['receipt']

    def publish_terminal(fd, record):
        leaf = 'service-group-started-'+direction+'.json'
        current = started_state(fd, record)
        expected = terminal(record, current)
        def unchanged():
            require(started_state(fd, record) == current,
                    'foo_isolation_service_changed')
        _publish_private_original(fd, leaf, wire(expected), prefix='.service-started-',
                                  before_publish=unchanged)
        return validate_terminal(fd, record, action(fd, leaf))

    def do_start():
        with _handoff_directory(operation_directory) as fd:
            leaf = 'service-group-start-'+direction+'.json'
            require(leaf not in os.listdir(fd), 'foo_isolation_service_replay')
            stopped_record = action(fd, 'service-group-stop-'+direction+'.json')
            stopped(stopped_record)
            record = start_marker(stopped_record)
            def ready_to_start():
                require(stopped(action(fd, 'service-group-stop-'+direction+'.json'))
                        == dict(operation_sha256=intent.operation_sha256, stopped=True,
                                action_sha256=digest(stopped_record))
                        and fenced(files=True), 'foo_isolation_service_changed')
            _publish_private_original(fd, leaf, wire(record), prefix='.service-start-',
                                      before_publish=ready_to_start)
            validate_start(fd, action(fd, leaf))
            manager.daemon_reload()
            require(verify_reloaded() is True and fenced(files=True), 'foo_isolation_service_reload')
            for role in profile['start_order']:
                for unit in profile['roles'][role]['socket_units']:
                    manager.start(unit)
                manager.start(profile['roles'][role]['unit'])
            return publish_terminal(fd, record)

    def reconcile_start():
        with _handoff_directory(operation_directory) as fd:
            record = action(fd, 'service-group-start-'+direction+'.json')
            validate_start(fd, record)
            leaf = 'service-group-started-'+direction+'.json'
            if leaf not in os.listdir(fd):
                return publish_terminal(fd, record)
            return validate_terminal(fd, record, action(fd, leaf))

    return IsolationServiceOwner(do_stop, reconcile_stop, do_start, reconcile_start)
