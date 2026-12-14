"""Installed installer entry point; --check performs configuration reads only."""
import argparse
import asyncio
import json
from pathlib import Path
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from uif.stokowski_foo_install_site import bind_foo_install_site
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration


def bind_bootstrap_owner(*, reservation_path, reservation_sha256, stop_enrollment_path=None,
                         stop_enrollment_sha256=None, **bindings):
    """Use the reviewed direct bootstrap measurement for this operation only."""
    from uif.handoff_store import require
    from uif.stokowski_foo_bootstrap_inventory import bootstrap_reservation_ports
    require(not {'authority', 'stop', 'observe_stop', 'controller'} & bindings.keys(),
            'foo_install_bootstrap_override')
    if bindings.get('resume_recovery_original_sha256') is None:
        from uif.effect_authority import pinned_sha
        from uif.stokowski_cloudflare.remote_authority import protected_record
        from uif.handoff_store import digest
        from uif.stokowski_foo_coupled_isolation import bind_installer_reservations
        from uif.stokowski_foo_isolation_stop_owner import bind_foo_isolation_stop_owner
        require(stop_enrollment_path is not None, 'foo_install_bootstrap_stop')
        profile = protected_record(stop_enrollment_path)
        require(digest(profile) == pinned_sha(stop_enrollment_sha256)
                and set(profile['directions']) == {'forward', 'rollback'}
                and profile['native_unit'] == bindings['forward_owners'].binding.units[0]
                    == bindings['rollback_owners'].binding.units[0]
                and tuple(profile['projects']) == bindings['projects'], 'foo_install_bootstrap_stop')
    else:
        require(stop_enrollment_path is stop_enrollment_sha256 is None, 'foo_install_bootstrap_stop')
    intent = bindings['intent']
    ports = bootstrap_reservation_ports(enrollment_path=reservation_path,
        enrollment_sha256=reservation_sha256, installation_sha256=intent.installation_sha256,
        operation_sha256=intent.operation_sha256,
        verify_installer_exclusion=bindings['verify_installer_exclusion'])
    if stop_enrollment_path is not None:
        reservations = bind_installer_reservations(installation_sha256=intent.installation_sha256,
            verify_installer_exclusion=bindings['verify_installer_exclusion'], **ports)
        controller = bind_foo_isolation_stop_owner(enrollment_path=stop_enrollment_path,
            enrollment_sha256=stop_enrollment_sha256, read_reservations=reservations,
            barrier=bindings['forward_owners'].binding.barrier, **{name: bindings[name] for name in (
                'intent', 'manifest_sha256', 'operation_directory', 'verify_installer_exclusion',
                'verify_persistent_exclusion', 'observe_start')})
        bindings.update(stop=controller.stop, observe_stop=controller.observe_stop)
    return bind_coupled_owner(authority=ports, **bindings)


def bind_coupled_owner(*, manifest_path, review_path, review_sha256, installer_enrollment_sha256,
                       installer_enrollment_path, effective_plan_path, effective_plan_sha256,
                       authority, resume_recovery_original_sha256=None, **bindings):
    """Commission directly from protected installer pins, outside the delivery inbox.

    A lost Control reply uses a separate recovery-only binding. Its constructor
    must not reconstruct an all-paused state after a successful UIF resume.
    """
    from uif.handoff_store import require
    from uif.stokowski_foo_coupled_isolation import (
        bind_coupled_isolation, bind_coupled_isolation_resume, bind_installer_reservations,
    )
    from uif.stokowski_foo_isolation_artifacts import bind_foo_isolation_artifacts
    from uif.stokowski_foo_isolation_review import bind_foo_isolation_review
    from uif.stokowski_foo_isolation_effective import bind_foo_isolation_effective_observer

    from uif.stokowski_foo_held_installer import SuccessorControl
    require(type(bindings.get('successor_control')) is SuccessorControl,
            'foo_install_isolation_control')
    require(len({Path(path) for path in (manifest_path, review_path, installer_enrollment_path,
                                      effective_plan_path)}) == 4
            and not {'verify_enrolled_review', 'observe_effective', 'artifacts',
                     'read_reservations', 'expected_original_sha256'} & bindings.keys(),
            'foo_install_isolation_enrollment')
    artifacts = bind_foo_isolation_artifacts(manifest_path=manifest_path,
        manifest_sha256=bindings['manifest_sha256'], review_path=review_path, review_sha256=review_sha256,
        installer_enrollment_sha256=installer_enrollment_sha256,
        verify_enrolled_review=bind_foo_isolation_review(enrollment_path=installer_enrollment_path,
            enrollment_sha256=installer_enrollment_sha256),
        observe_effective=bind_foo_isolation_effective_observer(plan_path=effective_plan_path,
            plan_sha256=effective_plan_sha256))
    reservations = bind_installer_reservations(
        installation_sha256=bindings['intent'].installation_sha256,
        verify_installer_exclusion=bindings['verify_installer_exclusion'], **authority)
    if resume_recovery_original_sha256 is not None:
        return bind_coupled_isolation_resume(artifacts=artifacts, read_reservations=reservations,
            expected_original_sha256=resume_recovery_original_sha256, **bindings)
    return bind_coupled_isolation(artifacts=artifacts, read_reservations=reservations, **bindings)


def serve_coupled_owner(*, site_paths, handoff, owners, intent, manifest_sha256, peer_gid,
                        read_successor, verify_writer_scope, startup_server=None, control_directory=None):
    """Keep observations in the installer MainPID, including after the switch.

    Cold-start service exists only for the entered switch. The transaction's
    startup callback itself refuses calls after that action exits.
    """
    from uif.handoff_store import require
    from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
    from uif.stokowski_foo_held_startup import _binding
    from uif.stokowski_foo_isolation_site import bind_installer_observers, serve_installer_observations

    record, _ = _binding(owners.checkpoint_path, owners.checkpoint_sha256)
    require(record['operation_sha256'] == intent.operation_sha256
            and record['installer_unit'] == owners.binding.units[2]
            and record['native_unit'] == owners.binding.units[0]
            and record['native_uid'] == owners.binding.uids[0], 'foo_install_isolation_checkpoint')
    handlers = bind_installer_observers(site_paths=site_paths, handoff=handoff,
        binding=owners.binding, intent=intent, manifest_sha256=manifest_sha256,
        read_successor=read_successor, read_custody=owners.read_custody,
        verify_writer_scope=verify_writer_scope)
    startup = None if startup_server is None else (
        OwnerEndpoint(Path(record['socket']), 0), startup_server)
    return serve_installer_observations(handlers=handlers, peer_gid=peer_gid, startup=startup,
                                       control_directory=control_directory)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('configuration', 'profile'):
        parser.add_argument('--' + name, type=Path, required=True)
        parser.add_argument('--' + name + '-sha256', required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    config = read_foo_normal_owner_configuration(args.configuration, args.configuration_sha256)
    site = bind_foo_install_site(config=config, profile_path=args.profile,
        profile_sha256=args.profile_sha256, check_only=args.check)
    if args.check:
        print(json.dumps({'status': 'installer-configured', 'effects': False}))
        return

    async def run():
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await site.run(stop)

    asyncio.run(run())


if __name__ == '__main__':
    main()
