"""Render coupled installer inputs from reviewed bindings and live observations.

No service operations or file creation. The caller holds exclusion, repeats
the observations, and installs the canonical bytes in private owner custody.
"""
from dataclasses import asdict
from pathlib import Path

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require, wire
from uif.stokowski_foo_isolation_artifacts import _path
from uif.stokowski_foo_isolation_effective import _plan
from uif.stokowski_foo_isolation_issuer import _original
from uif.stokowski_foo_isolation_service_owner import _ROLES, ServiceState
from uif.stokowski_foo_isolation_site import role_enrollment
from uif.stokowski_foo_isolation_switch import _units


def _roots(values):
    require(type(values) is tuple and values and len(values) == len(set(values))
            and all(isinstance(v,Path) and v.anchor == '/' and _path(str(v)) == v for v in values),
            'foo_switch_render_roots')
    return [str(v) for v in values]


def _services(scope, units, observations, start_order, feed_slice):
    """Pin the expected start group separately from the failed feed's empty live group."""
    require(type(start_order) is tuple and len(start_order) == len(_ROLES)
            and set(start_order) == set(_ROLES) and start_order[:2] == ('accounting','feed')
            and start_order.index('probe') < start_order.index('installer')
            and set(observations) == set(_ROLES) | {'native'}, 'foo_switch_render_services')
    roles = {}
    for role in (*_ROLES,'native'):
        unit = units[role]
        sockets = [x['unit'] for x in unit['socket_units']]
        rows = observations[role]
        require(type(rows) is tuple and all(type(s) is ServiceState and s.invocation
                and s.job in ('','0') for s in rows)
                and [s.unit for s in rows] == [unit['unit'],*sockets]
                and all(s.active == 'active' and s.sub in ('listening','running') and s.pid == 0
                        and not s.processes for s in rows[1:]), 'foo_switch_render_observation')
        state = rows[0]
        group = state.group
        if role == 'feed' and state.active == 'failed':
            require(state.sub == 'failed' and not state.pid and not state.processes
                    and scope['native_unit'] in state.part_of and feed_slice == 'system.slice'
                    and group in ('','/system.slice/'+state.unit), 'foo_switch_render_feed')
            group = '/system.slice/'+state.unit
        else:
            require(state.active == 'active' and state.sub == 'running' and state.pid > 0
                    and state.processes == (state.pid,) and group and _path(group).name == state.unit,
                    'foo_switch_render_process')
        if role != 'native':
            roles[role] = dict(unit=state.unit,invocation=state.invocation,
                               control_group=group,socket_units=sockets)
    require(len({rows[0].invocation for rows in observations.values()}) == len(observations),
            'foo_switch_render_identity')
    return dict(scope,schema='uif.foo-isolation-service-group/1',roles=roles,start_order=list(start_order))


def render_bootstrap_switch(*, intent, manifest_sha256, original, original_sha256, operation_directory,
        effective_plan, effective_plan_sha256, forward_owners, rollback_owners, projects, observations,
        start_order, feed_slice, control_sites, control_path, control_custody, peer_gid, profile_directory,
        target_roots, artifact_roots):
    """Return five create-only inputs, not an operation original or a stop permit."""
    manifest = pinned_sha(manifest_sha256)
    plan = _plan(wire(effective_plan))
    require(digest(plan) == pinned_sha(effective_plan_sha256)
            and plan['installation_sha256'] == intent.installation_sha256
            and plan['manifest_sha256'] == manifest and len(projects) == 6
            and digest(original) == pinned_sha(original_sha256)
            and type(peer_gid) is int and peer_gid > 0, 'foo_switch_render_scope')
    proposed = _original(intent=intent, manifest_sha256=manifest, operation_directory=operation_directory,
        forward_owners=forward_owners, rollback_owners=rollback_owners, projects=projects,
        successor_control_sha256=pinned_sha(original['successor_control_sha256']))
    require(original == dict(proposed,project_inventory_sha256=pinned_sha(original['project_inventory_sha256'])),
            'foo_switch_render_original')
    owners = dict(forward=forward_owners,rollback=rollback_owners)
    native, _, observer = forward_owners.binding.units
    scope = dict(installation_sha256=intent.installation_sha256,operation_sha256=intent.operation_sha256,
                 intent_sha256=digest(asdict(intent)),manifest_sha256=manifest,native_unit=native)
    prior = plan['directions']['predecessor']
    services = _services(scope,prior['units'],observations,start_order,feed_slice)
    _units(plan,services['roles'],owners,observer)
    live = observations['native'][0]
    require(live.unit == native and live.invocation == intent.predecessor_invocation
            and prior['release_sha256'] == intent.predecessor_release_sha256
            and type(control_custody) is tuple and len(control_custody) == 3
            and all(type(n) is int and n > 0 for n in control_custody)
            and _path(str(control_path)) == control_path and set(control_sites) == set(owners),
            'foo_switch_render_native')
    shared = dict(scope,role='native',original_sha256=original_sha256,
                  writer_barrier_sha256=proposed['writer_barrier_sha256'],
                  control_group=live.group,projects=list(projects))
    stop = dict(shared,schema='uif.foo-isolation-native-stop/1',directions=dict(
        forward=dict(invocation=live.invocation),rollback=dict(invocation_source='forward-start-original')))
    starts = {}
    for direction, target in (('forward','forward'),('rollback','inverse')):
        row = plan['directions'][target]
        reader = owners[direction].binding.row
        site = control_sites[direction]
        require(row['release_sha256'] == reader['release_sha256']
                and reader['destination']['selection_path'] == row['selector']
                and reader['destination']['unit'] == native
                and site == role_enrollment(**{k:v for k,v in site.items() if k != 'schema'})
                and site['role'] == 'control' and site['role_unit'] == services['roles']['control']['unit']
                and site['installer_unit'] == observer and site['direction'] == direction
                and site['operation_sha256'] == intent.operation_sha256 and tuple(site['projects']) == projects
                and site['installation_sha256'] == intent.installation_sha256
                and _path(site['observer_socket']).parent == control_path
                and digest(site) == row['members'][row['roles']['control']['startup']]['sha256'],
                'foo_switch_render_site')
        launcher = row['roles']['native']['launcher']
        starts[direction] = dict(destination=reader['destination'],
            launcher_sha256=pinned_sha(row['members'][launcher]['sha256']))
    start = dict(shared,schema='uif.foo-isolation-native-start/1',
                 stop_enrollment_sha256=digest(stop),directions=starts)
    device,inode,gid = control_custody
    control = dict(schema='uif.foo-isolation-control-directory/1',operation_sha256=intent.operation_sha256,
                   path=str(control_path),device=device,inode=inode,gid=gid)
    folder = _path(str(profile_directory))
    docs = {'native-stop.json':stop}
    switch = {k:v for k,v in scope.items() if k != 'native_unit'}
    switch.update(schema='uif.foo-isolation-switch-owner/1',original_sha256=original_sha256,
        observer_unit=observer,peer_gid=peer_gid,effective_plan_sha256=effective_plan_sha256,
        target_roots=_roots(target_roots),artifact_roots=_roots(artifact_roots))
    for name,record in (('native_start',start),('services',services),('control_directory',control)):
        leaf = name.replace('_','-')+'.json'
        docs[leaf] = record
        switch[name] = dict(path=str(folder/leaf),sha256=digest(record))
    docs['switch.json'] = switch
    return {name:wire(value) for name,value in docs.items()}
