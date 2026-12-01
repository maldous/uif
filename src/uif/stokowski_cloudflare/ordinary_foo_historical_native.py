"""Serve one sealed historical result under Native's enrolled Foo identity."""

import argparse
import json
from pathlib import Path
import re
import signal
from threading import Event
from types import ModuleType

from ..handoff_store import digest, require
from .ordinary_completion_recovery_transport import (
    bind_native_completion_page_ingress, bind_native_completion_result_ingress,
)
from .ordinary_foo_native_pool import _protected_bytes, build_foo_native_pool_owner
from .ordinary_foo_native_site import bind_foo_historical_review
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_pool_review_transport import bind_native_pool_review_ingress
from .ordinary_role_assembly import HISTORICAL_NATIVE_SCHEMA, EnrolledAssembly
from .ordinary_role_driver import drive_enrolled_role
from .remote_authority import protected_record

_CONFIG_ROOT = Path('/etc/uif/ordinary-uif1348/recovery')
_SOCKET_ROOT = Path('/run/uif-1353-review-recovery')
_STAGES = Path('/opt/uif-stokowski')
_PEERS = {'review-read': 883, 'control-read': 983, 'guard-source': 879, 'review-pool': 879}
_SCHEMA = 'uif.ordinary-foo-historical-native/1'


def _managed_binding(stage_name, expected_sha256):
    # The normal archive reuses an independently pinned owner member. Loading
    # it here supplies the real included-only account observation to Pool.
    require(type(stage_name) is str
            and re.fullmatch(r'uif1313-normal-[a-z0-9][a-z0-9.-]{1,65}', stage_name),
            'ordinary_foo_historical_native_managed_stage')
    stage = _STAGES / stage_name
    path = stage / 'venv/lib/python3.12/site-packages/uif/stokowski_cloudflare/managed_codex_owner.py'
    owner = ModuleType('_uif_historical_managed_codex_owner')
    owner.__package__ = __package__
    owner.__file__ = str(path)
    exec(compile(_protected_bytes(path, expected_sha256), str(path), 'exec', dont_inherit=True),
         owner.__dict__)
    return owner.build_binding(path=stage / 'selector-v1/remote-authority.json',
                               unit='stokowski-foo.service', stage=stage.name)


def _bind_ports(assembly, config, stock):
    expected_endpoints = {name: OwnerEndpoint(_SOCKET_ROOT / 'native' / (name + '.sock'), 1000)
                          for name in _PEERS}
    require(type(assembly) is EnrolledAssembly
            and (assembly.role, assembly.uid, assembly.gid, assembly.schema)
                == ('native', 1000, 1000, HISTORICAL_NATIVE_SCHEMA)
            and dict(assembly.endpoints) == expected_endpoints and dict(assembly.peer_uids) == _PEERS
            and type(config) is dict and set(config) == {
                'schema', 'installation_sha256', 'release_binding_sha256', 'review_pool',
                'historical_review_bootstrap', 'managed_codex_stage', 'managed_codex_owner_sha256'}
            and config['schema'] == _SCHEMA
            and config['installation_sha256'] == assembly.installation_sha256
            and config['release_binding_sha256'] == assembly.release_sha256,
            'ordinary_foo_historical_native_binding')
    profile, owner = build_foo_native_pool_owner(config=config['review_pool'], stock=stock,
                                                  projects=('UIF', 'OffMenu'))
    recovery = bind_foo_historical_review(historical=config['historical_review_bootstrap'],
        installation_sha256=assembly.installation_sha256, profile_sha256=profile,
        pool_prepare=owner.prepare)
    binding = {'native_uid': assembly.uid, 'release_sha256': assembly.release_sha256}

    def lookup(request):
        require(request.signal == recovery['signal'], 'ordinary_foo_historical_native_original')
        return owner.lookup(request)

    def settle(request, terminal):
        require(request.signal == recovery['signal'], 'ordinary_foo_historical_native_original')
        return owner.settle(request, terminal)

    return {
        'review-read': bind_native_completion_page_ingress(
            owner_uid=_PEERS['review-read'], read_native=recovery['read_native'],
            read_result=recovery['read_result'], **binding),
        'control-read': bind_native_completion_result_ingress(
            owner_uid=_PEERS['control-read'], read_result=recovery['read_result'], **binding),
        'guard-source': bind_native_completion_result_ingress(
            owner_uid=_PEERS['guard-source'], read_result=recovery['read_result'], **binding),
        'review-pool': bind_native_pool_review_ingress(
            controller_uid=_PEERS['review-pool'], profile_sha256=profile, prepare=recovery['prepare'],
            lookup=lookup, settle=settle, **binding),
    }, None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--config-sha256', required=True)
    args = parser.parse_args(argv)
    config = protected_record(_CONFIG_ROOT / 'native.json')
    require(digest(config) == args.config_sha256, 'ordinary_foo_historical_native_config_pin')
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    def make_ports(assembly):
        return _bind_ports(assembly, config, _managed_binding(
            config.get('managed_codex_stage'), config.get('managed_codex_owner_sha256')))

    def on_bound(assembly):
        print(json.dumps({'event': 'listeners_bound', 'role': 'historical-native',
                          'uid': assembly.uid, 'installation_sha256': assembly.installation_sha256,
                          'release_binding_sha256': assembly.release_sha256}), flush=True)

    def on_hold(lane):
        print(json.dumps({'event': 'request_held', 'role': 'historical-native',
                          'lane': lane}), flush=True)

    drive_enrolled_role(manifest=_CONFIG_ROOT / 'native-role.json',
        manifest_sha256=args.manifest_sha256, make_ports=make_ports, stop=stop,
        recovery_interval=30, on_bound=on_bound, on_hold=on_hold)


if __name__ == '__main__':
    main()
