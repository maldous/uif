"""Pure paired custody-profile projection for a Foo coupled release.

The custody service keeps its protocol configuration.  Its retained writer
launcher is the one dependency that names the owner configuration directly,
so it is rebound as an exact pair for each physical direction.
"""
from copy import deepcopy
from pathlib import PurePosixPath

from uif.handoff_store import digest, require, wire
from uif.effect_authority import pinned_sha


_OWNER_ROOTS = ('workspace_root', 'plan_heads', 'plan_records', 'stage_policies',
                'admission_leaves', 'publisher_journal')
_OWNER_ENDPOINTS = ('publisher_endpoint', 'control_endpoint', 'native_workspace_endpoint')
_LAUNCHER = {'schema', 'owner', 'publisher', 'source', 'review', 'author_manifest',
             'author_manifest_sha256', 'stock', 'stock_metadata', 'stock_class',
             'control_material', 'deployment_socket', 'deployment_unit', 'custody_unit',
             'journal_root', 'event_root', 'evidence_root'}
_LAUNCHER_OPTIONAL = {'publish_recovery', 'effect_stream'}
_CUSTODY = {'schema', 'installation_sha256', 'release_sha256', 'socket', 'native_gid',
            'native_unit', 'namespace_site', 'namespace_sha256', 'writer_root', 'journal_root',
            'publisher_enrollment'}
_PUBLISHER = {'publisher_profile', 'publisher_profile_sha256'}
_WRITER = {'writer_launcher_profile', 'writer_launcher_profile_sha256'}


def _path(value, reason):
    require(type(value) is str and value.startswith('/') and value != '/' and '\\' not in value
            and '..' not in PurePosixPath(value).parts and str(PurePosixPath(value)) == value,
            reason)
    return value


def _owners(prior, selected):
    prior_fields = {'schema', 'installation_sha256', 'release_sha256', 'control_unit',
                    *_OWNER_ROOTS, *_OWNER_ENDPOINTS}
    require(type(prior) is dict and set(prior) == prior_fields
            and prior['schema'] == 'uif.foo-normal-owner-configuration/1'
            and type(selected) is dict and set(selected) == prior_fields | {
                'writer_barrier', 'physical_release_sha256'}
            and selected['schema'] == 'uif.foo-normal-owner-configuration/3',
            'foo_coupled_custody_owner_schema')
    for key in ('installation_sha256', 'release_sha256'):
        pinned_sha(prior[key])
    gate = selected['writer_barrier']
    require(type(gate) is dict and set(gate) == {'directory', 'device', 'inode', 'operation_sha256'}
            and type(gate['device']) is int and gate['device'] > 0
            and type(gate['inode']) is int and gate['inode'] > 0
            and pinned_sha(gate['operation_sha256'])
            and pinned_sha(selected['physical_release_sha256']) != prior['release_sha256']
            and digest(selected) == digest(dict(prior, schema='uif.foo-normal-owner-configuration/3',
                writer_barrier=gate, physical_release_sha256=selected['physical_release_sha256'])),
            'foo_coupled_custody_owner_changed')
    for key in (*_OWNER_ROOTS, 'control_unit'):
        _path(prior[key], 'foo_coupled_custody_owner_path') if key != 'control_unit' else require(
            type(prior[key]) is str and prior[key].endswith('.service'), 'foo_coupled_custody_owner_unit')
    for key in _OWNER_ENDPOINTS:
        value = prior[key]
        require(type(value) is dict and set(value) == {'path', 'uid'} and type(value['uid']) is int,
                'foo_coupled_custody_owner_endpoint')
        _path(value['path'], 'foo_coupled_custody_owner_endpoint')


