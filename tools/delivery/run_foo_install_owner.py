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


def _forward_source_enrollment(manifest_path, manifest_sha256, intent, folder):
    """Use the exact staged Source artifacts while the predecessor is selected."""
    from uif.handoff_store import decode, require
    from uif.stokowski_foo_isolation_artifacts import LIMIT, _read, _path
    manifest = decode(_read(manifest_path,manifest_sha256),limit=LIMIT)
    require(manifest['installation_sha256'] == intent.installation_sha256
            and manifest['operation_sha256'] == intent.operation_sha256
            and manifest['directions']['forward']['release_sha256'] == intent.successor_release_sha256
            and folder.name == 'forward', 'foo_install_source_scope')
    result = dict(intent=intent)
    for name, role, leaf in (('metadata','source','source-metadata.json'), ('owner','shared','normal-owner.json')):
        member = manifest['members'][str(folder/leaf)]
        image = member['forward']
        item = image['artifact']
        path = _path(item['path'])
        require(member['role'] == role and path.is_relative_to(Path(manifest_path).parent),
                'foo_install_source_artifact')
        _read(path,item['sha256'],image['custody'])
        result[name+'_path'] = path
        result[name+'_sha256'] = item['sha256']
    return result


def _bind_inventory_roots(reservation_path, reservation_sha256, intent, verify):
    """Share the protected predecessor enrollment with the successor journal reader."""
    from uif.effect_authority import pinned_sha
    from uif.handoff_store import digest, require
    from uif.stokowski_cloudflare.remote_authority import protected_record

    def read():
        require(verify() is True, 'foo_install_bootstrap_exclusion')
        selected = protected_record(reservation_path)
        require(digest(selected) == pinned_sha(reservation_sha256)
                and selected['schema'] == 'uif.foo-bootstrap-reservations/1',
                'foo_install_bootstrap_reservations')
        ref = selected['inventory']
        path = Path(ref['path'])
        require(path.parent == Path(reservation_path).parent and path.is_absolute()
                and path != Path(reservation_path) and '..' not in path.parts,
                'foo_install_bootstrap_inventory')
        record = protected_record(path)
        require(digest(record) == pinned_sha(ref['sha256'])
                and record['schema'] == 'uif.foo-bootstrap-inventory/1'
                and record['installation_sha256'] == selected['installation_sha256'] == intent.installation_sha256
                and record['operation_sha256'] == selected['operation_sha256'] == intent.operation_sha256
                and verify() is True, 'foo_install_bootstrap_inventory')
        return {name: Path(value) for name,value in record['roots'].items()}, Path(record['workspace_root'])
    return read


def bind_bootstrap_owner(*, reservation_path, reservation_sha256, stop_enrollment_path=None,
                         stop_enrollment_sha256=None, switch_enrollment_path=None,
                         switch_enrollment_sha256=None, lifetime=None, **bindings):
    """Use the reviewed direct bootstrap measurement for this operation only."""
    from uif.handoff_store import require
    from uif.stokowski_foo_bootstrap_inventory import bootstrap_reservation_ports
    require(not {'authority', 'stop', 'observe_stop', 'controller', 'bootstrap',
                 'switch', 'restore', 'observe_start'} & bindings.keys(),
            'foo_install_bootstrap_override')
    if bindings.get('resume_recovery_original_sha256') is None:
        from uif.effect_authority import pinned_sha
        from uif.stokowski_cloudflare.remote_authority import protected_record
        from uif.handoff_store import digest
        require(stop_enrollment_path is not None, 'foo_install_bootstrap_stop')
        profile = protected_record(stop_enrollment_path)
        require(digest(profile) == pinned_sha(stop_enrollment_sha256)
                and set(profile['directions']) == {'forward', 'rollback'}
                and profile['native_unit'] == bindings['forward_owners'].binding.units[0]
                    == bindings['rollback_owners'].binding.units[0]
                and tuple(profile['projects']) == bindings['projects'], 'foo_install_bootstrap_stop')
        require(switch_enrollment_path is not None and lifetime is not None
                and pinned_sha(switch_enrollment_sha256), 'foo_install_bootstrap_switch')
    else:
        require(stop_enrollment_path is stop_enrollment_sha256 is switch_enrollment_path
                is switch_enrollment_sha256 is lifetime is None, 'foo_install_bootstrap_stop')
    intent = bindings['intent']
    ports = bootstrap_reservation_ports(enrollment_path=reservation_path,
        enrollment_sha256=reservation_sha256, installation_sha256=intent.installation_sha256,
        operation_sha256=intent.operation_sha256,
        verify_installer_exclusion=bindings['verify_installer_exclusion'])
    if 'successor_enrollment' in bindings:
        supplied = bindings['successor_enrollment']
        require(type(supplied) is dict and not {'roots','workspace_root','read_inventory_roots'} & supplied.keys(),
                'foo_install_bootstrap_override')
        inventory = _bind_inventory_roots(reservation_path, reservation_sha256, intent,
                                         bindings['verify_installer_exclusion'])
        require(not {'read_authenticated_roots', 'read_authenticated_successors',
                     'declarations'} & supplied.keys(), 'foo_install_bootstrap_override')
        bindings['successor_enrollment'] = dict(supplied, read_inventory_roots=inventory)
    if stop_enrollment_path is not None:
        bindings['bootstrap'] = dict(enrollment_path=switch_enrollment_path,
            enrollment_sha256=switch_enrollment_sha256, stop_enrollment_path=stop_enrollment_path,
            stop_enrollment_sha256=stop_enrollment_sha256, lifetime=lifetime)
    return bind_coupled_owner(authority=ports, **bindings)


