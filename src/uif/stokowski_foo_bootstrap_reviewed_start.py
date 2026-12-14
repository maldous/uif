"""Join a cold Native handshake to the reviewed bootstrap installer action.

The handshake happens inside service start. Its authorization is the original
start action and selected deployment. The later started receipt cannot yet
exist and cannot be used to authorize its own creation.
"""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_cutover import HeldOverlayIntent
from .stokowski_foo_held_transport import HeldReadBinding
from .stokowski_foo_isolation_artifacts import _path


def bind_foo_bootstrap_reviewed_start(*, intent, manifest_sha256, operation_directory,
                                      switch_path, switch_sha256, effective_plan_sha256,
                                      verify_installer_exclusion):
    """Supply the exact seven-argument callback consumed by paired startup."""
    require(type(intent) is HeldOverlayIntent and isinstance(operation_directory, Path)
            and operation_directory.is_absolute() and '..' not in operation_directory.parts
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256
            and callable(verify_installer_exclusion), 'foo_bootstrap_reviewed_start_binding')
    manifest = pinned_sha(manifest_sha256)
    intent_pin = digest(asdict(intent))
    switch = protected_record(switch_path)
    require(digest(switch) == pinned_sha(switch_sha256)
            and switch['schema'] == 'uif.foo-isolation-switch-owner/1'
            and switch['manifest_sha256'] == manifest and switch['intent_sha256'] == intent_pin
            and switch['installation_sha256'] == intent.installation_sha256
            and switch['operation_sha256'] == intent.operation_sha256
            and switch['effective_plan_sha256'] == pinned_sha(effective_plan_sha256),
            'foo_bootstrap_reviewed_start_switch')
    start = switch['native_start']
    site_path = _path(start['path'])
    site = protected_record(site_path)
    require(digest(site) == pinned_sha(start['sha256'])
            and site['schema'] == 'uif.foo-isolation-native-start/1'
            and all(site[k] == switch[k] for k in ('operation_sha256', 'installation_sha256',
                    'intent_sha256', 'manifest_sha256', 'original_sha256'))
            and len(site['projects']) == 6 and 'UIF' in site['projects']
            and site['projects'] == sorted(set(site['projects'])), 'foo_bootstrap_reviewed_start_profile')

    def check(actual, manifest_pin, direction, binding_pin, checkpoint_pin, pair, projects):
        require(actual == intent and manifest_pin == manifest and direction in ('forward', 'rollback')
                and projects == tuple(site['projects']) and type(pair) is tuple and len(pair) == 2
                and verify_installer_exclusion() is True, 'foo_bootstrap_reviewed_start_scope')
        layout = site['directions'][direction]
        location = layout['destination']
        folder = operation_directory.parent.parent / operation_directory.name / (
            'forward' if direction == 'forward' else 'inverse')
        reader = HeldReadBinding(path=folder/'readers/native.json', sha256=pinned_sha(binding_pin),
                                 verify_exclusion=verify_installer_exclusion)
        release = intent.successor_release_sha256 if direction == 'forward' else intent.inverse_release

        def sample():
            native, probe, installer = reader.current(2)
            require(pair == (installer, native) and reader.units[2] == switch['observer_unit']
                    and reader.units[0] == site['native_unit'] and reader.row['destination'] == location
                    and reader.row['isolated_direction'] == direction
                    and reader.row['operation_sha256'] == intent.operation_sha256
                    and reader.row['installation_sha256'] == intent.installation_sha256
                    and reader.row['release_sha256'] == release
                    and reader.row['continuation_sha256'] == pinned_sha(checkpoint_pin)
                    and digest(protected_record(folder/'checkpoint.json')) == checkpoint_pin,
                    'foo_bootstrap_reviewed_start_identity')
            original = protected_record(operation_directory/'intent.json')
            require(digest(original) == switch['original_sha256']
                    and original['operation'] == operation_directory.name
                    and original['held_intent_sha256'] == intent_pin and original['manifest'] == manifest
                    and original['isolated_readers'][direction] == dict(
                        binding_sha256=binding_pin, checkpoint_sha256=checkpoint_pin),
                    'foo_bootstrap_reviewed_start_original')
            selection = protected_record(reader.destination.selection_path)
            require(digest(selection) == reader.row['selection_sha256']
                    and selection['unit'] == site['native_unit'] and selection['release_sha256'] == release
                    and selection['launcher_sha256'] == layout['launcher_sha256'],
                    'foo_bootstrap_reviewed_start_selection')
            marker = protected_record(operation_directory/('held-switch-'+direction+'.json'))
            prior = marker['predecessor_invocation']
            require(prior != native.invocation and native.invocation != intent.predecessor_invocation
                    and (prior == intent.predecessor_invocation) == (direction == 'forward')
                    and marker == dict(schema='uif.foo-isolation-switch/1', direction=direction,
                        operation_sha256=intent.operation_sha256, original_sha256=digest(original),
                        intent_sha256=intent_pin, manifest_sha256=manifest, predecessor_invocation=prior,
                        stop_entry_sha256=pinned_sha(marker['stop_entry_sha256']),
                        stop_receipt_sha256=pinned_sha(marker['stop_receipt_sha256']),
                        binding_sha256=binding_pin, checkpoint_sha256=checkpoint_pin,
                        selection_sha256=digest(selection), release_sha256=release),
                    'foo_bootstrap_reviewed_start_marker')
            action = protected_record(operation_directory/('native-start-'+direction+'.json'))
            old = action['previous_pid']
            require(type(old) is int and old > 0 and old != native.pid
                    and action == dict(schema='uif.foo-isolation-native-start-action/1',
                        operation_sha256=intent.operation_sha256, direction=direction,
                        entry_sha256=digest(marker), enrollment_sha256=start['sha256'],
                        stop_entry_sha256=marker['stop_entry_sha256'],
                        stop_receipt_sha256=marker['stop_receipt_sha256'], unit=site['native_unit'],
                        previous_pid=old, previous_invocation=prior, launcher_sha256=layout['launcher_sha256'])
                    and protected_record(switch_path) == switch and protected_record(site_path) == site
                    and verify_installer_exclusion() is True, 'foo_bootstrap_reviewed_start_action')
            return native, probe, installer, digest(action)

        require(sample() == sample(), 'foo_bootstrap_reviewed_start_changed')
        return True

    return check
