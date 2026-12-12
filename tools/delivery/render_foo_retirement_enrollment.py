"""Render an independently pinned retirement enrollment, or check its placement."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require, wire
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
from uif.stokowski_foo_retirement_closure import (
    MAX_CLOSURE_MEMBERS, _AUTHORITIES, _FENCE_MODULE, _MAX_CLOSURE, _ROLE_MODULES,
    _native_launch, _read_member,
)
from uif.stokowski_foo_retirement_fence import FILE_ENV, PIN_ENV, SCHEMA, retirement_lock
from uif.stokowski_foo_retirement_owner import (
    CONTROL_CONFIG, ENROLLMENT_PLAN_SCHEMA as PLAN_SCHEMA, ENROLLMENT_SCHEMA, MAX_ENROLLMENT_BYTES,
    NATIVE_CONFIG, RetirementOwner, _ROLES, _path, _pinned,
)


def _separate(left, right):
    return not left.is_relative_to(right) and not right.is_relative_to(left)


def _reference(row, expected_path):
    require(type(row) is dict and set(row) == {'path', 'sha256'}
            and _path(row['path']) == expected_path, 'foo_retirement_plan_reference')
    pinned_sha(row['sha256'])
    return row


def _role_members(role, row):
    require(type(row) is dict and set(row) == {'unit', 'entry', 'members'}
            and type(row['unit']) is str
            and re.fullmatch(r'[A-Za-z0-9_.@-]+\.service', row['unit'])
            and not row['unit'].startswith('-') and type(row['members']) is dict
            and 0 < len(row['members']) <= MAX_CLOSURE_MEMBERS, 'foo_retirement_plan_role')
    entry = _path(row['entry'])
    members = {_path(name): pinned_sha(pin) for name, pin in row['members'].items()}
    expected = {entry}
    if role in _AUTHORITIES:
        require(entry.name == 'receiver.py', 'foo_retirement_plan_authority_entry')
        expected.update(entry.with_name(name) for name in ('engine-bridge.mjs', 'authority.mjs'))
    else:
        packages = [path.parent for path in members if path.name == _FENCE_MODULE
                    and path.parent.name == 'uif']
        require(len(packages) == 1, 'foo_retirement_plan_role_package')
        expected.update(packages[0] / name for name in (_FENCE_MODULE, *_ROLE_MODULES[role]))
    require(entry.suffix == '.py' and expected <= members.keys(), 'foo_retirement_plan_role_closure')
    return entry, members


def render(*, config, profile, metadata, plan, configuration_sha256, profile_sha256, metadata_sha256):
    """Prepare bytes and arguments for the existing owner without writing them."""
    binding = (config.installation_sha256, config.release_sha256)
    require(type(plan) is dict and set(plan) == {'schema', 'installation_sha256', 'release_sha256',
            'configuration_sha256', 'profile_sha256', 'metadata_sha256', 'fence', 'enrollment_path',
            'clearances', 'native_material', 'control_material', 'roles', 'authorities'}
            and plan['schema'] == PLAN_SCHEMA
            and (plan['installation_sha256'], plan['release_sha256']) == binding
            and plan['configuration_sha256'] == pinned_sha(configuration_sha256)
            and plan['profile_sha256'] == pinned_sha(profile_sha256)
            and plan['metadata_sha256'] == pinned_sha(metadata_sha256), 'foo_retirement_plan_binding')
    require(type(profile) is dict and type(metadata) is dict
            and digest(profile) == profile_sha256 and profile.get('schema') == 'uif.foo-normal-source-owner-profile/1'
            and (profile.get('installation_sha256'), profile.get('release_sha256')) == binding
            and digest(metadata) == metadata_sha256 and metadata.get('schema') == 'uif.foo-source-metadata/1'
            and (metadata.get('owner_sha256'), metadata.get('source_profile_sha256')) ==
            (configuration_sha256, profile_sha256), 'foo_retirement_plan_source_profile')
    require(type(plan['roles']) is dict and set(plan['roles']) == _ROLES
            and type(plan['authorities']) is dict and set(plan['authorities']) == _AUTHORITIES,
            'foo_retirement_plan_roles')
    role_members = {role: _role_members(role, row) for role, row in plan['roles'].items()}
    require(len(wire(plan)) <= MAX_ENROLLMENT_BYTES, 'foo_retirement_enrollment_plan_size')
    units = {role: row['unit'] for role, row in plan['roles'].items()}
    require(len(set(units.values())) == len(units)
            and (units['native'], units['control'], units['source']) ==
            (profile.get('native_unit'), config.control_unit, profile.get('source_unit'))
            and role_members['candidate'][0].parent != role_members['standby'][0].parent,
            'foo_retirement_plan_role_binding')
    require(type(plan['fence']) is dict and set(plan['fence']) == {'path', 'gid'}
            and type(plan['fence']['gid']) is int and 0 < plan['fence']['gid'] < 2**32 - 1,
            'foo_retirement_plan_fence')
    fence_path = _path(plan['fence']['path'])
    enrollment_path = _path(plan['enrollment_path'])
    clearances = _path(plan['clearances'])
    require(all(type(row) is dict and set(row) == {'database', 'sockets', 'material'}
                for row in plan['authorities'].values()), 'foo_retirement_plan_authority_shape')
    databases = {role: _path(row['database']) for role, row in plan['authorities'].items()}
    sockets = {role: _path(row['sockets']) for role, row in plan['authorities'].items()}
    require(all(path.name == 'authority.sqlite' for path in databases.values())
            and _separate(databases['candidate'], databases['standby'])
            and _separate(sockets['candidate'], sockets['standby']), 'foo_retirement_plan_authority_locations')
    for role, row in plan['authorities'].items():
        _reference(row['material'], databases[role].with_name('receiver.json'))
    approved_members = {path for _, members in role_members.values() for path in members}
    receiver_profiles = tuple(path.with_name('receiver.json') for path in databases.values())
    protected = (config.workspace_root, config.plan_heads, config.plan_records, config.stage_policies,
                 config.admission_leaves, config.publisher_journal, *databases.values(), *sockets.values(),
                 CONTROL_CONFIG, NATIVE_CONFIG, *receiver_profiles, *approved_members,
                 *(_path(profile.get(name)) for name in ('source_root', 'approval_root', 'publication_journal', 'refresh_journal')),
                 *(_path(metadata.get(name)) for name in ('approval_root', 'stage_approval_root', 'outbox', 'event_root')))
    require(all(_separate(clearances, path) and _separate(fence_path, path)
                and _separate(enrollment_path, path) for path in protected)
            and _separate(clearances, fence_path) and _separate(clearances, enrollment_path)
            and _separate(fence_path, enrollment_path), 'foo_retirement_plan_overlap')
    fence = dict(schema=SCHEMA, installation_sha256=binding[0], release_sha256=binding[1])
    fence_sha256 = digest(fence)
    enrollment = dict(schema=ENROLLMENT_SCHEMA, installation_sha256=binding[0], release_sha256=binding[1],
                      fence_sha256=fence_sha256, clearances=str(clearances), units=units,
                      native_material=_reference(plan['native_material'], NATIVE_CONFIG),
                      control_material=_reference(plan['control_material'], CONTROL_CONFIG),
                      closures={role: row['members'] for role, row in plan['roles'].items()},
                      databases={role: str(path) for role, path in databases.items()},
                      socket_roots={role: str(path) for role, path in sockets.items()})
    require(len(wire(enrollment)) <= MAX_ENROLLMENT_BYTES, 'foo_retirement_enrollment_size')
    enrollment_sha256 = digest(enrollment)
    return dict(fence=dict(path=str(fence_path), gid=plan['fence']['gid'], uid=0, mode='0440', record=fence),
                enrollment=dict(path=str(enrollment_path), sha256=enrollment_sha256, record=enrollment),
                environment={FILE_ENV: str(fence_path), PIN_ENV: fence_sha256},
                source_argv=['--retirement-enrollment', str(enrollment_path),
                             '--retirement-enrollment-sha256', enrollment_sha256])



def _normal_delivery_release(envelope, authority):
    """Check the pinned engine's literal member contract, without evaluating JS."""
    normal = envelope.get('normal_delivery')
    if normal is None:
        return
    require(type(normal) is dict, 'foo_retirement_plan_normal_delivery')
    entry, members = _role_members('candidate', authority)
    bridge = entry.with_name('engine-bridge.mjs')
    raw = _read_member(bridge, Path('/'), members[bridge], _MAX_CLOSURE)
    # Deliberately accept only the reviewed ASCII literal declaration form.
    # Unknown JS syntax needs review, never evaluation or a repository default.
    declarations = re.findall(rb'^const normalMembers=(\[[^;]{1,8192}\]);$', raw, re.MULTILINE)
    require(len(declarations) == 1 and raw.count(b'const normalMembers=') == 1,
            'foo_retirement_plan_normal_members')
    literal = declarations[0]
    name = rb"'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\.(?:mjs|py)'"
    space = rb'[ \t\r\n]*'
    require(re.fullmatch(rb'\[' + space + name + rb'(?:' + space + rb',' + space + name
                         + rb')*' + space + rb'\]', literal) is not None,
            'foo_retirement_plan_normal_members')
    names = [item.decode('ascii') for item in re.findall(rb"'([^']+)'", literal)]
    require(0 < len(names) <= 64 and len(names) == len(set(names))
            and all('..' not in name for name in names) and bridge.name in names,
            'foo_retirement_plan_normal_members')
    paths = {name: entry.with_name(name) for name in names}
    require(set(paths.values()) <= members.keys(), 'foo_retirement_plan_normal_member_pin')
    hashes, remaining = {}, _MAX_CLOSURE
    for name, path in paths.items():
        content = raw if path == bridge else _read_member(path, Path('/'), members[path], remaining)
        require(0 < len(content) <= remaining, 'foo_retirement_plan_normal_member_size')
        remaining -= len(content)
        hashes[name] = sha256(content).hexdigest()
    require(normal.get('release_sha256') == digest(hashes),
            'foo_retirement_plan_normal_release')


