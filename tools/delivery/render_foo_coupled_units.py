"""Render one exact systemd override for a reviewed Foo coupled release.

This is a pure renderer.  The caller supplies a pinned ``systemctl show``
readback from the predecessor.  It accepts one plain ExecStart command and
changes only the enrolled launcher and explicitly paired approved path pins.  Service control,
filesystem writes, shell execution, and systemd escaping are intentionally out
of scope.
"""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
import re

from uif.handoff_store import Hold, decode, digest, require, wire
from uif.stokowski_foo_isolation_effective import _unit_digest


_SAFE_TOKEN = re.compile(r'^[A-Za-z0-9_./:=+@,-]+$')
_PROFILE = re.compile(r'^[A-Za-z0-9_.-]{1,128}$')
_UNIT = re.compile(r'^[A-Za-z0-9_.@-]+\.service$')
_DIRECTIONS = {'forward', 'inverse'}
_FLAGS = {'--configuration', '--profile', '--custody-profile', '--manifest', '--site',
          '--publisher-profile', '--stream', '--enrollment', '--feed'}
_MANAGER = {'LoadState', 'NeedDaemonReload', 'FragmentPath', 'DropInPaths', 'ExecStart'}
_VOLATILE = {'start_time', 'stop_time', 'pid', 'code', 'status'}


def _pin(value):
    require(type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) is not None,
            'foo_coupled_unit_pin')
    return value


def _token(value, reason):
    require(type(value) is str and _SAFE_TOKEN.fullmatch(value) is not None,
            reason)
    return value


def _show(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 65536, 'foo_coupled_unit_show')
    try:
        text = raw.decode('utf-8', 'strict')
    except UnicodeError:
        raise Hold('foo_coupled_unit_show') from None
    rows = {}
    for line in text.splitlines():
        key, separator, value = line.partition('=')
        require(separator == '=' and key in _MANAGER and key not in rows,
                'foo_coupled_unit_show')
        rows[key] = value
    require(set(rows) in ({'ExecStart', 'DropInPaths'}, _MANAGER), 'foo_coupled_unit_show')
    return rows


def parse_effective_command(exec_start):
    """Decode a single systemd show command and discard only volatile fields."""
    require(type(exec_start) is str and len(exec_start) <= 32768, 'foo_coupled_unit_execstart')
    match = re.fullmatch(r'\{\s*path=([^;{}\s]+)\s*;\s*argv\[\]=([^;{}]+)\s*;\s*'
                         r'ignore_errors=(yes|no)(?:\s*;\s*(.*?))?\s*\}', exec_start)
    require(match is not None, 'foo_coupled_unit_execstart')
    path, argv_text, ignore_errors, suffix = match.groups()
    argv = tuple(argv_text.split())
    require(argv and argv[0] == path and all(_SAFE_TOKEN.fullmatch(arg) for arg in argv),
            'foo_coupled_unit_execstart')
    if suffix:
        for field in suffix.split(';'):
            key, separator, value = field.strip().partition('=')
            require(separator == '=' and key in _VOLATILE and value, 'foo_coupled_unit_execstart')
    return dict(path=path, argv=argv, ignore_errors=(ignore_errors == 'yes'))


def effective_command_sha256(exec_start):
    """Stable pin for systemd's exact path, argv and error policy."""
    return sha256(wire(parse_effective_command(exec_start))).hexdigest()