def bind_coupled_owner(*, manifest_path, review_path, review_sha256, installer_enrollment_sha256,
                       installer_enrollment_path, effective_plan_path, effective_plan_sha256,
                       authority, resume_recovery_original_sha256=None, bootstrap=None, **bindings):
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
    require(('successor_enrollment' in bindings and 'successor_control' not in bindings
             and type(bindings['successor_enrollment']) is dict)
            or ('successor_enrollment' not in bindings and type(bindings.get('successor_control')) is SuccessorControl),
            'foo_install_isolation_control')
    require(len({Path(path) for path in (manifest_path, review_path, installer_enrollment_path,
                                      effective_plan_path)}) == 4
            and not {'verify_enrolled_review', 'observe_effective', 'artifacts',
                     'read_reservations', 'expected_original_sha256'} & bindings.keys(),
            'foo_install_isolation_enrollment')
    reservations = bind_installer_reservations(
        installation_sha256=bindings['intent'].installation_sha256,
        verify_installer_exclusion=bindings['verify_installer_exclusion'], **authority)
    if 'successor_enrollment' in bindings:
        from uif.stokowski_foo_held_authority_readback import bind_foo_held_authority_readback
        read_authority = bind_foo_held_authority_readback(enrollment_path=authority['authority_path'],
            enrollment_sha256=authority['authority_sha256'], observe_authority=authority['observe_authority'],
            installation_sha256=bindings['intent'].installation_sha256,
            verify_installer_exclusion=bindings['verify_installer_exclusion'])
        from uif.stokowski_foo_isolation_control import bind_foo_successor_control
        scope = dict(bindings.pop('successor_enrollment'))
        if 'control_material_path' in scope:
            from uif.stokowski_foo_successor_declarations import bind_foo_successor_declarations
            from uif.stokowski_foo_held_authority_readback import bind_foo_successor_claims
            from uif.stokowski_foo_writable_policy import _PROJECT, _REPOSITORY
            require(not {'read_authenticated_roots', 'read_authenticated_successors',
                         'declarations'} & scope.keys(), 'foo_install_bootstrap_override')
            retained = tuple((row.fence_sha256, row.claim_sha256) for row in reservations())
            require(retained == read_authority(), 'foo_install_bootstrap_claims_changed')
            claims = bind_foo_successor_claims(enrollment_path=authority['authority_path'],
                enrollment_sha256=authority['authority_sha256'], observe_authority=authority['observe_authority'],
                installation_sha256=bindings['intent'].installation_sha256,
                verify_installer_exclusion=bindings['verify_installer_exclusion'],
                original_claims=retained, project_id=_PROJECT, repository_id=_REPOSITORY)
            from uif.stokowski_foo_successor_baseline import bind_successor_baseline
            from uif.stokowski_foo_held_authority_readback import bind_foo_released_successor_claims
            from uif.stokowski_foo_bootstrap_inventory import _root
            import os
            require({'baseline_path','baseline_sha256'} <= scope.keys(), 'foo_install_successor_baseline')
            roots, workspace = scope['read_inventory_roots']()
            baseline = bind_successor_baseline(path=scope.pop('baseline_path'),
                sha256=scope.pop('baseline_sha256'), roots=roots, workspace_root=workspace, intent=bindings['intent'])
            first = baseline()

            def new_admissions():
                require(bindings['verify_installer_exclusion']() is True and baseline() == first
                        and scope['read_inventory_roots']() == (roots,workspace), 'foo_install_successor_baseline')
                with _root(roots['admissions']) as (fd, _):
                    return tuple(sorted(name[:-5] for name in os.listdir(fd)
                        if name.endswith('.json') and name[:-5] not in first.original_admission_issue_ids))

            closed = bind_foo_released_successor_claims(enrollment_path=authority['authority_path'],
                enrollment_sha256=authority['authority_sha256'], observe_authority=authority['observe_authority'],
                installation_sha256=bindings['intent'].installation_sha256,
                verify_installer_exclusion=bindings['verify_installer_exclusion'],
                original_claims=retained, project_id=_PROJECT, repository_id=_REPOSITORY, read_issue_ids=new_admissions)
            scope['declarations'] = bind_foo_successor_declarations(
                read_baseline=baseline, read_closed_claims=closed,
                read_exact_claims=claims, read_inventory_roots=scope['read_inventory_roots'],
                source_enrollment=_forward_source_enrollment(manifest_path,bindings['manifest_sha256'],
                    bindings['intent'],scope['folder']),
                control_material_path=scope.pop('control_material_path'),
                control_material_sha256=scope.pop('control_material_sha256'),
                installation_sha256=bindings['intent'].installation_sha256,
                verify_owner_exclusion=bindings['verify_installer_exclusion'])
        bindings['successor_control'] = bind_foo_successor_control(**scope,
            read_original_reservations=reservations, read_authority=read_authority,
            binding=bindings['forward_owners'].binding, **{name: bindings[name] for name in (
                'intent','manifest_sha256','operation_directory','projects','verify_installer_exclusion')})
    require(type(bindings.get('successor_control')) is SuccessorControl,
            'foo_install_isolation_control')
    supplement = {}
    if 'repair_enrollment' in bindings:
        from tools.delivery.repair_foo_partial_start import bind_owner_repair
        require(bootstrap is not None and resume_recovery_original_sha256 is None,
                'foo_install_bootstrap_repair')
        options = bindings.pop('repair_enrollment')
        require(type(options) is dict and set(options)=={'folder','approval_sha256','terminal_sha256'},
                'foo_install_bootstrap_repair')
        cold = bindings.pop('cold_recovery',None)
        if cold is not None:
            from tools.delivery.recover_foo_cold import ColdRecovery
            require(type(cold) is ColdRecovery and cold.directory == bindings['operation_directory'],
                    'foo_install_cold_recovery')
            from uif.stokowski_foo_isolation_service_owner import read_service_group
            options=dict(options,cold_probe=cold.probe,service_group=read_service_group)
        supplement['repair'] = bind_owner_repair(**options,
            operation_directory=bindings['operation_directory'],manifest_path=manifest_path,
            manifest_sha256=bindings['manifest_sha256'],verify_exclusion=bindings['verify_installer_exclusion'])
        if cold is not None:
            supplement['repair']=cold.bind(supplement['repair'])
    require('repair' not in bindings and 'cold_recovery' not in bindings,'foo_install_bootstrap_override')
    artifacts = bind_foo_isolation_artifacts(manifest_path=manifest_path, **supplement,
        manifest_sha256=bindings['manifest_sha256'], review_path=review_path, review_sha256=review_sha256,
        installer_enrollment_sha256=installer_enrollment_sha256,
        verify_enrolled_review=bind_foo_isolation_review(enrollment_path=installer_enrollment_path,
            enrollment_sha256=installer_enrollment_sha256),
        observe_effective=bind_foo_isolation_effective_observer(plan_path=effective_plan_path,
            plan_sha256=effective_plan_sha256, **supplement))
    if resume_recovery_original_sha256 is not None:
        return bind_coupled_isolation_resume(artifacts=artifacts, read_reservations=reservations,
            expected_original_sha256=resume_recovery_original_sha256, **bindings)
    if bootstrap is not None:
        from uif.stokowski_foo_isolation_switch import bind_foo_isolation_switch
        require(not {'switch', 'restore', 'stop', 'observe_stop', 'observe_start'} & bindings.keys(),
                'foo_install_bootstrap_override')
        bindings.update(bind_foo_isolation_switch(**bootstrap, **supplement, artifacts=artifacts,
            read_reservations=reservations, manifest_path=manifest_path, effective_plan_path=effective_plan_path,
            effective_plan_sha256=effective_plan_sha256, serve_coupled_owner=serve_coupled_owner,
            **{name: bindings[name] for name in ('intent', 'manifest_sha256', 'operation_directory',
                'forward_owners', 'rollback_owners', 'verify_installer_exclusion',
                'verify_persistent_exclusion', 'successor_control', 'projects')}))
    return bind_coupled_isolation(artifacts=artifacts, read_reservations=reservations, **supplement, **bindings)


def serve_coupled_owner(*, site_paths, handoff, owners, intent, manifest_sha256, peer_gid,
                        read_successor, verify_writer_scope, startup_server=None, control_directory=None, read_resume=None):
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
        verify_writer_scope=verify_writer_scope, read_resume=read_resume)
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