def check(*, config, profile, plan, rendered):
    """Read actual staged inputs using the consumer's checks without starting roles."""
    require(all(os.environ.get(key) == value for key, value in rendered['environment'].items()),
            'foo_retirement_plan_check_environment')
    enrollment = rendered['enrollment']
    expected = enrollment['record']
    with retirement_lock(exclusive=False) as current:
        fence = rendered['fence']
        require(current() == fence['record'] and _path(fence['path']).lstat().st_gid == fence['gid'],
                'foo_retirement_plan_check_fence')
        owner = RetirementOwner(config, profile, enrollment['path'], enrollment['sha256'])
        require(owner.enrollment == expected, 'foo_retirement_plan_check_enrollment')
        for role, row in plan['authorities'].items():
            envelope = _pinned(row['material'])
            _normal_delivery_release(envelope, plan['roles'][role])
            configuration = envelope.get('configuration')
            require(type(configuration) is dict and digest({'configuration': configuration, 'trust': envelope.get('trust')})
                    == config.installation_sha256, 'foo_retirement_plan_authority_installation')
            roles = envelope.get('socket_roles')
            require(type(roles) is dict and set(roles) == {'native', 'control'}
                    and all(type(row) is dict and type(row.get('uid')) is int for row in roles.values())
                    and (roles['native']['uid'], roles['control']['uid']) ==
                    (config.native_workspace_endpoint.uid, config.control_endpoint.uid),
                    'foo_retirement_plan_authority_peers')
        for role, row in plan['roles'].items():
            entry, members = _role_members(role, row)
            remaining = _MAX_CLOSURE
            for path, pin in members.items():
                raw = _read_member(path, Path('/'), pin, remaining)
                remaining -= len(raw)
                if role == 'native' and path == entry:
                    native_socket = _path(expected['socket_roots']['candidate']) / 'native.sock'
                    _native_launch(raw, expected['native_material']['sha256'], native_socket)
    return dict(status='retirement-enrollment-inputs-verified', effects=False,
                enrollment_sha256=enrollment['sha256'], fence_sha256=expected['fence_sha256'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('configuration', 'profile', 'metadata', 'plan'):
        parser.add_argument('--' + name, type=Path, required=True)
        parser.add_argument('--' + name + '-sha256', required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    config = read_foo_normal_owner_configuration(args.configuration, args.configuration_sha256)
    profile, metadata = (_pinned({'path': str(getattr(args, name)),
                                  'sha256': getattr(args, name + '_sha256')}) for name in ('profile', 'metadata'))
    plan = _pinned({'path': str(args.plan), 'sha256': args.plan_sha256}, schema=PLAN_SCHEMA)
    rendered = render(config=config, profile=profile, metadata=metadata, plan=plan,
                      configuration_sha256=args.configuration_sha256,
                      profile_sha256=args.profile_sha256, metadata_sha256=args.metadata_sha256)
    result = check(config=config, profile=profile, plan=plan, rendered=rendered) if args.check else rendered
    print(wire(result).decode())


if __name__ == '__main__':
    main()
