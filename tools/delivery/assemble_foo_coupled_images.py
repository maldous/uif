"""Pure offline assembly of measured, complete Foo coupled release images.

Consumes bytes and independently pinned custody observations, never host paths.
No file access, staging, privilege change, owner image generation, or review
approval occurs here. Returned payloads require separate protected staging with
exact custody; the final manifest is not a member of its own payload graph.
"""
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from uif.effect_authority import pinned_sha
from uif.handoff_store import Hold, decode, digest, require
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_artifacts import (
    DIRECTIONS, KINDS, LIMIT, ROLES, _binding, _metadata, _path, validate_unchanged_anchors,
)


class ImageSchemaMismatch(ValueError):
    """Real supplied images cannot satisfy the current coupled verifier schema."""
    def __init__(self, problems):
        self.problems = tuple(problems)
        super().__init__('; '.join(self.problems))


def _image(image):
    if image is None:
        return None
    require(type(image) is dict and set(image) == {'raw', 'sha256', 'custody'}
            and type(image['raw']) is bytes and 0 < len(image['raw']) <= LIMIT,
            'foo_coupled_image')
    pinned_sha(image['sha256'])
    require(sha256(image['raw']).hexdigest() == image['sha256'], 'foo_coupled_image_changed')
    _metadata(image['custody'])
    return dict(sha256=image['sha256'], custody=deepcopy(image['custody']))


def _inventory(inventory):
    require(type(inventory) is dict and set(inventory) == {'schema', 'complete',
        'installation_sha256', 'release_sha256', 'operation_sha256', 'measurement_sha256', 'members'}
        and inventory['schema'] == 'uif.foo-measured-predecessor/1'
        and inventory['complete'] is True, 'foo_coupled_full_inventory')
    for key in ('installation_sha256', 'release_sha256', 'operation_sha256', 'measurement_sha256'):
        pinned_sha(inventory[key])
    members = inventory['members']
    require(type(members) is dict and 0 < len(members) <= 4096, 'foo_coupled_inventory_members')
    projected = {}
    for target, row in members.items():
        _path(target)
        require(type(row) is dict and set(row) == {'role', 'kind', 'image'}
                and type(row['role']) is str and row['role'] in (*ROLES, 'shared')
                and type(row['kind']) is str and row['kind'] in KINDS,
                'foo_coupled_inventory_member')
        projected[target] = dict(role=row['role'], kind=row['kind'], image=_image(row['image']))
    require({row['role'] for row in members.values()} == {*ROLES, 'shared'},
            'foo_coupled_inventory_roles')
    return {**{key: value for key, value in inventory.items() if key != 'members'},
            'members': projected}


def inventory_sha256(predecessor_inventory):
    """Digest the complete measured inventory, binding bytes by verified SHA-256."""
    return digest(_inventory(predecessor_inventory))


