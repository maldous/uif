"""Fixed Control owner entry point for one approved maintenance original.

Run inside the reviewed owner runtime. The carrier binds the independent
configuration pin and verified installed wheel, never values from Linear,
an intake hint or an untrusted caller. No credentials are printed or copied.
"""

import argparse
import json
from pathlib import Path

from ..effect_authority import AuthorityIdentity, Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, digest, require, wire
from ..quota_handoff import LinearKey
from .control_bootstrap import (
    ControlBootstrapOriginal, FixedControlBootstrap, register_control_bootstrap,
)
from .ordinary_grant_caller import FirstOrdinaryGrant
from .remote_authority import AccessTransport, UnixAuthorityTransport, protected_record

_CARRIER_SCHEMA = 'uif.control-bootstrap-carrier/1'
_LOCAL_CARRIER_SCHEMA = 'uif.control-bootstrap-local-carrier/1'
_ORIGINAL_SCHEMA = 'uif.control-bootstrap-registration/1'
_MODES = ('register', 'verify', 'grant', 'observe')


def _original(record):
    try:
        d = dict(record)
        require(d.pop('schema') == _ORIGINAL_SCHEMA, 'bootstrap_original_schema')
        d['control'] = AuthorityIdentity(**d['control'])
        g = dict(d['grant'])
        key = LinearKey(**g['scope']['key'])
        g['scope'] = Scope(repository_id=g['scope']['repository_id'], key=key)
        g['source'] = SourcePin(**g['source'])
        d['grant'] = FirstOrdinaryGrant(**g)
        original = ControlBootstrapOriginal(**d)
    except (KeyError, TypeError, ValueError):
        raise Hold('bootstrap_original_invalid') from None
    require(original.bytes() == wire(record), 'bootstrap_original_shape')
    return original


def _absolute(value):
    require(type(value) is str, 'bootstrap_carrier_path')
    p = Path(value)
    require(p.is_absolute() and str(p) == value and '..' not in p.parts and p != Path('/'),
            'bootstrap_carrier_path')
    return p


def invoke(mode, *, config_path, config_sha256):
    """Use one independently pinned owner envelope. No free-form transport."""
    require(mode in _MODES, 'bootstrap_launcher_mode')
    cfg = protected_record(_absolute(config_path))
    common = {'schema', 'owner_uid', 'original_directory', 'registration_sha256', 'original'}
    local = cfg.get('schema') == _LOCAL_CARRIER_SCHEMA
    require((local and cfg.keys() == common | {'local_socket', 'peer_uid', 'directory_uid'}
             or cfg.get('schema') == _CARRIER_SCHEMA
             and cfg.keys() == common | {'origin', 'credential_file'} and type(cfg['origin']) is str)
            and digest(cfg) == pinned_sha(config_sha256),
            'bootstrap_carrier_config_changed')
    original = _original(cfg['original'])
    directory = _absolute(cfg['original_directory'])
    address = _absolute(cfg['local_socket'] if local else cfg['credential_file'])
    inputs = dict(expected_sha256=cfg['registration_sha256'],
                  launcher_bytes=Path(__file__).read_bytes(), owner_uid=cfg['owner_uid'])
    if mode == 'register':
        return register_control_bootstrap(directory, original, **inputs)
    transport = (UnixAuthorityTransport(address, peer_uid=cfg['peer_uid'], directory_uid=cfg['directory_uid'])
                 if local else AccessTransport(cfg['origin'], address))
    action = FixedControlBootstrap(directory, original, transport, **inputs)
    return {'verify': action.verify, 'grant': action.grant, 'observe': action.observe}[mode]()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=_MODES)
    parser.add_argument('--config', required=True)
    parser.add_argument('--config-sha256', required=True)
    args = parser.parse_args(argv)
    try:
        result = invoke(args.mode, config_path=args.config, config_sha256=args.config_sha256)
    except (Hold, OSError):
        parser.exit(1, 'Control bootstrap held; reconcile the protected original.\n')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
