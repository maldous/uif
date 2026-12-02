#!/usr/bin/env python3
"""Render the reviewed UIF Foo role units and exact role manifests."""

import argparse
from hashlib import sha256
from pathlib import Path
import re

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require, wire
from uif.stokowski_cloudflare.remote_authority import protected_record

from commissioned_normal_service import check_normal_stage

_ROLES = ('native', 'control', 'reviewer', 'writer')
_PRINCIPALS = {'native': (1000, 1000), 'control': (983, 975),
               'reviewer': (883, 883), 'writer': (0, 0), 'controller': (879, 879)}
_PORT_PEERS = {
    'native': {'workspace': 'control', 'workspace-read': 'control',
               'review-read': 'reviewer', 'control-read': 'control'},
    'control': {'admission': 'native', 'completion': 'native'},
    'reviewer': {'review': 'native', 'terminal-receipt': 'reviewer',
                 'verdict-read': 'control'},
    'writer': {'assignment': 'control'},
}


def _path(value):
    require(type(value) is str and re.fullmatch(r'/[a-zA-Z0-9._/-]+', value),
            'ordinary_commissioning_path')
    path = Path(value)
    require(str(path) == value and '..' not in path.parts,
            'ordinary_commissioning_path')
    return path


def _suite_entry(stage, *, module='ordinary_role_launch'):
    packages = stage / 'venv/lib/python3.12/site-packages'
    return (
        'import sys\n'
        f'sys.path.insert(0, {str(packages)!r})\n'
        f'from uif.stokowski_cloudflare.{module} import main\n'
        'main()\n'
    ).encode()


def _site(role):
    return f'from uif.stokowski_cloudflare.ordinary_foo_{role}_site import get_inputs\n'.encode()


def _role_directories(socket_root, ports):
    def entries(path, owner, group, peers):
        users = [f'u:{uid}:--x' for uid in sorted(peers)]
        acl = ','.join(['u::rwx', *users, 'g::---', 'm::r-x', 'o::---'])
        return [f'd {path} 0750 {owner} {group} - -', f'a {path} - - - - {acl}']

    lines = entries(socket_root, 0, 0, {_PRINCIPALS[role][0] for role in ports if _PRINCIPALS[role][0]})
    for role in ports:
        uid, gid = _PRINCIPALS[role]
        peers = {_PRINCIPALS[caller][0] for caller in ports[role].values()} - {uid}
        lines.extend(entries(socket_root / role, uid, gid, peers))
    return ('\n'.join(lines) + '\n').encode()


def _unit(role, interpreter, entry, manifest, manifest_pin, site, site_pin, config_pin,
          uid, gid, interval, control_credential):
    config_var = f'UIF_FOO_{role.upper()}_CONFIG_SHA256'
    lines = [
        '[Unit]', f'Description=UIF-1348 enrolled {role} role',
        'After=network-online.target systemd-tmpfiles-setup.service',
        '', '[Service]', 'Type=exec', f'User={uid}', f'Group={gid}', 'UMask=0007',
        'NoNewPrivileges=yes', 'Restart=on-failure', 'RestartPreventExitStatus=78',
        f'Environment={config_var}={config_pin}',
    ]
    if role == 'control':
        lines.append(f'LoadCredential=authority-access.json:{control_credential}')
    lines += [
        f'ExecStart={interpreter} -I -S -B {entry} '
        f'{role} --manifest {manifest} --manifest-sha256 {manifest_pin} '
        f'--site {site} --site-sha256 {site_pin} --recovery-interval {interval}',
        '', '[Install]', 'WantedBy=multi-user.target', '',
    ]
    return '\n'.join(lines).encode()


def _review_controller_unit(stage, interpreter, config_pin):
    return ('[Unit]\nDescription=UIF-1348 review controller\n'
            'After=network-online.target systemd-tmpfiles-setup.service\n\n'
            '[Service]\nType=exec\nUser=879\nGroup=879\nUMask=0007\n'
            'Restart=on-failure\nRestartPreventExitStatus=78\n'
            f'Environment=UIF_FOO_REVIEW_CONTROLLER_CONFIG_SHA256={config_pin}\n'
            f'ExecStart={interpreter} -I -S -B {stage / "review-controller-entry.py"}\n\n'
            '[Install]\nWantedBy=multi-user.target\n').encode()