def _check_bindings(*, directions, members, images, intent, anchors):
    """Report existing schema restrictions without rewriting real supplied bytes."""
    problems = []
    releases = dict(predecessor=intent.predecessor_release_sha256,
                    forward=intent.successor_release_sha256, inverse=intent.inverse_release)
    if type(directions) is not dict or set(directions) != set(DIRECTIONS):
        raise ImageSchemaMismatch(['directions must explicitly bind predecessor, forward and inverse'])

    def problem(direction, label, detail):
        problems.append(f'{direction}/{label}: {detail}')

    prior_shared = None
    for direction in DIRECTIONS:
        selected = directions[direction]
        if (type(selected) is not dict or set(selected) != {'release_sha256', 'selector', 'configuration', 'roles'}
                or selected['release_sha256'] != releases[direction]
                or type(selected['roles']) is not dict or set(selected['roles']) != set(ROLES)):
            problem(direction, 'roles', 'requires exact release and all eleven explicit role bindings')
            continue

        def content(target, role, kinds, label):
            shared = False
            if type(target) is str and target in members and members[target]['role'] == 'shared':
                if label == role + '-configuration' and target == selected['configuration']:
                    shared = True
                elif role in ('feed', 'accounting') and label == role + '-launcher':
                    peer = 'accounting' if role == 'feed' else 'feed'
                    peer_binding = selected['roles'].get(peer)
                    shared = (type(peer_binding) is dict and peer_binding.get('launcher') == target)
            if (type(target) is not str or target not in members
                    or (members[target]['role'] != role and not shared) or members[target]['kind'] not in kinds
                    or images[direction][target] is None):
                problem(direction, label, 'missing measured member or wrong role/kind binding')
                return None
            return images[direction][target]['raw']

        def record(raw, label):
            if raw is None:
                return None
            try:
                return decode(raw, limit=LIMIT)
            except ValueError:
                problem(direction, label, 'verifier requires a JSON object; actual bytes preserved')
                return None

        def configuration(raw, label):
            row = record(raw, label)
            if row is not None and direction != 'predecessor':
                try:
                    _binding(raw, intent, releases[direction], prior_shared)
                except (Hold, ValueError, TypeError):
                    problem(direction, label, 'verifier requires selected installation/release in configuration')
            return row

        selector = record(content(selected['selector'], 'shared', {'selector'}, 'selector'), 'selector')
        if selector is not None and selector.get('release_sha256') != releases[direction]:
            problem(direction, 'selector', 'release_sha256 differs from selected release')
        shared = content(selected['configuration'], 'shared', {'configuration'}, 'shared-configuration')
        if direction == 'predecessor':
            prior_shared = shared
        configuration(shared, 'shared-configuration')
        for role, binding in selected['roles'].items():
            anchored = role in anchors
            if (type(binding) is not dict or set(binding) != {
                    'launcher', 'configuration', 'service', 'startup', 'readers', 'sockets'}
                    or type(binding['readers']) is not list or type(binding['sockets']) is not list
                    or not all(type(target) is str for target in binding['readers'] + binding['sockets'])
                    or len(binding['readers']) != len(set(binding['readers']))
                    or len(binding['sockets']) != len(set(binding['sockets']))):
                problem(direction, role, 'requires explicit launcher/configuration/service/startup/readers/sockets')
                continue
            launcher = content(binding['launcher'], role, {'code'}, role + '-launcher')
            content(binding['service'], role, {'service'}, role + '-service')
            if (direction != 'predecessor' or binding['startup'] is not None) and not anchored:
                content(binding['startup'], role, {'startup', 'configuration', 'code'}, role + '-startup')
            row = configuration(content(binding['configuration'], role, {'configuration'}, role + '-configuration'),
                                role + '-configuration') if not anchored else record(
                                    content(binding['configuration'], role, {'configuration'},
                                            role + '-configuration'), role + '-configuration')
            if row is not None and 'role' in row and row['role'] != role:
                problem(direction, role, 'configuration role identity differs')
            if direction != 'predecessor' and not binding['readers'] and not anchored:
                problem(direction, role, 'verifier requires a startup reader even for unchanged owner image')
            if direction != 'predecessor' and role == 'publisher' and not binding['sockets']:
                problem(direction, role, 'verifier requires publisher socket artifact')
            for target in binding['readers']:
                content(target, role, {'reader'}, role + '-reader')
            for target in binding['sockets']:
                content(target, role, {'socket'}, role + '-socket')
            if role == 'native' and selector is not None:
                if launcher is not None and selector.get('launcher_sha256') != sha256(launcher).hexdigest():
                    problem(direction, 'selector', 'Native launcher_sha256 differs')
                if 'stage' in selector:
                    try:
                        target = str(_path(selector['stage']) / 'launch.py')
                    except (TypeError, ValueError):
                        target = None
                    if target != binding['launcher']:
                        problem(direction, 'selector', 'Native stage differs from launcher target')
    if problems:
        raise ImageSchemaMismatch(problems)


