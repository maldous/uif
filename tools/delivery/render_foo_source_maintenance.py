"""Offline transport of a separately approved Source maintenance original.

No owner is appointed and no approval is minted here. Exact supplied approval
bytes are returned only after the independent enrolled verifier accepts the
complete scope. Distinct verify/apply envelopes preserve one approval/original.
Live Source/Native identity, journal exclusion and canonical-ref checks remain
mandatory at the real operation boundary. No host, Git or service calls occur.
"""
from dataclasses import asdict, fields
from copy import deepcopy
from hashlib import sha1, sha256
import struct

from uif.effect_authority import SourcePin, pinned_sha
from uif.handoff_store import digest, require, wire
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_standing_source import (
    INITIAL_SCHEMA, MAINTENANCE_SCHEMA, SourceAuthority, parse_standing_source,
)
from uif.stokowski_cloudflare.ordinary_foo_native_host_binding import _record_name
from uif.stokowski_foo_checkout_export import MAX_BUNDLE_BYTES
from uif.stokowski_foo_isolation_artifacts import _path
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_plan_ready import Selection
from uif.stokowski_foo_source_maintenance import APPROVAL_SCHEMA
from uif.stokowski_foo_writer_barrier import WriterBarrier


_ROOTS = ('workspace_root','plan_heads','plan_records','stage_policies','admission_leaves','publisher_journal')
_ENDPOINTS = ('publisher_endpoint','control_endpoint','native_workspace_endpoint')
_SOURCE_ROOTS = ('source_root','approval_root','publication_journal','refresh_journal')
_META_ROOTS = ('approval_root','stage_approval_root','outbox','event_root')
_PATHS = {'configuration','profile','metadata','selected','first_original','candidate_record','bundle',
          'approval','verify_enrollment','apply_enrollment','maintenance_journal'}


def _pinned(value, pin, reason):
    require(type(value) is dict and digest(value) == pinned_sha(pin),reason)
    return value


def _owner(row):
    names = {'schema',*(field.name for field in fields(FooNormalOwnerConfiguration))}
    schema = row.get('schema')
    expected = (names-{'writer_barrier','physical_release_sha256'} if schema == 'uif.foo-normal-owner-configuration/1'
        else names-{'physical_release_sha256'} if schema == 'uif.foo-normal-owner-configuration/2'
        else names if schema == 'uif.foo-normal-owner-configuration/3' else set())
    require(set(row) == expected and expected, 'foo_source_render_owner')
    if schema == 'uif.foo-normal-owner-configuration/3':
        pinned_sha(row['physical_release_sha256'])
    values = {key:value for key,value in row.items() if key != 'schema'}
    for key in _ROOTS:
        values[key] = _path(row[key])
    for key in _ENDPOINTS:
        entry = row[key]
        require(type(entry) is dict and set(entry) == {'path','uid'}, 'foo_source_render_owner_endpoint')
        values[key] = OwnerEndpoint(_path(entry['path']),entry['uid'])
    if 'writer_barrier' in values:
        gate = row['writer_barrier']
        require(type(gate) is dict and set(gate) == {'directory','device','inode','operation_sha256'},
                'foo_source_render_owner_barrier')
        values['writer_barrier'] = WriterBarrier(_path(gate['directory']),gate['device'],gate['inode'],
                                                row['installation_sha256'],gate['operation_sha256'])
    return FooNormalOwnerConfiguration(**values)


