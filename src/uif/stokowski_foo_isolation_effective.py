"""Independent, read-only effective-state observer for a Foo isolation release.

The coupled artifact manifest describes what an installer proposes.  This module
reads a separately enrolled and pinned effective plan, then measures the files
and systemd units named by that plan.  It deliberately does not receive the
coupled manifest or an installer callback.
"""
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
from time import time

from .handoff_store import decode, require, wire
from .stokowski_foo_isolation_artifacts import (
    DIRECTIONS, ROLES, _metadata, _path, _read,
)


_PLAN_SCHEMA = 'uif.foo-isolation-effective-plan/1'
_UNIT_PROPERTIES = ('LoadState', 'NeedDaemonReload', 'FragmentPath', 'DropInPaths', 'ExecStart',
                    'TriggeredBy')


def _pin(value):
    require(type(value) is str and len(value) == 64
            and all(character in '0123456789abcdef' for character in value),
            'foo_isolation_effective_pin')
    return value


def _unit(unit):
    require(type(unit) is str and re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.@-]*[.](service|socket)', unit)
            and len(unit) <= 256, 'foo_isolation_effective_unit')
    return unit


def _default_read_unit(unit):
    """Read stable manager properties only.  There is no manager mutation here."""
    _unit(unit)
    properties = (('LoadState', 'NeedDaemonReload', 'FragmentPath', 'DropInPaths', 'Listen')
                  if unit.endswith('.socket') else _UNIT_PROPERTIES)
    raw = subprocess.check_output(
        ('/usr/bin/systemctl', 'show', unit,
         '--property=' + ','.join(properties), '--no-pager', '--all'),
        text=True, stderr=subprocess.DEVNULL, timeout=5)
    require(type(raw) is str and 0 < len(raw) <= 65536, 'foo_isolation_effective_manager')
    rows = {}
    for line in raw.splitlines():
        key, separator, value = line.partition('=')
        require(separator == '=' and key in properties and key not in rows,
                'foo_isolation_effective_manager')
        rows[key] = value
    require(set(rows) == set(properties)
            and (rows['Listen'] if unit.endswith('.socket') else rows['ExecStart'])
            and rows['LoadState'] == 'loaded'
            and rows['NeedDaemonReload'] == 'no' and rows['FragmentPath'].startswith('/')
            and all(path.startswith('/') for path in rows['DropInPaths'].split() if path),
            'foo_isolation_effective_manager')
    return rows


def _unit_digest(rows):
    """Pin manager state after removing its documented execution-instance fields."""
    service = {'LoadState', 'NeedDaemonReload', 'FragmentPath', 'DropInPaths', 'ExecStart'}
    socket = {'LoadState', 'NeedDaemonReload', 'FragmentPath', 'DropInPaths', 'Listen'}
    require(type(rows) is dict and (service <= set(rows) or socket <= set(rows)),
            'foo_isolation_effective_manager')
    normalized = dict(rows)
    # TriggeredBy is separately exact-validated as the socket inventory. It
    # never belonged to the established effective-command pin, preserving the
    # prior archive and renderer manager-shape contract.
    normalized.pop('TriggeredBy', None)
    if 'ExecStart' in rows:
        # Only remove the suffix of a single systemd command. An argument
        # containing "pid=" or "status=" is part of the selected command.
        normalized['ExecStart'] = re.sub(
            r'(ignore_errors=(?:no|yes))\s*; start_time=[^;]*; stop_time=[^;]*; pid=\d+ ; code=[^;]*; status=[^{};]*\}$',
            r'\1 }', rows['ExecStart'])
    return sha256(wire(normalized)).hexdigest()


def _triggered_by(rows):
    """Return the exact socket inventory published by a service manager readback."""
    require(type(rows) is dict and 'TriggeredBy' in rows and type(rows['TriggeredBy']) is str,
            'foo_isolation_effective_triggered_by')
    sockets = tuple(rows['TriggeredBy'].split())
    require(len(sockets) == len(set(sockets))
            and all(_unit(socket).endswith('.socket') for socket in sockets),
            'foo_isolation_effective_triggered_by')
    return sockets