def _source_maintenance_pair(value, *, unit, argv, path):
    """Check existing Source-bound inputs without creating or reading enrollment."""
    require(type(value) is dict and set(value) == {'enrollment_path', 'enrollment_sha256',
                'enrollment_raw', 'profile_raw', 'configuration_raw'},
            'foo_coupled_unit_source_maintenance')
    require('--' not in argv and not any(token == '--maintenance-enrollment'
                or token.startswith('--maintenance-enrollment=')
                or token == '--maintenance-enrollment-sha256'
                or token.startswith('--maintenance-enrollment-sha256=') for token in argv),
            'foo_coupled_unit_source_maintenance_predecessor')

    def record(raw):
        require(type(raw) is bytes and 0 < len(raw) <= 128000,
                'foo_coupled_unit_source_maintenance_bytes')
        row = decode(raw, limit=128000)
        require(wire(row) == raw, 'foo_coupled_unit_source_maintenance_bytes')
        return row

    def selected(flag):
        positions = [index for index,token in enumerate(argv[:-1]) if token == flag]
        require(len(positions) == 1 and argv.count(flag) == 1,
                'foo_coupled_unit_source_maintenance_binding')
        return argv[positions[0]+1]

    enrollment = record(value['enrollment_raw'])
    profile = record(value['profile_raw'])
    configuration = record(value['configuration_raw'])
    pin = _pin(value['enrollment_sha256'])
    enrollment_path = path(value['enrollment_path'])
    require(enrollment_path != '/', 'foo_coupled_unit_source_maintenance_path')
    require(digest(enrollment) == pin
            and digest(profile) == selected('--profile-sha256')
            and digest(configuration) == selected('--configuration-sha256'),
            'foo_coupled_unit_source_maintenance_pin')
    path(selected('--profile'))
    path(selected('--configuration'))
    require(set(profile) == {'schema', 'installation_sha256', 'release_sha256', 'socket',
                'source_unit', 'native_unit', 'native_gid', 'source_root', 'approval_root',
                'publication_journal', 'refresh_journal'}
            and profile['schema'] == 'uif.foo-normal-source-owner-profile/1'
            and profile['source_unit'] == unit and type(profile['native_gid']) is int
            and profile['native_gid'] > 0
            and configuration.get('schema') in ('uif.foo-normal-owner-configuration/1',
                'uif.foo-normal-owner-configuration/2', 'uif.foo-normal-owner-configuration/3'),
            'foo_coupled_unit_source_maintenance_owner')
    require(set(enrollment) == {'schema', 'profile_sha256', 'installation_sha256', 'release_sha256',
                'project', 'repository', 'action', 'approval_path', 'approval_sha256', 'journal_root'}
            and enrollment['schema'] == 'uif.foo-source-maintenance-enrollment/1'
            and enrollment['profile_sha256'] == digest(profile)
            and enrollment['installation_sha256'] == profile['installation_sha256']
                == configuration.get('installation_sha256')
            and enrollment['release_sha256'] == profile['release_sha256']
                == configuration.get('release_sha256')
            and (enrollment['project'],enrollment['repository']) == ('UIF','maldous/uif')
            and enrollment['action'] in ('verify','apply'),
            'foo_coupled_unit_source_maintenance_scope')
    for key in ('installation_sha256','release_sha256','approval_sha256'):
        _pin(enrollment[key])
    roots = [PurePosixPath(path(profile[key])) for key in
             ('source_root','approval_root','publication_journal','refresh_journal')]
    journal = PurePosixPath(path(enrollment['journal_root']))
    approval = PurePosixPath(path(enrollment['approval_path']))
    envelope = PurePosixPath(enrollment_path)
    require(all(root != PurePosixPath('/') for root in [*roots,journal,approval])
            and all(not left.is_relative_to(right) and not right.is_relative_to(left)
                    for index,left in enumerate(roots) for right in roots[index+1:])
            and all(not envelope.is_relative_to(root) for root in [*roots,journal])
            and all(not journal.is_relative_to(root) and not root.is_relative_to(journal) for root in roots)
            and not approval.is_relative_to(journal), 'foo_coupled_unit_source_maintenance_path')
    return ('--maintenance-enrollment',enrollment_path,'--maintenance-enrollment-sha256',pin)


@dataclass(frozen=True)
class CoupledUnitOverride:
    unit: str
    direction: str
    predecessor_show_sha256: str
    predecessor_dropins: tuple[str, ...]
    effective_command_sha256: str
    content: bytes
    sha256: str
    effective_unit_sha256: str | None
    effective_manager_fields: dict | None
    effective_dropins: tuple[str, ...]