def _bundle(raw, source, expected):
    """Transport integrity and exact sole ref, not a fabricated Git-tree proof."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BUNDLE_BYTES
            and sha256(raw).hexdigest() == pinned_sha(expected), 'foo_source_render_bundle_pin')
    header,separator,pack = raw.partition(b'\n\n')
    lines = header.splitlines()
    require(separator and lines and lines[0] in (b'# v2 git bundle',b'# v3 git bundle'),
            'foo_source_render_bundle_header')
    body = lines[1:]
    if lines[0] == b'# v3 git bundle':
        require(body and body[0] == b'@object-format=sha1', 'foo_source_render_bundle_format')
        body = body[1:]
    require(body == [(source.head+' refs/heads/develop').encode('ascii')]
            and len(pack) >= 32 and pack[:4] == b'PACK'
            and struct.unpack('>I',pack[4:8])[0] in (2,3)
            and struct.unpack('>I',pack[8:12])[0] > 0
            and sha1(pack[:-20]).digest() == pack[-20:], 'foo_source_render_bundle_transport')


def render_source_maintenance(*, approval, approval_sha256, verify_approved_input,
        owner, owner_sha256, profile, profile_sha256, metadata, metadata_sha256,
        selected, selected_sha256, first_original, first_original_sha256,
        candidate_record, candidate_record_sha256, bundle, paths, paths_sha256, now,
        prior_maintenance=None):
    """Return approval/verify/apply bytes, their distinct pins and declared paths.

    All documents are exact decoded dictionaries plus independently retained
    pins. approval MUST already be a separately approved APPROVAL_SCHEMA input;
    it is never synthesized from candidate data. verify_approved_input(request,
    approval) is mandatory and must authenticate the existing separate owner's
    authorization of every request pin/path, not approve or echo caller data.

    paths exact keys: configuration,profile,metadata,selected,first_original,
    candidate_record,bundle,approval,verify_enrollment,apply_enrollment,
    maintenance_journal. They are declared protected sites, not filesystem
    custody observations. The existing owner must independently verify custody.
    now is an explicit observation time, not inferred from an old receipt.

    For a previously maintained pointer, prior_maintenance must explicitly be
    {path,record,sha256} for the same protected operation.intent. Initial-source
    repairs require no such input. Publication-selected pointers are refused.
    Only transport/ref integrity is checked here; original Git/tree validation
    and a fresh authenticated Native canonical-ref observation remain required.
    """
    require(callable(verify_approved_input) and type(now) is int and now > 0,
            'foo_source_render_approved_reader')
    for value,pin,reason in ((approval,approval_sha256,'approval'),(owner,owner_sha256,'owner'),
            (profile,profile_sha256,'profile'),(metadata,metadata_sha256,'metadata'),
            (selected,selected_sha256,'selected'),(first_original,first_original_sha256,'first'),
            (candidate_record,candidate_record_sha256,'candidate'),(paths,paths_sha256,'paths')):
        _pinned(value,pin,'foo_source_render_'+reason+'_pin')
    approval,owner,profile,metadata,selected,first_original,candidate_record,paths = (
        deepcopy(value) for value in (approval,owner,profile,metadata,selected,first_original,candidate_record,paths))
    prior_maintenance = deepcopy(prior_maintenance)
    config = _owner(owner)
    require(set(profile) == {'schema','installation_sha256','release_sha256','socket','source_unit',
            'native_unit','native_gid',*_SOURCE_ROOTS}
            and profile['schema'] == 'uif.foo-normal-source-owner-profile/1'
            and profile['installation_sha256'] == config.installation_sha256
            and profile['release_sha256'] == config.release_sha256
            and type(profile['native_gid']) is int and profile['native_gid'] > 0
            and len({profile['source_unit'],profile['native_unit'],config.control_unit}) == 3,
            'foo_source_render_profile')
    from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
    for unit in (profile['source_unit'],profile['native_unit']):
        bind_control_systemd_identity(unit)  # Data validation only; do not invoke the reader.
    _path(profile['socket'])
    require(set(metadata) == {'schema','source_profile_sha256','owner_sha256',*_META_ROOTS}
            and metadata['schema'] == 'uif.foo-source-metadata/1'
            and metadata['source_profile_sha256'] == profile_sha256
            and metadata['owner_sha256'] == owner_sha256, 'foo_source_render_metadata')
    require(set(paths) == _PATHS, 'foo_source_render_paths')
    sites = {key:_path(value) for key,value in paths.items()}
    require(len(set(sites.values())) == len(sites), 'foo_source_render_sites')
    source_roots = [_path(profile[key]) for key in _SOURCE_ROOTS]
    metadata_roots = [_path(metadata[key]) for key in _META_ROOTS]
    roots = [*source_roots,*metadata_roots,sites['maintenance_journal']]
    require(all(not left.is_relative_to(right) and not right.is_relative_to(left)
                for index,left in enumerate(roots) for right in roots[index+1:]), 'foo_source_render_root_overlap')
    require(sites['selected'] == _path(profile['source_root'])/'UIF.json'
            and sites['first_original'] == _path(profile['publication_journal'])/'first-standing-source.original'
            and all(not sites[key].is_relative_to(root) for key in
                    ('approval','verify_enrollment','apply_enrollment') for root in roots),
            'foo_source_render_sites')
    authority = SourceAuthority('maldous/uif')
    previous_source = parse_standing_source(selected,'UIF',authority)
    require(set(first_original) == {'schema','installation_sha256','release_sha256','selection',
                'predecessor_sha256','source'}
            and first_original['schema'] == 'uif.foo-approved-first-standing-source/1',
            'foo_source_render_first_original')
    for key in ('installation_sha256','release_sha256','predecessor_sha256'):
        pinned_sha(first_original[key])
    first_selection = Selection(**first_original['selection'])
    first_pointer = dict(schema=INITIAL_SCHEMA,project='UIF',source=first_original['source'])
    first_source = parse_standing_source(first_pointer,'UIF',authority)
    require((first_selection.project,first_selection.installation,first_selection.source) ==
            ('UIF',first_original['installation_sha256'],digest(asdict(first_source))),
            'foo_source_render_first_lineage')
    if selected['schema'] == INITIAL_SCHEMA:
        require(selected == first_pointer and prior_maintenance is None, 'foo_source_render_initial_lineage')
    else:
        require(selected['schema'] == MAINTENANCE_SCHEMA and type(prior_maintenance) is dict
                and set(prior_maintenance) == {'path','record','sha256'}, 'foo_source_render_maintenance_lineage')
        prior = _pinned(prior_maintenance['record'],prior_maintenance['sha256'],
                        'foo_source_render_maintenance_intent_pin')
        require(set(prior) == {'record','previous_sha256'} and prior['record'] == selected
                and _path(prior_maintenance['path']) == sites['maintenance_journal']/(selected['operation']+'.intent'),
                'foo_source_render_maintenance_lineage')
        pinned_sha(prior['previous_sha256'])
    require(set(approval) == {'schema','project','installation_sha256','release_sha256','operation',
        'predecessor_sha256','source','bundle_sha256','valid_until','first_original_sha256'}
        and approval['schema'] == APPROVAL_SCHEMA
        and (approval['project'],approval['installation_sha256'],approval['release_sha256'])
            == ('UIF',config.installation_sha256,config.release_sha256)
        and approval['predecessor_sha256'] == selected_sha256
        and approval['first_original_sha256'] == first_original_sha256
        and type(approval['valid_until']) is int and approval['valid_until'] > now,
        'foo_source_render_approval')
    operation = pinned_sha(approval['operation'])
    pointer = dict(schema=MAINTENANCE_SCHEMA,project='UIF',source=approval['source'],operation=operation,
                   approval_sha256=approval_sha256,bundle_sha256=pinned_sha(approval['bundle_sha256']))
    source = parse_standing_source(pointer,'UIF',authority)
    require(source != previous_source, 'foo_source_render_same_source')
    require(set(candidate_record) == {'source','current_develop','bundle','bundle_sha256','project_root'}
            and candidate_record['source'] == asdict(source) and candidate_record['current_develop'] == source.base
            and candidate_record['bundle_sha256'] == approval['bundle_sha256']
            and _path(candidate_record['bundle']) == sites['bundle']
            and sites['candidate_record'] == _path(profile['source_root'])/_record_name(source)
            and sites['bundle'] == _path(profile['source_root'])/(approval['bundle_sha256']+'.bundle'),
            'foo_source_render_candidate_lineage')
    _path(candidate_record['project_root'])
    _bundle(bundle,source,approval['bundle_sha256'])
    base = dict(schema='uif.foo-source-maintenance-enrollment/1',profile_sha256=profile_sha256,
        installation_sha256=config.installation_sha256,release_sha256=config.release_sha256,
        project='UIF',repository=authority.repository,approval_path=paths['approval'],
        approval_sha256=approval_sha256,journal_root=paths['maintenance_journal'])
    documents = dict(approval=wire(approval),verify=wire(dict(base,action='verify')),
                     apply=wire(dict(base,action='apply')))
    request = dict(approval_sha256=approval_sha256,owner_sha256=owner_sha256,profile_sha256=profile_sha256,
        metadata_sha256=metadata_sha256,selected_sha256=selected_sha256,
        first_original_sha256=first_original_sha256,candidate_record_sha256=candidate_record_sha256,
        bundle_sha256=approval['bundle_sha256'],paths_sha256=paths_sha256,
        source_unit=profile['source_unit'],installation_sha256=config.installation_sha256,
        release_sha256=config.release_sha256,operation=operation,actions=['verify','apply'],
        verify_enrollment_sha256=sha256(documents['verify']).hexdigest(),
        apply_enrollment_sha256=sha256(documents['apply']).hexdigest())
    require(verify_approved_input(deepcopy(request),deepcopy(approval)) is True,
            'foo_source_render_independent_approval')
    require(documents['verify'] != documents['apply']
            and verify_approved_input(deepcopy(request),deepcopy(approval)) is True,
            'foo_source_render_independent_approval')
    return dict(documents=documents,sha256={key:sha256(raw).hexdigest() for key,raw in documents.items()},
        paths=dict(approval=paths['approval'],verify=paths['verify_enrollment'],apply=paths['apply_enrollment']))
