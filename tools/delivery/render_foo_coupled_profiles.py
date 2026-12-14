"""Offline profile projection from the pinned commissioned Foo installation.

Keep the ordinary publisher and trigger enrollments. Only the commissioned
selection tracks a held startup. No document here grants a claim or supplies
an Accounting observation, review, or release operation.
"""
from hashlib import sha256

from uif.handoff_store import digest, require, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_artifacts import _binding, _path
from tools.delivery.render_foo_normal_control_site import render as control_site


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