def _launcher(value, owner, owner_path):
    require(type(value) is dict and set(value) - _LAUNCHER_OPTIONAL == _LAUNCHER
            and value['schema'] == 'uif.foo-configured-normal-launcher/1'
            and type(value['owner']) is dict and set(value['owner']) == {'path', 'sha256'}
            and value['owner'] == {'path': owner_path, 'sha256': digest(owner)},
            'foo_coupled_custody_launcher_owner')
    for key in ('publisher', 'source', 'review', 'stock_class'):
        require(type(value[key]) is dict and set(value[key]) == {'path', 'sha256'},
                'foo_coupled_custody_launcher_reference')
        _path(value[key]['path'], 'foo_coupled_custody_launcher_reference')
        pinned_sha(value[key]['sha256'])
    stock = value['stock']
    require(type(stock) is dict and set(stock) == {'release', 'uid', 'gid', 'build_sha256', 'policy_sha256',
                'workspace_root', 'policy', 'profile', 'binary', 'socket'}
            and type(stock['uid']) is int and stock['uid'] > 0 and type(stock['gid']) is int
            and stock['workspace_root'] == owner['workspace_root'], 'foo_coupled_custody_launcher_stock')
    for key in ('workspace_root', 'policy', 'profile', 'binary', 'socket', 'stock_metadata',
                'control_material', 'deployment_socket', 'journal_root', 'event_root', 'evidence_root'):
        _path(value[key] if key in value else stock[key], 'foo_coupled_custody_launcher_path')
    for key in ('author_manifest_sha256', 'build_sha256', 'policy_sha256'):
        pinned_sha(value[key] if key in value else stock[key])
    require(type(value['deployment_unit']) is str and value['deployment_unit'].endswith('.service')
            and type(value['custody_unit']) is str and value['custody_unit'].endswith('.service'),
            'foo_coupled_custody_launcher_scope')


def render_custody_profile(*, profile, prior_launcher, selected_launcher, selected_launcher_path,
                           prior_owner, selected_owner, selected_owner_path):
    """Return canonical custody-profile bytes with only the writer pair changed."""
    _owners(prior_owner, selected_owner)
    require(type(prior_launcher) is dict and type(prior_launcher.get('owner')) is dict,
            'foo_coupled_custody_launcher_owner')
    prior_path = _path(prior_launcher['owner'].get('path'), 'foo_coupled_custody_launcher_path')
    selected_path = _path(selected_launcher_path, 'foo_coupled_custody_launcher_path')
    require(_path(selected_owner_path, 'foo_coupled_custody_owner_path') == selected_owner_path,
            'foo_coupled_custody_owner_path')
    _launcher(prior_launcher, prior_owner, prior_path)
    _launcher(selected_launcher, selected_owner, selected_owner_path)
    prior_core = {key: value for key, value in prior_launcher.items()
                  if key not in (_LAUNCHER_OPTIONAL | {'owner'})}
    selected_core = {key: value for key, value in selected_launcher.items()
                     if key not in (_LAUNCHER_OPTIONAL | {'owner'})}
    # The recovered rollback packages prove these two optional runtime hooks
    # may differ. They are outside the stock writer proof. Every protocol,
    # stock, workspace and custody input remains byte-for-byte identical.
    require(selected_core == prior_core, 'foo_coupled_custody_launcher_changed')
    require(type(profile) is dict and set(profile) == _CUSTODY | _PUBLISHER | _WRITER
            and profile['schema'] == 'uif.foo-normal-custody-service/1'
            and (profile['installation_sha256'], profile['release_sha256']) == (
                prior_owner['installation_sha256'], prior_owner['release_sha256'])
            and profile['writer_launcher_profile_sha256'] == digest(prior_launcher),
            'foo_coupled_custody_profile')
    for key in ('socket', 'namespace_site', 'writer_root', 'journal_root', 'publisher_enrollment'):
        _path(profile[key], 'foo_coupled_custody_profile_path')
    _path(profile['writer_launcher_profile'], 'foo_coupled_custody_profile_path')
    pinned_sha(profile['namespace_sha256'])
    require(type(profile['native_gid']) is int and profile['native_gid'] > 0
            and type(profile['native_unit']) is str and profile['native_unit'].endswith('.service'),
            'foo_coupled_custody_profile')
    _path(profile['publisher_profile'], 'foo_coupled_custody_profile_path')
    pinned_sha(profile['publisher_profile_sha256'])
    return wire(dict(profile, writer_launcher_profile=selected_path,
                     writer_launcher_profile_sha256=digest(selected_launcher)))
