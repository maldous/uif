"""Pure forward Control reader projection from explicit owner-supplied inputs.

The output is an enrollment proposal, not a Control observation or a user-stop
original. It cannot prove the current Control generation, authorize a stop or
resume, publish a handoff, or enroll a process. The separate existing owner must
authenticate its scoped operator intent and persist the mutable stop original.
"""
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require, wire
from uif.quota_handoff import token
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from uif.stokowski_foo_held_transport import _path
from uif.stokowski_foo_isolation_control import _validate_control
from uif.stokowski_foo_isolation_resume_owner import NativeUserStop
from uif.stokowski_foo_isolation_site import ROLES, role_enrollment
from uif.stokowski_foo_production_readbacks import FooSelectedDestination


@dataclass(frozen=True)
class _DeclaredReader:
    """Inert data for the pure validator; never a runtime HeldReadBinding."""
    row: dict
    pin: str
    endpoints: tuple


def render_successor_control(*, intent, forward_reader, forward_reader_sha256, projects,
                             prospective_control, prospective_control_sha256,
                             role_enrollments, checkpoint):
    """Return canonical uif.foo-isolated-successor-control/1 bytes, forward only.

    prospective_control exact fields: schema uif.foo-successor-control-input/1,
    project UIF, installation_sha256, operation_sha256, generation int>=0,
    user_stop strict False, user_stop_path, journal_directory, socket, peer_gid.
    Its independent SHA-256 is required. Generation/False are explicit proposed
    owner choices, never defaults or assertions inferred from global startup.

    forward_reader is the supplied v3 declared reader plus independent digest.
    role_enrollments contains all six actual forward role declarations and
    checkpoint is the exact real checkpoint pinned by continuation_sha256.
    No files, sockets, identities or mutable current values are read here.
    """
    require(type(intent) is HeldOverlayIntent and type(projects) is tuple
            and len(projects) == 6 and 'UIF' in projects
            and all(token(project) for project in projects)
            and projects == tuple(sorted(set(projects))), 'foo_successor_control_projects')
    require(type(prospective_control) is dict and set(prospective_control) == {
        'schema','project','installation_sha256','operation_sha256','generation','user_stop',
        'user_stop_path','journal_directory','socket','peer_gid'}
        and prospective_control['schema'] == 'uif.foo-successor-control-input/1'
        and prospective_control['project'] == 'UIF'
        and prospective_control['installation_sha256'] == intent.installation_sha256
        and prospective_control['operation_sha256'] == intent.operation_sha256
        and digest(prospective_control) == pinned_sha(prospective_control_sha256),
        'foo_successor_control_input')
    stop = NativeUserStop(prospective_control['generation'], prospective_control['user_stop'])
    require(stop.user_stop is False, 'foo_successor_control_user_stop')
    pins = ('installation_sha256','operation_sha256','release_sha256','selection_sha256',
            'continuation_sha256','deployment_sha256','accounting_sha256','owner_release_binding_sha256')
    require(type(forward_reader) is dict and set(forward_reader) == {
        'schema',*pins,'isolated_direction','native_uid','native_socket','probe_socket','probe_unit',
        'installer_unit','delivery_installer_unit','destination','accounting_path',
        'writer_directory','writer_device','writer_inode'}
        and forward_reader['schema'] == 'uif.foo-isolated-readers/3'
        and forward_reader['isolated_direction'] == 'forward'
        and digest(forward_reader) == pinned_sha(forward_reader_sha256)
        and forward_reader['installation_sha256'] == intent.installation_sha256
        and forward_reader['operation_sha256'] == intent.operation_sha256
        and forward_reader['release_sha256'] == intent.successor_release_sha256
        and forward_reader['owner_release_binding_sha256'] != forward_reader['release_sha256']
        and type(forward_reader['native_uid']) is int and 0 < forward_reader['native_uid'] < 2**32-1
        and type(forward_reader['writer_device']) is type(forward_reader['writer_inode']) is int
        and forward_reader['writer_device'] > 0 and forward_reader['writer_inode'] > 0,
        'foo_successor_control_forward_reader')
    for key in pins:
        pinned_sha(forward_reader[key])
    destination = forward_reader['destination']
    require(type(destination) is dict and set(destination) == {field.name for field in fields(FooSelectedDestination)}
            and destination['repository'] == 'maldous/uif', 'foo_successor_control_destination')
    for key,value in destination.items():
        if key not in ('repository','unit'):
            _path(value)
    endpoints = tuple(_path(forward_reader[key]) for key in ('native_socket','probe_socket'))
    require(len(set(endpoints)) == 2, 'foo_successor_control_reader_endpoints')
    _path(forward_reader['accounting_path'])
    _path(forward_reader['writer_directory'])
    units = (destination['unit'],forward_reader['probe_unit'],forward_reader['installer_unit'],
             forward_reader['delivery_installer_unit'])
    require(len(set(units)) == 4, 'foo_successor_control_units')
    for unit in units:
        bind_control_systemd_identity(unit)  # validates the declaration; never invokes the reader
    require(type(role_enrollments) is dict and set(role_enrollments) == set(ROLES),
            'foo_successor_control_roles')
    sockets,role_units,custody = [],[],set()
    for role,site in role_enrollments.items():
        require(type(site) is dict and site.get('role') == role
                and site.get('schema') == 'uif.foo-isolation-site/1', 'foo_successor_control_role')
        # This constructor validates only data; it never invokes its returned
        # systemd identity reader or accepts a caller-supplied runtime proof.
        declared = role_enrollment(**{key:value for key,value in site.items() if key != 'schema'})
        require(declared == site and site['direction'] == 'forward'
                and site['installation_sha256'] == intent.installation_sha256
                and site['operation_sha256'] == intent.operation_sha256
                and site['installer_unit'] == forward_reader['installer_unit']
                and site['projects'] == list(projects), 'foo_successor_control_role_scope')
        if role == 'native':
            require((site['role_unit'],site['role_uid']) == (units[0],forward_reader['native_uid']),
                    'foo_successor_control_role_identity')
        elif role == 'probe':
            require((site['role_unit'],site['role_uid']) == (units[1],0), 'foo_successor_control_role_identity')
        else:
            require(site['role_unit'] not in units, 'foo_successor_control_role_identity')
        sockets.append(_path(site['observer_socket']))
        role_units.append(site['role_unit'])
        custody.add(site['custody_issue_id'])
    require(len(set(sockets)) == len(ROLES) and len(set(role_units)) == len(ROLES) and len(custody) == 1,
            'foo_successor_control_role_join')
    checkpoint_fields = {'schema','operation_sha256','native_unit','native_uid','installer_unit',
        'socket','project','failed_sha256','retrying_sha256','settlements_sha256','settlements',
        'settlement_originals','predecessor_invocation'}
    require(type(checkpoint) is dict and set(checkpoint) == checkpoint_fields
            and checkpoint['schema'] == 'uif.foo-held-startup-checkpoint/2'
            and digest(checkpoint) == forward_reader['continuation_sha256']
            and checkpoint['project'] == 'UIF' and checkpoint['operation_sha256'] == intent.operation_sha256
            and (checkpoint['native_unit'],checkpoint['native_uid'],checkpoint['installer_unit'])
                == (units[0],forward_reader['native_uid'],units[2])
            and checkpoint['predecessor_invocation'] == intent.predecessor_invocation,
            'foo_successor_control_checkpoint')
    held_socket = _path(checkpoint['socket'])
    row = dict(schema='uif.foo-isolated-successor-control/1',
        installation_sha256=intent.installation_sha256,operation_sha256=intent.operation_sha256,
        binding_sha256=forward_reader_sha256,intent_sha256=digest(asdict(intent)),projects=list(projects),
        user_stop_path=prospective_control['user_stop_path'],user_stop_generation=stop.generation,
        journal_directory=prospective_control['journal_directory'],socket=prospective_control['socket'],
        peer_gid=prospective_control['peer_gid'])
    declared_reader = _DeclaredReader(forward_reader,forward_reader_sha256,endpoints)
    _validate_control(row,digest(row),declared_reader,intent,projects)
    socket = _path(row['socket'])
    journal,stop_path = _path(row['journal_directory']),_path(row['user_stop_path'])
    require(socket.parent not in {endpoint.parent for endpoint in (*endpoints,*sockets,held_socket)}
            and len({socket,stop_path,journal}) == 3
            and not journal.is_relative_to(stop_path)
            and all(not path.is_relative_to(socket.parent) and not socket.parent.is_relative_to(path)
                    for path in (journal,stop_path))
            and all(not stop_path.is_relative_to(path) and not journal.is_relative_to(path)
                    for path in (held_socket,*endpoints,*sockets)),
            'foo_successor_control_disjoint_paths')
    return wire(row)
