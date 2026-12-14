"""Offline profile projection from the pinned commissioned Foo installation.

Keep the ordinary publisher and trigger enrollments. Only the commissioned
selection tracks a held startup. No document here grants a claim or supplies
an Accounting observation, review, or release operation.
"""
from hashlib import sha256
import re

from uif.handoff_store import digest, require, wire
from uif.effect_authority import pinned_sha
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_artifacts import _binding, _path
from tools.delivery.render_foo_normal_control_site import render as control_site


def validate_source_profile(*, profile, metadata, prior_owner):
    """Mirror Source's pre-start profile and disjoint metadata root checks."""
    base = ('source_root','approval_root','publication_journal','refresh_journal')
    extra = ('approval_root','stage_approval_root','outbox','event_root')
    reason = 'foo_coupled_source_profile'
    require(type(profile) is dict and set(profile) == {'schema','installation_sha256',
            'release_sha256','socket','source_unit','native_unit','native_gid',*base}
            and profile['schema'] == 'uif.foo-normal-source-owner-profile/1'
            and type(prior_owner) is dict and all(profile[key] == pinned_sha(prior_owner.get(key))
                for key in ('installation_sha256','release_sha256'))
            and type(profile['native_gid']) is int and profile['native_gid'] > 0
            and all(type(profile[key]) is str and re.fullmatch(r'[A-Za-z0-9_.@-]+[.]service',profile[key])
                    for key in ('source_unit','native_unit'))
            and profile['source_unit'] != profile['native_unit']
            and type(metadata) is dict and set(metadata) == {'schema','owner_sha256','source_profile_sha256',*extra}
            and metadata['schema'] == 'uif.foo-source-metadata/1'
            and metadata['source_profile_sha256'] == digest(profile)
            and metadata['owner_sha256'] == digest(prior_owner), reason)
    require(_path(profile['socket']) not in {_path(prior_owner[key]['path'])
            for key in ('native_workspace_endpoint','publisher_endpoint','control_endpoint')}, reason)
    roots = [_path(profile[key]) for key in base] + [_path(metadata[key]) for key in extra]
    require(all(not a.is_relative_to(b) and not b.is_relative_to(a)
                for i,a in enumerate(roots) for b in roots[i+1:]), 'foo_coupled_source_profile_overlap')
    return True


def render_source_metadata(*, prior_owner, selected_owner, metadata, profile_sha256):
    """Rebind only measured Source metadata's owner pin to a v3 physical image.

    Pure canonical dictionaries and an independently retained Source-profile pin
    are inputs. No roots, profiles, grants or endpoints are created or changed.
    This does not enroll maintenance or attest process/custody readiness.
    """
    owner_roots = ('workspace_root', 'plan_heads', 'plan_records', 'stage_policies',
                   'admission_leaves', 'publisher_journal')
    endpoints = ('publisher_endpoint', 'control_endpoint', 'native_workspace_endpoint')
    prior_fields = {'schema', 'installation_sha256', 'release_sha256', 'control_unit',
                    *owner_roots, *endpoints}
    require(type(prior_owner) is dict and set(prior_owner) == prior_fields
            and prior_owner['schema'] == 'uif.foo-normal-owner-configuration/1'
            and type(selected_owner) is dict
            and set(selected_owner) == prior_fields | {'writer_barrier', 'physical_release_sha256'}
            and selected_owner['schema'] == 'uif.foo-normal-owner-configuration/3',
            'foo_coupled_source_metadata_owner_schema')
    pinned_sha(prior_owner['installation_sha256'])
    pinned_sha(prior_owner['release_sha256'])
    physical = pinned_sha(selected_owner['physical_release_sha256'])
    gate = selected_owner['writer_barrier']
    require(type(gate) is dict and set(gate) == {'directory', 'device', 'inode', 'operation_sha256'}
            and type(gate['device']) is type(gate['inode']) is int
            and gate['device'] > 0 and gate['inode'] > 0
            and physical != prior_owner['release_sha256'], 'foo_coupled_source_metadata_barrier')
    pinned_sha(gate['operation_sha256'])
    require(digest(selected_owner) == digest(dict(prior_owner,
                schema='uif.foo-normal-owner-configuration/3', writer_barrier=gate,
                physical_release_sha256=physical)), 'foo_coupled_source_metadata_owner_changed')
    metadata_roots = ('approval_root', 'stage_approval_root', 'outbox', 'event_root')
    require(type(metadata) is dict and set(metadata) == {'schema', 'source_profile_sha256',
                'owner_sha256', *metadata_roots}
            and metadata['schema'] == 'uif.foo-source-metadata/1'
            and metadata['owner_sha256'] == digest(prior_owner)
            and metadata['source_profile_sha256'] == pinned_sha(profile_sha256),
            'foo_coupled_source_metadata_pin')
    # These are declared paths, never resolved, opened or tested on the host.
    # _path rejects aliases, dot segments, relative names and the root directory.
    roots = [_path(prior_owner[key]) for key in owner_roots]
    roots += [_path(gate['directory'])]
    roots += [_path(metadata[key]) for key in metadata_roots]
    require(all(not left.is_relative_to(right) and not right.is_relative_to(left)
                for index,left in enumerate(roots) for right in roots[index+1:]),
            'foo_coupled_source_metadata_roots')
    values = []
    for key in endpoints:
        value = prior_owner[key]
        require(type(value) is dict and set(value) == {'path', 'uid'}
                and type(value['uid']) is int and value['uid'] >= 0,
                'foo_coupled_source_metadata_endpoint')
        _path(value['path'])
        values.append(value)
    require(len({value['path'] for value in values}) == len(values)
            and len({value['uid'] for value in values}) == len(values)
            and prior_owner['publisher_endpoint']['uid'] == 0
            and type(prior_owner['control_unit']) is str
            and re.fullmatch(r'[A-Za-z0-9_.@-]+[.]service', prior_owner['control_unit']),
            'foo_coupled_source_metadata_endpoint')
    return wire(dict(metadata, owner_sha256=digest(selected_owner)))