def assemble(*, intent, predecessor_inventory, predecessor_inventory_sha256,
             replacements, directions, artifact_root, unchanged_anchors=None):
    """Return (payloads, manifest), without reading or writing any filesystem.

    Inventory envelope: schema uif.foo-measured-predecessor/1, complete:true,
    installation_sha256, release_sha256, operation_sha256, measurement_sha256,
    members:{absolute_target:{role,kind,image}}. Measurement pin identifies the
    original existing custody read, not authentication granted by this renderer.
    Image is null only for measured absence, otherwise {raw:bytes,sha256,custody}.
    Custody is exact uid/gid/mode/acl and is never inferred or normalized. Feed
    and Accounting may explicitly share one launcher; role configurations may name
    the exact selected shared configuration. No other shared aliases are made.

    replacements={forward:{target:image},inverse:{target:image}}. Both directions
    inherit separately from predecessor; omissions preserve exact original bytes
    and custody. Any new target must have its measured absence in the inventory.
    directions is the explicit coupled verifier role/selector binding map; this
    renderer does not invent configurations, units, startup profiles or readers.

    artifact_root is the planned absolute protected staging root, never accessed.
    payloads[relative_name]={raw,custody}; stage these exact metadata separately.
    The canonical manifest is returned separately and never placed in payloads.
    Inventory completeness and measurement authenticity require the existing
    independent custodian/reviewer; this pure renderer cannot discover omissions.
    """
    require(type(intent) is HeldOverlayIntent, 'foo_coupled_intent')
    artifact_root = _path(str(artifact_root))
    pinned_sha(predecessor_inventory_sha256)
    measured = _inventory(predecessor_inventory)
    require(digest(measured) == predecessor_inventory_sha256, 'foo_coupled_inventory_changed')
    require(measured['installation_sha256'] == intent.installation_sha256
            and measured['release_sha256'] == intent.predecessor_release_sha256
            and measured['operation_sha256'] == intent.operation_sha256, 'foo_coupled_inventory_scope')
    require(type(replacements) is dict and set(replacements) == {'forward', 'inverse'}
            and all(type(replacements[d]) is dict for d in replacements), 'foo_coupled_replacements')
    targets = predecessor_inventory['members']
    images = {'predecessor': {target: row['image'] for target, row in targets.items()}}
    for direction in ('forward', 'inverse'):
        require(set(replacements[direction]) <= set(targets), 'foo_coupled_unmeasured_target')
        for image in replacements[direction].values():
            _image(image)
        images[direction] = {target: replacements[direction].get(target, row['image'])
                             for target, row in targets.items()}
    anchors = {} if unchanged_anchors is None else unchanged_anchors
    require(type(anchors) is dict, 'foo_coupled_anchors')
    anchor_targets = {target for anchor in anchors.values()
                      for target in anchor.get('members', ())} if anchors else set()
    require(anchor_targets <= set(targets), 'foo_coupled_anchor_targets')
    require(all(target not in replacements[d] for target in anchor_targets for d in replacements),
            'foo_coupled_anchor_replacement')
    in_place = {target for target, row in targets.items()
                if row['role'] in ('authority', 'standby') and row['kind'] == 'configuration'
                and Path(target).name == 'receiver.json' and row['image'] is not None}
    require(all(target not in replacements[d] for target in in_place for d in replacements),
            'foo_coupled_receiver_replacement')
    _check_bindings(directions=directions, members=targets, images=images, intent=intent,
                    anchors=anchors)
    payloads, members = {}, {}
    for target, row in sorted(targets.items()):
        member = dict(role=row['role'], kind=row['kind'])
        for direction in DIRECTIONS:
            image = images[direction][target]
            if image is None:
                member[direction] = None
                continue
            # Existing Authority trust configuration is measured in place,
            # never copied into an installer distribution or replaced.
            if target in in_place:
                member[direction] = dict(artifact=dict(path=target, sha256=image['sha256']),
                                         custody=deepcopy(image['custody']))
                continue
            relative = 'payloads/' + direction + '/' + sha256(target.encode()).hexdigest() + '-' + image['sha256']
            payloads[relative] = dict(raw=image['raw'], custody=deepcopy(image['custody']))
            member[direction] = dict(artifact=dict(path=str(artifact_root / relative), sha256=image['sha256']),
                                     custody=deepcopy(image['custody']))
        # All-absent measured destinations are useful custody evidence but are
        # not file artifacts. The existing verifier correctly rejects such rows.
        if any(member[d] is not None for d in DIRECTIONS):
            members[target] = member
    manifest = dict(schema='uif.foo-isolation-coupled-artifacts/1',
        installation_sha256=intent.installation_sha256, operation_sha256=intent.operation_sha256,
        held_intent_sha256=digest(asdict(intent)), custody_sha256=intent.custody_sha256,
        members=members, directions=deepcopy(directions))
    anchors = validate_unchanged_anchors(members, manifest['directions'], anchors)
    if anchors:
        manifest['unchanged_anchors'] = anchors
    return payloads, manifest