def render_coupled_unit_override(*, unit, direction, predecessor_show, predecessor_show_sha256,
                                 predecessor_dropins, measured_launcher, replacement_launcher,
                                 measured_profile=None, approved_profile=None,
                                 argument_replacements=None, replacement_dropin=None, source_maintenance=None,
                                 source_metadata=None, probe_resume_socket=None):
    """Render exact approved token changes; never accept replacement argv.

    argument_replacements maps only known path flags to {measured_path,
    replacement_path, measured_sha256, replacement_sha256}. The two digests are
    required when FLAG-sha256 exists in the measured command, otherwise both
    must be None. Paired path/digest options are replaced together, each exactly
    once. Legacy measured_profile/approved_profile supports only unpaired
    profile labels. Omitted profile arguments leave measured profile unchanged,
    including a Native launcher-only command with no profile.

    source_maintenance optionally mounts ONLY the actual Source CLI pair when
    absent from the predecessor. Supply {enrollment_path,enrollment_sha256,
    enrollment_raw,profile_raw,configuration_raw}; all raw JSON must be canonical
    bytes from independently approved inputs. Pins must match the effective
    existing profile/configuration arguments, the Source profile must bind this
    unit, and envelope scope/paths must match the real Source contract. This is
    not enrollment or maintenance execution. Use the verify envelope first;
    apply requires its own independently pinned envelope for the same original.

    Full five-property manager readback plus replacement_dropin yields the
    effective_unit_sha256 expected by the independent observer's _unit_digest.
    The new /etc/systemd/system/UNIT.d/*.conf must sort after existing drop-ins;
    no unobserved later override is assumed away. Legacy two-property input
    retains command-only pinning and reports the manager pin as unavailable.
    """
    require(type(unit) is str and _UNIT.fullmatch(unit) is not None, 'foo_coupled_unit_name')
    require(direction in _DIRECTIONS, 'foo_coupled_unit_direction')
    _pin(predecessor_show_sha256)
    require(sha256(predecessor_show).hexdigest() == predecessor_show_sha256,
            'foo_coupled_unit_show_pin')
    rows = _show(predecessor_show)
    require(type(predecessor_dropins) is tuple
            and all(type(path) is str and path.startswith('/') and '\n' not in path
                    and '\r' not in path for path in predecessor_dropins)
            and tuple(rows['DropInPaths'].split()) == predecessor_dropins,
            'foo_coupled_unit_dropins')
    measured_launcher = _token(measured_launcher, 'foo_coupled_unit_launcher')
    replacement_launcher = _token(replacement_launcher, 'foo_coupled_unit_launcher')
    require(all(value.startswith('/') and str(PurePosixPath(value)) == value
                and '..' not in PurePosixPath(value).parts and '%' not in value
                for value in (measured_launcher, replacement_launcher)), 'foo_coupled_unit_launcher')
    command = parse_effective_command(rows['ExecStart'])
    argv = list(command['argv'])
    require(argv.count(measured_launcher) == 1, 'foo_coupled_unit_launcher')
    launcher_index = argv.index(measured_launcher)
    replacements = {} if argument_replacements is None else argument_replacements
    require(type(replacements) is dict and set(replacements) <= _FLAGS,
            'foo_coupled_unit_options')
    require((measured_profile is None) == (approved_profile is None), 'foo_coupled_unit_profile')
    if measured_profile is not None:
        require('--profile' not in replacements
                and type(measured_profile) is str and _PROFILE.fullmatch(measured_profile) is not None
                and type(approved_profile) is str and _PROFILE.fullmatch(approved_profile) is not None
                and '--profile-sha256' not in argv, 'foo_coupled_unit_profile')
        replacements = dict(replacements, **{'--profile': dict(measured_path=measured_profile,
            replacement_path=approved_profile, measured_sha256=None, replacement_sha256=None)})

    def path(value):
        _token(value, 'foo_coupled_unit_option_path')
        require(value.startswith('/') and str(PurePosixPath(value)) == value
                and '..' not in PurePosixPath(value).parts and '%' not in value,
                'foo_coupled_unit_option_path')
        return value

    metadata_present = any(token in ('--metadata', '--metadata-sha256') or
                           token.startswith(('--metadata=', '--metadata-sha256=')) for token in argv)
    if source_metadata is not None or (metadata_present and '--configuration' in replacements):
        from tools.delivery.render_foo_coupled_profiles import render_source_metadata, validate_source_profile
        reason = 'foo_coupled_unit_source_metadata'
        require(type(source_metadata) is dict and set(source_metadata) == {
            'profile','prior_owner','selected_owner','metadata'} and set(replacements) == {'--configuration'}
            and measured_profile is None, reason)

        def existing(flag):
            require(argv.count(flag) == 1 and argv.index(flag)+1 < len(argv)
                    and not any(token.startswith(flag+'=') for token in argv),reason)
            return argv[argv.index(flag)+1]

        profile = source_metadata['profile']
        prior, owner = source_metadata['prior_owner'], source_metadata['selected_owner']
        config = replacements['--configuration']
        require(type(profile) is dict and profile.get('schema') == 'uif.foo-normal-source-owner-profile/1'
                and profile.get('source_unit') == unit and digest(profile) == existing('--profile-sha256')
                and type(config) is dict and type(prior) is dict and type(owner) is dict
                and all(profile.get(k) == prior.get(k) == owner.get(k)
                        for k in ('installation_sha256','release_sha256'))
                and config.get('measured_sha256') == digest(prior)
                and config.get('replacement_sha256') == digest(owner),reason)
        path(existing('--profile'))
        validate_source_profile(profile=profile,metadata=source_metadata['metadata'],prior_owner=prior)
        updated = render_source_metadata(prior_owner=prior,selected_owner=owner,
            metadata=source_metadata['metadata'],profile_sha256=digest(profile))
        target = PurePosixPath(path(config.get('replacement_path')))
        require(target.name == 'normal-owner.json' and target.parent.name == direction,reason)
        metadata_target = str(target.parent/'source-metadata.json')
        require(existing('--metadata') != metadata_target
                and existing('--metadata-sha256') == digest(source_metadata['metadata']), reason)
        replacements = {**replacements,'--metadata':dict(measured_path=existing('--metadata'),
            measured_sha256=existing('--metadata-sha256'),replacement_path=metadata_target,
            replacement_sha256=sha256(updated).hexdigest())}

    for flag, selected in replacements.items():
        require(type(selected) is dict and set(selected) == {'measured_path', 'replacement_path',
                    'measured_sha256', 'replacement_sha256'}, 'foo_coupled_unit_option_pair')
        legacy = flag == '--profile' and measured_profile is not None
        if not legacy:
            path(selected['measured_path'])
            path(selected['replacement_path'])
        positions = [i for i, token in enumerate(argv[:-1]) if token == flag]
        require(len(positions) == 1 and argv.count(flag) == 1
                and argv[positions[0]+1] == selected['measured_path'],
                'foo_coupled_unit_profile' if legacy else 'foo_coupled_unit_option_predecessor')
        pin_flag = flag + '-sha256'
        if pin_flag in argv:
            pins = [i for i, token in enumerate(argv[:-1]) if token == pin_flag]
            require(len(pins) == 1 and argv.count(pin_flag) == 1,
                    'foo_coupled_unit_option_pair')
            _pin(selected['measured_sha256'])
            _pin(selected['replacement_sha256'])
            require(argv[pins[0]+1] == selected['measured_sha256'],
                    'foo_coupled_unit_option_predecessor')
            argv[pins[0]+1] = selected['replacement_sha256']
        else:
            require(selected['measured_sha256'] is selected['replacement_sha256'] is None,
                    'foo_coupled_unit_option_pair')
        require(positions[0]+1 != launcher_index, 'foo_coupled_unit_launcher')
        argv[positions[0]+1] = selected['replacement_path']
    argv[launcher_index] = replacement_launcher
    if source_maintenance is not None:
        argv.extend(_source_maintenance_pair(source_maintenance,unit=unit,argv=argv,path=path))
    require(all(_SAFE_TOKEN.fullmatch(arg) for arg in argv), 'foo_coupled_unit_command')
    executable = replacement_launcher if launcher_index == 0 else command['path']
    require(argv[0] == executable, 'foo_coupled_unit_command')
    rendered = ('[Service]\nExecStart=\nExecStart=' + ('-' if command['ignore_errors'] else '')
                + ' '.join(argv) + '\n').encode('ascii')
    if probe_resume_socket is not None:
        require(direction == 'forward' and unit == 'uif-normal-probe-owner.service'
                and type(probe_resume_socket) is dict
                and set(probe_resume_socket) == {'operation_sha256','runtime_directory','socket_path',
                                                 'predecessor_runtime_directory','predecessor_mode','predecessor_preserve'}
                and re.fullmatch(r'[0-9a-f]{64}', probe_resume_socket['operation_sha256'])
                and probe_resume_socket['runtime_directory'] == 'uif-resume-'+probe_resume_socket['operation_sha256'][:16]
                and probe_resume_socket['socket_path'] == '/run/'+probe_resume_socket['runtime_directory']+'/observer.sock'
                and probe_resume_socket['predecessor_runtime_directory'] == 'uif-normal-probe-owner'
                and probe_resume_socket['predecessor_mode'] == '0710'
                and probe_resume_socket['predecessor_preserve'] == 'no', 'foo_coupled_unit_probe_resume')
        rendered += ('RuntimeDirectory='+probe_resume_socket['runtime_directory']+'\nRuntimeDirectoryMode=0710\n'
                     + 'RuntimeDirectoryPreserve=no\n').encode('ascii')
    effective = dict(path=executable, argv=tuple(argv), ignore_errors=command['ignore_errors'])
    effective_pin = sha256(wire(effective)).hexdigest()
    effective_dropins = predecessor_dropins
    manager_fields = None
    manager_pin = None
    if replacement_dropin is not None:
        path(replacement_dropin)
        dropin = PurePosixPath(replacement_dropin)
        require(dropin.parent == PurePosixPath('/etc/systemd/system') / (unit + '.d')
                and dropin.suffix == '.conf' and replacement_dropin not in predecessor_dropins
                and all(dropin.name > PurePosixPath(old).name for old in predecessor_dropins),
                'foo_coupled_unit_dropin_order')
        effective_dropins = (*predecessor_dropins, replacement_dropin)
    if set(rows) == _MANAGER:
        require(replacement_dropin is not None and rows['LoadState'] == 'loaded'
                and rows['NeedDaemonReload'] == 'no', 'foo_coupled_unit_manager')
        path(rows['FragmentPath'])
        manager_fields = dict(rows, DropInPaths=' '.join(effective_dropins))
        # Preserve measured manager formatting and its volatile suffix exactly;
        # _unit_digest alone defines the supported instance normalization.
        start = rows['ExecStart'].index('argv[]=') + len('argv[]=')
        end = rows['ExecStart'].index(';', start)
        trailing = rows['ExecStart'][start:end][len(rows['ExecStart'][start:end].rstrip()):]
        selected_exec = rows['ExecStart'][:start] + ' '.join(argv) + trailing + rows['ExecStart'][end:]
        if launcher_index == 0:
            selected_exec = selected_exec.replace('path=' + command['path'], 'path=' + executable, 1)
        manager_fields['ExecStart'] = selected_exec
        manager_pin = _unit_digest(manager_fields)
    elif replacement_dropin is not None:
        require(False, 'foo_coupled_unit_manager')
    return CoupledUnitOverride(unit=unit, direction=direction,
        predecessor_show_sha256=predecessor_show_sha256, predecessor_dropins=predecessor_dropins,
        effective_command_sha256=effective_pin, content=rendered,
        sha256=sha256(rendered).hexdigest(), effective_unit_sha256=manager_pin,
        effective_manager_fields=manager_fields, effective_dropins=effective_dropins)
