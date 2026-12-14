"""Load a protected, locked observation for the offline coupled image assembler.

Check the live target even when a private backup exists. Authority receiver
records remain in their original custody. This reader has no output, service
control, or command-line entry point.
"""
from hashlib import sha256

from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require
from uif.stokowski_foo_isolation_artifacts import LIMIT, ROLES, _path, _read
from uif.stokowski_foo_isolation_effective import (
    _default_read_unit, _exact_token, _triggered_by, _unit_digest, _verified_absence,
)
from tools.delivery.assemble_foo_coupled_images import inventory_sha256


def read_predecessor(*, path, pin, installation_sha256, operation_sha256, predecessor_release_sha256,
                     verify_installer_exclusion, additions, read_unit=_default_read_unit):
    """Return measured inventory with bytes, its pin, predecessor bindings and unit pins.

    additions maps new absolute targets to role and kind. Require actual absence
    under protected parents, never infer it from a missing observation entry.
    """
    def check():
        require(verify_installer_exclusion() is True, 'foo_predecessor_exclusion')
        return decode(_read(path, pin), limit=LIMIT)
    doc = check()
    require(set(doc) == {'schema', 'measurement_sha256', 'installation_sha256', 'operation_sha256',
                         'archives', 'effective', 'in_place'}
            and doc['schema'] == 'uif.foo-effective-predecessor/1'
            and doc['installation_sha256'] == pinned_sha(installation_sha256)
            and doc['operation_sha256'] == pinned_sha(operation_sha256)
            and type(doc['archives']) is list and len(doc['archives']) == 2,
            'foo_predecessor_scope')
    row = doc['effective']
    require(type(row) is dict and set(row) == {'configuration', 'selector', 'roles',
                'units', 'members', 'release_sha256'} and digest(row) == doc['measurement_sha256']
            and row['release_sha256'] == pinned_sha(predecessor_release_sha256)
            and set(row['units']) == set(row['roles']) == set(ROLES)
            and type(row['members']) is dict and 0 < len(row['members']) <= 4096
            and type(additions) is dict and not set(additions).intersection(row['members']),
            'foo_predecessor_measurement')
    archives = []
    for item in doc['archives']:
        base = _path(item['path'])
        index = decode(_read(base / 'index.json', item['index_sha256']), limit=LIMIT)
        archives.append((base, index))
    (code, first), (config, second) = archives
    require(first['schema'] == 'uif.operator-preimage-bytes/1'
            and second['schema'] == 'uif.operator-preimage-config/1'
            and second['code_index_sha256'] == doc['archives'][0]['index_sha256']
            and code != config, 'foo_predecessor_chain')
    protected = sorted(row['roles'][role]['configuration'] for role in ('authority', 'standby'))
    require(doc['in_place'] == protected and len(set(protected)) == 2
            and set(first['payloads']) | set(second['files']) | set(protected) == set(row['members'])
            and len(first['payloads']) + len(second['files']) + 2 == len(row['members']),
            'foo_predecessor_coverage')

    def manager():
        require(len({u['unit'] for u in row['units'].values()}) == len(ROLES),
                'foo_predecessor_roles')
        for role, unit in row['units'].items():
            role_paths = row['roles'][role]
            state = read_unit(unit['unit'])
            require(_unit_digest(state) == unit['execstart_sha256']
                    and state['FragmentPath'] == role_paths['service']
                    and _exact_token(state['ExecStart'], role_paths['launcher'])
                    and set(state['DropInPaths'].split()) <= row['members'].keys()
                    and set(_triggered_by(state)) == {socket['unit'] for socket in unit['socket_units']}
                    and sorted(role_paths['sockets']) == sorted(
                        s['fragment'] for s in unit['socket_units']), 'foo_predecessor_unit')
            for socket in unit['socket_units']:
                state = read_unit(socket['unit'])
                require('Listen' in state and state['FragmentPath'] == socket['fragment']
                        and _unit_digest(state) == socket['state_sha256']
                        and set(state['DropInPaths'].split()) <= row['members'].keys(),
                        'foo_predecessor_socket')

    manager()
    members = {}
    for target, desc in row['members'].items():
        image = desc['image']
        raw = _read(_path(target), image['sha256'], image['custody'])
        if target not in protected:
            leaf = sha256(target.encode()).hexdigest()
            if target in first['payloads']:
                require(first['payloads'][target] == leaf, 'foo_predecessor_archive_key')
                base = code
            else:
                stored = second['files'][target]
                require(stored['sha256'] == image['sha256'] and stored['custody'] == image['custody'],
                        'foo_predecessor_config')
                base = config
            require(_read(base / leaf, image['sha256']) == raw, 'foo_predecessor_archive')
        members[target] = dict(desc, image=dict(image, raw=raw))
    for target, descriptor in additions.items():
        require(set(descriptor) == {'role', 'kind'}, 'foo_predecessor_addition')
        _verified_absence(_path(target))
        members[target] = dict(descriptor, image=None)
    inventory = dict(schema='uif.foo-measured-predecessor/1', complete=True,
        installation_sha256=installation_sha256, release_sha256=predecessor_release_sha256,
        operation_sha256=operation_sha256, measurement_sha256=doc['measurement_sha256'], members=members)
    measured_pin = inventory_sha256(inventory)
    manager()
    require(check() == doc, 'foo_predecessor_changed')
    return inventory, measured_pin, {k: row[k] for k in ('release_sha256', 'configuration',
                                                      'selector', 'roles')}, row['units']
