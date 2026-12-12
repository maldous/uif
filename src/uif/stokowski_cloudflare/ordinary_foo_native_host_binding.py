"""Root-pinned Foo Native host inputs for UIF-1348 role commissioning."""

from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess

from ..effect_authority import AuthorityIdentity, Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from .ordinary_admission_evidence import CurrentOrdinarySource
from .ordinary_control_approved_plan_transport import bind_control_approved_plan_client
from .ordinary_foo_native_site import FooNativeMaterial, FooNativeSources
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_role_assembly import EnrolledAssembly
from .remote_authority import protected_record
from .native_workspace_preparation import verify_pinned_bundle

_CONFIG = Path('/etc/uif/ordinary-uif1348/native.json')
_PIN_ENV = 'UIF_FOO_NATIVE_CONFIG_SHA256'
_SCHEMA = 'uif.ordinary-foo-native-host/1'
def _path(raw):
    path = Path(raw)
    require(type(raw) is str and path.is_absolute() and path != Path('/') and '..' not in path.parts,
            'ordinary_foo_native_host_path')
    return path


def _endpoint(raw):
    require(type(raw) is dict and set(raw) == {'path', 'uid'}, 'ordinary_foo_native_host_endpoint')
    return OwnerEndpoint(_path(raw['path']), raw['uid'])


def _config():
    value = protected_record(_CONFIG)
    require(type(value) is dict and value.get('schema') == _SCHEMA
            and digest(value) == pinned_sha(os.environ.get(_PIN_ENV, '')),
            'ordinary_foo_native_host_pin')
    return value


def normal_workspace_reference(value):
    """Read the optional reference only from the already pinned host material."""
    if 'normal_workspace' not in value:
        return None
    record = value['normal_workspace']
    require(type(record) is dict and set(record) == {'path', 'sha256'},
            'ordinary_foo_native_normal_workspace_reference')
    return _path(record['path']), pinned_sha(record['sha256'])


def _material(value):
    require(set(value) - {'review_pool', 'historical_review_bootstrap', 'candidate_batch', 'settlement_wake',
                          'normal_workspace'} == {'schema', 'release_binding_sha256', 'installation_sha256',
            'native_uid', 'control_uid', 'projects', 'workspace_roots', 'journal_root',
            'endpoints', 'source_records'}, 'ordinary_foo_native_host_shape')
    endpoints, roots = value['endpoints'], value['workspace_roots']
    require(type(endpoints) is dict and set(endpoints) == {'control_workspace', 'control_completion'}
            and type(roots) is dict and set(roots) == set(value['projects']),
            'ordinary_foo_native_host_shape')
    material = FooNativeMaterial(
        release_binding_sha256=pinned_sha(value['release_binding_sha256']),
        installation_sha256=pinned_sha(value['installation_sha256']), native_uid=value['native_uid'],
        control_uid=value['control_uid'], projects=tuple(value['projects']),
        workspace_roots={project: _path(root) for project, root in roots.items()},
        journal_root=_path(value['journal_root']),
        control_workspace_endpoint=_endpoint(endpoints['control_workspace']),
        candidate_batch=value.get('candidate_batch', False),
        settlement_wake=value.get('settlement_wake', False))
    return material, _endpoint(endpoints['control_completion']), _path(value['source_records'])


def _record_name(source):
    return sha256(wire(asdict(source))).hexdigest() + '.json'


def _source_reader(directory):
    def observe(source):
        require(type(source) is SourcePin, 'ordinary_foo_native_source_pin')
        path = directory / _record_name(source)
        record = protected_record(path)
        require(type(record) is dict and set(record) == {
            'source', 'current_develop', 'bundle', 'bundle_sha256', 'project_root'},
            'ordinary_foo_native_source_record')
        try:
            selected = SourcePin(**record['source'])
        except (TypeError, ValueError):
            raise Hold('ordinary_foo_native_source_record') from None
        bundle, root = _path(record['bundle']), _path(record['project_root'])
        require(selected == source and record['current_develop'] == source.base
                and bundle.is_file(),
                'ordinary_foo_native_source_record')
        verify_pinned_bundle(bundle, pinned_sha(record['bundle_sha256']))
        try:
            output = subprocess.check_output(['git', '-C', str(root), 'ls-remote', 'origin',
                                              'refs/heads/develop'], text=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as error:
            raise Hold('ordinary_foo_native_source_remote') from error
        rows = [line.split('\t', 1) for line in output.splitlines() if '\t' in line]
        require(len(rows) == 1 and rows[0] == [source.base, 'refs/heads/develop'],
                'ordinary_foo_native_source_remote_changed')
        return CurrentOrdinarySource(source, source.base, bundle, record['bundle_sha256'])
    return observe


def _control_receipt_required(_hint):
    """Do not manufacture Control's provisioning decision in Native custody.

    The live Native prepare/recovery ports retain and reopen the exact
    workspace original themselves.  ``AuthenticatedOrdinaryWorkspace`` adds
    the distinct Control placement decision, so this generic evidence hook
    must hold rather than treating ``None`` as a workspace disposition.
    """
    raise Hold('ordinary_native_workspace_control_receipt_required')


def load_native_host_binding(*, assembly, config=None):
    """Load root-pinned non-secret material and protected Control approval client."""
    require(type(assembly) is EnrolledAssembly, 'ordinary_foo_native_host_assembly')
    material, completion, source_records = _material(_config() if config is None else config)
    require(assembly.role == 'native' and assembly.uid == material.native_uid
            and assembly.release_sha256 == material.release_binding_sha256
            and assembly.installation_sha256 == material.installation_sha256,
            'ordinary_foo_native_host_assembly')
    authorization = bind_control_approved_plan_client(
        endpoint=completion, native_uid=material.native_uid,
        release_sha256=material.release_binding_sha256)
    # Workspace originals remain Native-local and are served by the existing
    # prepare/readback ports; Control adds its separate placement decision.
    return material, FooNativeSources(authorization, _source_reader(source_records),
                                      _control_receipt_required)