def _exact_token(text, token):
    """Require an exact argument of the single enrolled command."""
    if text.startswith('{'):
        require(text.count('argv[]=') == text.count('ignore_errors=') == 1,
                'foo_isolation_effective_manager')
        text = text.split('argv[]=', 1)[1].split(' ; ignore_errors=', 1)[0]
    return token in text.split()


def _dropins(rows, members):
    return all(members.get(path) is not None for path in rows['DropInPaths'].split())


def _verified_absence(path):
    """Accept an absence only below existing, protected, no-follow directories."""
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        for component in Path(path).parts[1:-1]:
            next_fd = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                              | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = next_fd
            info = os.fstat(fd)
            require(info.st_uid == 0 and not info.st_mode & 0o022,
                    'foo_isolation_effective_absence_parent')
        try:
            os.stat(Path(path).name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        require(False, 'foo_isolation_effective_absence')
    finally:
        os.close(fd)


def _plan(raw):
    plan = decode(raw, limit=16 * 1024 * 1024)
    require(set(plan) in ({'schema', 'installation_sha256', 'manifest_sha256', 'directions'},
                           {'schema', 'installation_sha256', 'manifest_sha256', 'directions',
                            'unchanged_anchors'})
            and plan['schema'] == _PLAN_SCHEMA, 'foo_isolation_effective_plan')
    _pin(plan['installation_sha256'])
    _pin(plan['manifest_sha256'])
    require(type(plan['directions']) is dict and set(plan['directions']) == set(DIRECTIONS),
            'foo_isolation_effective_plan')
    anchors = plan.get('unchanged_anchors', {})
    require(type(anchors) is dict and set(anchors) <= {'authority', 'standby', 'accounting', 'feed'},
            'foo_isolation_effective_anchor')
    for role, pin in anchors.items():
        _pin(pin)
    for direction, row in plan['directions'].items():
        require(type(row) is dict and set(row) == {
            'release_sha256', 'roles', 'selector', 'configuration', 'members', 'units'},
            'foo_isolation_effective_direction')
        _pin(row['release_sha256'])
        require(type(row['roles']) is dict and set(row['roles']) == set(ROLES)
                and type(row['selector']) is str and type(row['configuration']) is str
                and type(row['members']) is dict and 0 < len(row['members']) <= 4096
                and type(row['units']) is dict and set(row['units']) == set(ROLES),
                'foo_isolation_effective_direction')
        _path(row['selector'])
        _path(row['configuration'])
        for target, image in row['members'].items():
            _path(target)
            if image is None:
                continue
            require(type(image) is dict and set(image) == {'sha256', 'custody'},
                    'foo_isolation_effective_member')
            _pin(image['sha256'])
            _metadata(image['custody'])
        for role, binding in row['roles'].items():
            require(type(binding) is dict and set(binding) == {
                'launcher', 'configuration', 'service', 'startup', 'readers', 'sockets'}
                    and type(binding['launcher']) is str
                    and type(binding['configuration']) is str
                    and type(binding['service']) is str
                    and (binding['startup'] is None or type(binding['startup']) is str)
                    and type(binding['readers']) is list and type(binding['sockets']) is list
                    and all(type(value) is str for value in binding['readers'] + binding['sockets']),
                    'foo_isolation_effective_role')
            for target in (binding['launcher'], binding['configuration'], binding['service'],
                           binding['startup'], *binding['readers'], *binding['sockets']):
                if target is not None:
                    require(row['members'].get(target) is not None, 'foo_isolation_effective_role_member')
        all_units = set()
        for role, unit in row['units'].items():
            binding = row['roles'][role]
            require(type(unit) is dict and set(unit) == {
                'unit', 'execstart_sha256', 'socket_units'},
                    'foo_isolation_effective_unit')
            require(_unit(unit['unit']).endswith('.service'), 'foo_isolation_effective_unit')
            _pin(unit['execstart_sha256'])
            require(type(unit['socket_units']) is list, 'foo_isolation_effective_socket')
            all_units.add(unit['unit'])
            socket_fragments = set()
            for socket in unit['socket_units']:
                require(type(socket) is dict and set(socket) == {
                    'unit', 'fragment', 'state_sha256'}, 'foo_isolation_effective_socket')
                _unit(socket['unit'])
                require(socket['unit'].endswith('.socket'), 'foo_isolation_effective_socket')
                _path(socket['fragment'])
                _pin(socket['state_sha256'])
                require(socket['fragment'] in row['members'] and socket['fragment'] not in socket_fragments,
                        'foo_isolation_effective_socket')
                socket_fragments.add(socket['fragment'])
                all_units.add(socket['unit'])
            require(socket_fragments == set(binding['sockets']), 'foo_isolation_effective_socket')
        require(len(all_units) == len(ROLES) + sum(len(unit['socket_units']) for unit in row['units'].values()),
                'foo_isolation_effective_unit')
    for role, pin in anchors.items():
        require(all(plan['directions'][direction]['units'][role]['execstart_sha256'] == pin
                    for direction in DIRECTIONS), 'foo_isolation_effective_anchor')
    return plan


def bind_foo_isolation_effective_observer(*, plan_path, plan_sha256, clock=time,
                                          read_unit=_default_read_unit, repair=None):
    """Bind a separately enrolled role plan to an observer callback.

    The returned callable is suitable for ``bind_foo_isolation_artifacts``.
    It checks its plan and every file twice around manager reads.  An absent
    member is accepted only when its exact pathname is absent, including no
    dangling symlink.
    """
    plan_path = _path(str(plan_path))
    _pin(plan_sha256)
    require(callable(clock) and callable(read_unit), 'foo_isolation_effective_binding')

    def observe(direction):
        require(direction in DIRECTIONS, 'foo_isolation_effective_direction')
        plan = _plan(_read(plan_path, plan_sha256))
        selected = plan['directions'][direction]

        if repair is not None:
            require(direction == 'forward', 'foo_repair_direction')
            selected = dict(selected, members=repair.project(selected['members']))

        def measured():
            result = {}
            for target, image in selected['members'].items():
                path = Path(target)
                if image is None:
                    _verified_absence(path)
                    result[target] = None
                else:
                    _read(path, image['sha256'], image['custody'])
                    result[target] = dict(sha256=image['sha256'], custody=image['custody'])
            return result

        before = measured()
        for role, unit in selected['units'].items():
            first = read_unit(unit['unit'])
            second = read_unit(unit['unit'])
            binding = selected['roles'][role]
            require(first == second and first['FragmentPath'] == binding['service']
                    and _dropins(first, before)
                    and _exact_token(first['ExecStart'], binding['launcher'])
                    and _unit_digest(first) == unit['execstart_sha256']
                    and set(_triggered_by(first)) == {socket['unit'] for socket in unit['socket_units']},
                    'foo_isolation_effective_manager')
            for socket in unit['socket_units']:
                socket_first = read_unit(socket['unit'])
                socket_second = read_unit(socket['unit'])
                require(socket_first == socket_second
                        and _dropins(socket_first, before) and 'Listen' in socket_first
                        and socket_first['FragmentPath'] == socket['fragment']
                        and _unit_digest(socket_first) == socket['state_sha256'],
                        'foo_isolation_effective_socket')
        after = measured()
        require(before == after and _plan(_read(plan_path, plan_sha256)) == plan,
                'foo_isolation_effective_changed')
        # Manager data is intentionally consumed only for verification.  The
        # coupled verifier needs the plan-shaped projection below.
        result = dict(installation_sha256=plan['installation_sha256'],
                    manifest_sha256=plan['manifest_sha256'], direction=direction,
                    release_sha256=selected['release_sha256'], roles=selected['roles'],
                    selector=selected['selector'], configuration=selected['configuration'],
                    members=after, observed_at=int(clock()))
        if repair is not None:
            require(repair.verify() is True, 'foo_repair_drift')
            result['repair_sha256'] = _pin(repair.terminal_sha256)
        if plan.get('unchanged_anchors'):
            result['unchanged_anchor_service_plans'] = plan['unchanged_anchors']
        return result

    return observe