def render_profiles(*, intent, direction, prior_owner, selected_owner, owner_path,
                    selector, launcher, previous_launcher, probe, probe_path, registration,
                    installer, previous_control, previous_control_owner, retained_source_records):
    """Use only owner-measured predecessor inputs and an approved directional launcher."""
    require(type(intent) is HeldOverlayIntent and direction in ('forward', 'inverse'),
            'foo_coupled_profile_scope')
    owner_path, probe_path, previous_control_owner, retained_source_records = (
        _path(str(p)) for p in (owner_path, probe_path, previous_control_owner, retained_source_records))
    release = intent.successor_release_sha256 if direction == 'forward' else intent.inverse_release
    _binding(wire(selected_owner), intent, release, wire(prior_owner))
    require(selected_owner['schema'] == 'uif.foo-normal-owner-configuration/3'
            and type(launcher) is bytes and type(previous_launcher) is bytes
            and launcher and previous_launcher and launcher != previous_launcher
            and selector['schema'] == 'uif.stokowski-commissioned-normal/1'
            and selector['mode'] == 'normal'
            and selector['launcher_sha256'] == sha256(previous_launcher).hexdigest()
            and selector['release_sha256'] == intent.predecessor_release_sha256,
            'foo_coupled_profile_selection')
    require(registration['schema'] == 'uif.foo-independent-probe-readers/1'
            and registration['owner_sha256'] == digest(prior_owner)
            and probe['schema'] == 'uif.foo-independent-probe-site/1'
            and probe['callback_enrollment_sha256'] == digest(registration)
            and installer['schema'] == 'uif.foo-install-site/1'
            and installer['installation_sha256'] == intent.installation_sha256
            and installer['release_sha256'] == prior_owner['release_sha256']
            and installer['probe_profile_sha256'] == digest(probe)
            and installer['destination'] == probe['destination']
            and installer['native_unit'] == selector['unit'] == probe['destination']['unit']
            and probe['destination']['entry_path'] == str(_path(selector['stage']) / 'launch.py')
            and all(probe[key] == installer[key] for key in (
                'publisher_enrollment_sha256', 'install_enrollment_sha256', 'probe_enrollment_sha256',
                'input_root', 'install_root')), 'foo_coupled_profile_chain')
    modes = [mode for mode in (True, False) if previous_control == control_site(
        configuration_path=previous_control_owner, configuration_sha256=digest(prior_owner),
        retained_source_records=retained_source_records, publication_only=mode)]
    require(len(modes) == 1, 'foo_coupled_profile_control')
    control = control_site(configuration_path=owner_path, configuration_sha256=digest(selected_owner),
        retained_source_records=retained_source_records, publication_only=modes[0])
    callbacks = dict(registration, owner=str(owner_path), owner_sha256=digest(selected_owner))
    probe_image = dict(probe, callback_enrollment_sha256=digest(callbacks))
    installer_image = dict(installer, probe_profile_path=str(probe_path),
                           probe_profile_sha256=digest(probe_image))
    return dict(control=control, registration=wire(callbacks), probe=wire(probe_image),
                installer=wire(installer_image), selector=wire(dict(selector, release_sha256=release,
                launcher_sha256=sha256(launcher).hexdigest())))
