"""Assemble a detached Stock Codex archive in the release owner's custody."""

import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
from zipfile import ZipFile

from commit_commissioned_normal_upgrade import decode_upgrade_original, _target
from commissioned_normal_service import render_normal_dropin, render_normal_selection
from compose_forward_normal_launch import compose
from render_detached_normal_stage import render_detached_normal_stage
from stage_commissioned_normal_runtime import SITE, _members, _project_member_map
from uif.handoff_store import decode

PREDECESSOR_PIN = '9fca545f75bb23bdd407b8f5872aeb7893c1a6b3537b64f268e996458c0da8d6'
SOURCE = ('650fc4d047f50f4f09473004d68e238d443d0562', '4b704daaca985e1e0ff290d9a613c088866f4cd2')
RENDERER = '10580066f487d069dd2c1bf05c4bf225b6d8a994'
UIF_PIN = '43e4230bcbff4c04ac1ed95748d054e229070b1dc7ac432714cbc21c31aa3647'
SOCKET_WHEEL_PIN = '1637db62fad1dc833276dded54215f2c7fa46912301a24bd94d45d46a011ceec'
SITE_ROOT = SITE.removesuffix('uif/stokowski_cloudflare/')
AUTHORITY = 'selector-v1/remote-authority.json'
POLICY = 'selector-v1/workers-ai-parked.json'
INTERPRETER = 'venv/bin/python3.12'
DROPIN = '90-uif-commissioned-normal.conf'
OWNER_TEMPLATE_PIN = 'c9960ea925d3a02d389f8be10dd0c4729d2308489ca0f3715deea6fb84fe344a'


def digest(raw):
    return sha256(raw).hexdigest()


def pinned_bytes(path, expected):
    raw = path.read_bytes()
    if digest(raw) != expected:
        raise ValueError('Packaging input differs from its retained pin')
    return raw


def wheel_members(path, expected, package, distribution):
    raw = pinned_bytes(path, expected)
    result = {}
    with ZipFile(BytesIO(raw)) as wheel:
        for item in wheel.infolist():
            if item.is_dir():
                continue
            if (item.filename.split('/')[0] not in (package, distribution)
                    or item.filename in result):
                raise ValueError('Unexpected member in pinned pure Python wheel')
            result[item.filename] = (wheel.read(item), 0o444)
    if f'{distribution}/RECORD' not in result:
        raise ValueError('Missing wheel record')
    return {SITE_ROOT + name: value for name, value in result.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('predecessor', 'stage', 'base_wheel', 'dependency_wheel', 'owner',
                     'authority', 'policy', 'output'):
        parser.add_argument(argument, type=str if argument == 'stage' else Path)
    parser.add_argument('--approved-pins', type=Path, required=True)
    args = parser.parse_args()
    approved = decode(args.approved_pins.read_bytes(), limit=4096)
    if approved.keys() != {'owner_module_sha256', 'authority_sha256', 'policy_sha256'}:
        raise ValueError('Expected the owner-reviewed target input pins')
    prior = decode_upgrade_original(
        (args.predecessor / 'upgrade-original.json').read_bytes(), PREDECESSOR_PIN)
    _target(prior, (args.predecessor / 'selection.json').read_bytes(),
            (args.predecessor / DROPIN).read_bytes())
    values = _members((args.predecessor / 'bundle.tar').read_bytes(), prior.staged)
    retained_launcher = values['launch.py'][0]
    owner = pinned_bytes(args.owner, approved['owner_module_sha256'])
    if approved['owner_module_sha256'] == OWNER_TEMPLATE_PIN:
        raise ValueError('Expected the privately filled owner module')
    try:
        compile(owner, 'managed_codex_owner.py', 'exec')
    except SyntaxError:
        raise ValueError('Invalid owner module source') from None
    prior_authority = decode(values[AUTHORITY][0], limit=128_000)
    authority = pinned_bytes(args.authority, approved['authority_sha256'])
    policy = pinned_bytes(args.policy, approved['policy_sha256'])
    target_authority = decode(authority, limit=128_000)
    target_policy = decode(policy, limit=128_000)
    if (target_authority['access_credential'] != prior_authority['access_credential']
            or target_authority['stage'] != Path(args.stage).name
            or target_authority['unit'] != prior_authority['unit']
            or target_authority['route'] is not None
            or target_policy['provider_mode'] != 'codex'):
        raise ValueError('Expected the approved Codex-only stage and existing credential reference')

    uif = wheel_members(args.base_wheel, UIF_PIN, 'uif', 'uif_operating_controls-2.0.1.dist-info')
    websockets = wheel_members(args.dependency_wheel, SOCKET_WHEEL_PIN, 'websockets',
                               'websockets-16.0.dist-info')
    for name in tuple(values):
        if not name.startswith(SITE_ROOT):
            continue
        root = name.removeprefix(SITE_ROOT).split('/')[0]
        if root in ('uif', 'websockets') or (
                root.endswith('.dist-info') and root.startswith(('uif_operating_controls-', 'websockets-'))):
            del values[name]
    values.update(uif)
    values.update(websockets)
    values[SITE + 'managed_codex_owner.py'] = (owner, 0o444)
    values[AUTHORITY] = (authority, 0o444)
    values[POLICY] = (policy, 0o444)
    pins = tuple(digest(values[SITE + name + '.py'][0]) for name in
                 ('launcher', 'native_composition', 'remote_authority', 'remote_source', 'native', 'turn'))
    launcher = compose(retained_launcher, args.stage, pins, commissioned_source=SOURCE,
                       managed_codex_pin=digest(owner))
    values['launch.py'] = (launcher, values['launch.py'][1])
    archive, receipt = render_detached_normal_stage(values)
    selector = render_normal_selection(args.stage, source_head=SOURCE[0], source_tree=SOURCE[1],
                                       release_sha256=receipt['members_sha256'],
                                       launcher_sha256=digest(launcher),
                                       interpreter_sha256=digest(values[INTERPRETER][0]),
                                       authority_config_sha256=digest(authority))
    dropin = render_normal_dropin(args.stage)
    receipt.update(renderer_commit=RENDERER, wheel_source_head=SOURCE[0], wheel_source_tree=SOURCE[1],
                   predecessor_original_sha256=PREDECESSOR_PIN, owner_module_sha256=digest(owner),
                   selector_sha256=digest(selector), dropin_sha256=digest(dropin))
    args.output.mkdir(mode=0o700)
    for name, raw in (('bundle.tar', archive), ('selection.json', selector), (DROPIN, dropin),
                      ('candidate-pins.json', (json.dumps(receipt, indent=2) + '\n').encode()),
                      ('member-manifest.json', (json.dumps(_project_member_map(values),
                                                          sort_keys=True, indent=2) + '\n').encode())):
        with (args.output / name).open('xb') as stream:
            stream.write(raw)


if __name__ == '__main__':
    main()