def render(plan, *, expected_sha256):
    """Return detached outputs for an independently pinned, exact owner plan."""
    require(type(plan) is dict and plan.keys() - {'review_controller'} == {
        'schema', 'release_binding_sha256', 'installation_sha256', 'stage',
        'configuration_root', 'socket_root', 'control_credential', 'roles',
    } and plan['schema'] == 'uif.foo-ordinary-role-services/1'
        and digest(plan) == pinned_sha(expected_sha256), 'ordinary_commissioning_plan')
    binding = pinned_sha(plan['release_binding_sha256'])
    installation = pinned_sha(plan['installation_sha256'])
    stage = _path(check_normal_stage(plan['stage']))
    config_root = _path(plan['configuration_root'])
    sock_root = _path(plan['socket_root'])
    credential = _path(plan['control_credential'])
    require(config_root == Path('/etc/uif/ordinary-uif1348')
            and sock_root == Path('/run/uif-1348-7cf1f8ae')
            and credential == Path('/var/lib/uif-stokowski/idle-upgrade/commissioned-control-v1/authority-access.json'),
            'ordinary_commissioning_custody')
    rows = plan['roles']
    require(type(rows) is dict and rows.keys() == set(_ROLES), 'ordinary_commissioning_roles')
    principals = {}
    for role, row in rows.items():
        require(type(row) is dict and row.keys() == {
            'uid', 'gid', 'site_sha256', 'config_sha256', 'interval',
        }, 'ordinary_commissioning_role')
        uid, gid, interval = row['uid'], row['gid'], row['interval']
        require(type(uid) is int and type(gid) is int and (uid, gid) == _PRINCIPALS[role]
                and type(interval) is int and 1 <= interval <= 3600, 'ordinary_commissioning_principal')
        principals[role] = uid
        pinned_sha(row['site_sha256'])
        pinned_sha(row['config_sha256'])
    require(len(set(principals.values())) == len(_ROLES), 'ordinary_commissioning_role_separation')

    ports = _PORT_PEERS
    controller = plan.get('review_controller')
    native_pool = settlement_wakes = False
    if 'review_controller' in plan:
        require(type(controller) is dict and controller.keys() in (
                   {'config_sha256'}, {'config_sha256', 'native_pool'},
                   {'config_sha256', 'settlement_wakes'},
                   {'config_sha256', 'native_pool', 'settlement_wakes'})
                and ('native_pool' not in controller or controller['native_pool'] is True)
                and ('settlement_wakes' not in controller or controller['settlement_wakes'] is True),
                'ordinary_commissioning_review_controller')
        pinned_sha(controller['config_sha256'])
        native_pool = controller.get('native_pool') is True
        settlement_wakes = controller.get('settlement_wakes') is True
        require(not settlement_wakes or native_pool, 'ordinary_commissioning_settlement_wakes')
        principals['controller'] = _PRINCIPALS['controller'][0]
        ports = {**_PORT_PEERS, 'controller': {'review-guard': 'reviewer'},
                 'native': {**_PORT_PEERS['native'], 'guard-source': 'controller'}}
        if native_pool:
            ports['native']['review-pool'] = 'controller'
        if settlement_wakes:
            ports['native']['completion-ready'] = 'control'
            ports['control']['review-ready'] = 'reviewer'
    files = {'ordinary-role-entry.py': _suite_entry(stage),
             'uif1348-role-directories.conf': _role_directories(sock_root, ports)}
    interpreter = stage / 'venv/bin/python3.12'
    entry = stage / 'ordinary-role-entry.py'
    if controller is not None:
        files['review-controller-entry.py'] = _suite_entry(stage, module='ordinary_foo_review_controller_host')
        files['uif1348-review-controller.service'] = _review_controller_unit(
            stage, interpreter, controller['config_sha256'])
    for role, row in rows.items():
        manifest = config_root / (role + '-role.json')
        site = config_root / (role + '-site.py')
        raw = _site(role)
        require(sha256(raw).hexdigest() == row['site_sha256'], 'ordinary_commissioning_site_pin')
        files[site.name] = raw
        version = 3
        if role == 'native' and controller is not None:
            version = 6 if settlement_wakes else 5 if native_pool else 4
        elif role == 'control' and settlement_wakes:
            version = 6
        schema = f'uif.ordinary-role-assembly/{version}'
        cfg = {'schema': schema, 'role': role,
               'uid': row['uid'], 'gid': row['gid'], 'release_sha256': binding,
               'installation_sha256': installation, 'endpoints': {}}
        for port, caller in ports[role].items():
            path = sock_root / role / (port + '.sock')
            require(len(str(path).encode()) < 108, 'ordinary_commissioning_socket_path')
            cfg['endpoints'][port] = {'path': str(path), 'peer_uid': principals[caller]}
        files[manifest.name] = wire(cfg)
        if role == 'native':
            files['native-selected.json'] = wire({
                'schema': 'uif.selected-native-role/1',
                'manifest': str(manifest), 'manifest_sha256': digest(cfg),
                'site': str(site), 'site_sha256': row['site_sha256'],
                'config_sha256': row['config_sha256'], 'recovery_interval': row['interval'],
            })
        else:
            files[f'uif1348-{role}.service'] = _unit(
                role, interpreter, entry, manifest, digest(cfg), site, row['site_sha256'],
                row['config_sha256'], row['uid'], row['gid'], row['interval'], credential)
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', required=True, type=Path)
    parser.add_argument('--plan-sha256', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    files = render(protected_record(args.plan), expected_sha256=args.plan_sha256)
    args.output.mkdir(mode=0o700)
    for name, raw in files.items():
        with (args.output / name).open('xb') as stream:
            stream.write(raw)


if __name__ == '__main__':
    main()
