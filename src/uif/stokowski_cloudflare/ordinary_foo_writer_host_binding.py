"""Root-pinned, credential-free host material for the ordinary writer."""

import os
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, digest, require
from .ordinary_control_inputs import ApprovedPolicyHead
from .ordinary_foo_writer_site import FooWriterMaterial
from .ordinary_role_assembly import EnrolledAssembly
from .ordinary_standing_withdrawal import parse_standing_withdrawals
from .remote_authority import protected_record

_CONFIG = Path('/etc/uif/ordinary-uif1348/writer.json')
_PIN_ENV = 'UIF_FOO_WRITER_CONFIG_SHA256'
_SCHEMA = 'uif.ordinary-foo-writer-host/1'


def _path(value):
    require(type(value) is str and Path(value).is_absolute() and value != '/'
            and '..' not in Path(value).parts, 'ordinary_foo_writer_host_path')
    return Path(value)


def _identity(value):
    require(type(value) is dict and set(value) == {
        'authority_id', 'deployment_sha256', 'policy_sha256', 'session_id'},
        'ordinary_foo_writer_host_identity')
    return AuthorityIdentity(**value)


def _config():
    pin = pinned_sha(os.environ.get(_PIN_ENV, ''))
    value = protected_record(_CONFIG)
    require(type(value) is dict and value.get('schema') == _SCHEMA and digest(value) == pin,
            'ordinary_foo_writer_host_pin')
    return value


def _material(value):
    try:
        require(set(value) - {'automatic_intake_epoch', 'retained_release_sha256', 'standing_withdrawals'} == {
            'schema', 'release_binding_sha256', 'installation_sha256', 'control_uid',
            'workspace_uid', 'identity', 'control_identity', 'workspace_roots',
            'writer_journal_root', 'standing_policy_snapshot', 'baseline', 'projects'},
            'ordinary_foo_writer_host_shape')
        baseline = value['baseline']
        require(type(baseline) is dict and set(baseline) == {
            'installation_sha256', 'generation', 'policy_sha256'},
            'ordinary_foo_writer_host_baseline')
        roots = value['workspace_roots']
        require(type(roots) is dict and all(type(name) is str for name in roots),
                'ordinary_foo_writer_host_roots')
        return FooWriterMaterial(
            release_binding_sha256=pinned_sha(value['release_binding_sha256']),
            installation_sha256=pinned_sha(value['installation_sha256']),
            control_uid=value['control_uid'], workspace_uid=value['workspace_uid'],
            identity=_identity(value['identity']), control_identity=_identity(value['control_identity']),
            workspace_roots={name: _path(path) for name, path in roots.items()},
            writer_journal_root=_path(value['writer_journal_root']),
            standing_policy_snapshot=_path(value['standing_policy_snapshot']),
            baseline=ApprovedPolicyHead(**baseline), projects=tuple(value['projects']),
            automatic_intake_epoch=value.get('automatic_intake_epoch'),
            retained_release_sha256=value.get('retained_release_sha256'),
            standing_withdrawals=parse_standing_withdrawals(value.get('standing_withdrawals', []),
                projects=tuple(value['projects']), installation_sha256=value['installation_sha256']))
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_foo_writer_host_shape') from None


def load_writer_host_binding(*, assembly):
    """Return fixed root writer inputs; config cannot supply callbacks or secrets."""
    require(type(assembly) is EnrolledAssembly and os.getuid() == os.geteuid() == 0,
            'ordinary_foo_writer_host_assembly')
    material = _material(_config())
    require(assembly.role == 'writer' and assembly.uid == 0
            and assembly.release_sha256 == material.release_binding_sha256
            and assembly.installation_sha256 == material.installation_sha256,
            'ordinary_foo_writer_host_assembly')
    return material
