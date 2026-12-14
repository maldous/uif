"""Prepare one reviewed Foo coupled release from protected inputs.

This is an owner-side composition helper.  It brackets every protected read
with the enrolled installer exclusion, and ``check=True`` is strictly read
only.  It does not issue an operation, approve a package, control services,
or select a release.
"""
from hashlib import sha256
from pathlib import Path

from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_artifacts import LIMIT, _metadata, _path, _read
from uif.stokowski_foo_isolation_effective import _plan
from tools.delivery.assemble_foo_coupled_images import assemble
from tools.delivery.prepare_foo_coupled_stage import prepare
from tools.delivery.read_foo_coupled_predecessor import read_predecessor


_DIRECTIONS = ('predecessor', 'forward', 'inverse')


def _stage_enrollment(path, pin, intent):
    record = decode(_read(_path(str(path)), pin), limit=128_000)
    require(type(record) is dict and set(record) == {'schema', 'stage_parent',
                'installation_sha256', 'operation_sha256', 'held_intent_sha256', 'manifest_sha256'}
            and record['schema'] == 'uif.foo-coupled-stage-enrollment/1'
            and record['installation_sha256'] == intent.installation_sha256
            and record['operation_sha256'] == intent.operation_sha256
            and record['held_intent_sha256'] == digest(intent.__dict__),
            'foo_coupled_prepare_enrollment')
    _path(record['stage_parent'])
    pinned_sha(record['manifest_sha256'])
    return record


def _replacement(value):
    require(type(value) is dict and set(value) == {'path', 'sha256', 'custody'},
            'foo_coupled_prepare_replacement')
    path = _path(value['path'])
    pin = pinned_sha(value['sha256'])
    custody = _metadata(value['custody'])
    raw = _read(path, pin, custody)
    return dict(raw=raw, sha256=sha256(raw).hexdigest(), custody=custody)


def _manifest_projection(manifest, direction):
    return {target: None if member[direction] is None else dict(
        sha256=member[direction]['artifact']['sha256'], custody=member[direction]['custody'])
        for target, member in manifest['members'].items()}


def _verify_plan(*, plan, manifest, predecessor, predecessor_units):
    require(plan['installation_sha256'] == manifest['installation_sha256']
            and plan['manifest_sha256'] == digest(manifest),
            'foo_coupled_prepare_plan_scope')
    for direction in _DIRECTIONS:
        selected = plan['directions'][direction]
        reviewed = manifest['directions'][direction]
        require(selected['release_sha256'] == reviewed['release_sha256']
                and selected['selector'] == reviewed['selector']
                and selected['configuration'] == reviewed['configuration']
                and selected['roles'] == reviewed['roles']
                and selected['members'] == _manifest_projection(manifest, direction),
                'foo_coupled_prepare_plan_targets')
        for role, manager in selected['units'].items():
            prior = predecessor_units[role]
            require(manager['unit'] == prior['unit']
                    and {socket['unit'] for socket in manager['socket_units']}
                        == {socket['unit'] for socket in prior['socket_units']},
                    'foo_coupled_prepare_manager_identity')
    original = plan['directions']['predecessor']
    require(original['selector'] == predecessor['selector']
            and original['configuration'] == predecessor['configuration']
            and original['roles'] == predecessor['roles']
            and original['units'] == predecessor_units,
            'foo_coupled_prepare_predecessor_units')
    anchors = plan.get('unchanged_anchors', {})
    manifest_anchors = manifest.get('unchanged_anchors', {})
    require(anchors == {role: data['service_plan_sha256']
                        for role, data in manifest_anchors.items()}
            and all(original['units'][role]['execstart_sha256'] == pin
                    for role, pin in anchors.items()),
            'foo_coupled_prepare_anchors')


def prepare_coupled_release(*, intent, predecessor_path, predecessor_sha256,
                            stage_enrollment_path, stage_enrollment_sha256,
                            additions, replacements, directions, effective_plan_path,
                            effective_plan_sha256, unchanged_anchors,
                            verify_installer_exclusion, check=False):
    """Assemble and stage a single enrolled release, or check it without writes.

    One protected effective plan contains three separately reviewed directions.
    `replacements` contains only protected
    byte references and is reread through `_read`; callers cannot inject bytes.
    The return is the stage receipt from ``prepare`` plus the manifest digest.
    """
    require(type(intent) is HeldOverlayIntent and callable(verify_installer_exclusion)
            and type(check) is bool and type(unchanged_anchors) is dict,
            'foo_coupled_prepare_inputs')
    require(verify_installer_exclusion() is True, 'foo_coupled_prepare_exclusion')
    enrollment = _stage_enrollment(stage_enrollment_path, pinned_sha(stage_enrollment_sha256), intent)
    artifact_root = _path(enrollment['stage_parent']) / intent.operation_sha256
    inventory, inventory_pin, predecessor, predecessor_units = read_predecessor(
        path=predecessor_path, pin=predecessor_sha256,
        installation_sha256=intent.installation_sha256, operation_sha256=intent.operation_sha256,
        predecessor_release_sha256=intent.predecessor_release_sha256,
        verify_installer_exclusion=verify_installer_exclusion, additions=additions)
    require(verify_installer_exclusion() is True, 'foo_coupled_prepare_exclusion')
    effective_plan = _plan(_read(_path(str(effective_plan_path)), pinned_sha(effective_plan_sha256)),)
    images = {direction: {target: _replacement(value) for target, value in rows.items()}
              for direction, rows in replacements.items()}
    payloads, manifest = assemble(intent=intent, predecessor_inventory=inventory,
        predecessor_inventory_sha256=inventory_pin, replacements=images, directions=directions,
        artifact_root=artifact_root, unchanged_anchors=unchanged_anchors)
    manifest_pin = digest(manifest)
    _verify_plan(plan=effective_plan, manifest=manifest,
                 predecessor=predecessor, predecessor_units=predecessor_units)
    require(enrollment['manifest_sha256'] == manifest_pin
            and verify_installer_exclusion() is True,
            'foo_coupled_prepare_scope')
    receipt = prepare(enrollment_path=stage_enrollment_path,
        enrollment_sha256=stage_enrollment_sha256, payloads=payloads, manifest=manifest,
        manifest_sha256=manifest_pin, check=check)
    require(verify_installer_exclusion() is True, 'foo_coupled_prepare_exclusion')
    return dict(receipt, manifest_sha256=manifest_pin, inventory_sha256=inventory_pin)
