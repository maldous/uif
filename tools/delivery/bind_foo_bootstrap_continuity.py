"""Follow pre-stop coverage through one coupled installer lifetime.

The independent holder separately attests both kernel locks on every call.
A live sample authorizes only the original stop. After that stop, an installer
can continue under the surviving holder by verifying the exact protected entry,
action, seal and manager state. It cannot reissue or refresh that observation.
"""
from dataclasses import asdict, replace
from time import sleep
import os
from threading import RLock

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_isolation_issuer import IsolationStopEvidence,validate_isolation_entry
from uif.stokowski_foo_isolation_service_owner import ServiceState,_ROLES,_read_unit
from uif.stokowski_foo_isolation_stop_owner import _processes,_safe_policy


def bind_bootstrap_continuity(*, intent, manifest, original, operation_directory, barrier,
                              native_unit, initial, authorities, observe_authorities,
                              verify_exclusion, read_pre_stop, read_unit=_read_unit,
                              initial_sockets=None, recovery_entry_sha256=None,
                              recovery_switch_sha256=None, recovery_group_stop_sha256=None,
                              recovery_group_start_sha256=None, recovery_group_terminal_sha256=None,
                              recovery_native_start_sha256=None, recovery_native_identity=None):
    """Return pre-stop and participant_coverage for the paired holder bridge.

    initial contains all eight enrolled services and Native, including the
    failed feed. initial_sockets optionally supplies each role's enrolled
    socket units in exact service-record order. Each pre-stop measurement
    separately authenticates the senders, inboxes, custody and full activity
    census. During replacement the old identities must disappear before new
    service or socket identities can take over.
    """
    require(initial_sockets is None or type(initial_sockets) is dict,
            'foo_continuity_socket_binding')
    sockets = {role:() for role in _ROLES} if initial_sockets is None else dict(initial_sockets)
    require(set(initial)==set(_ROLES)|{'native'} and set(sockets)==set(_ROLES)
            and all(type(value) is ServiceState and value.job in ('','0')
                    for value in initial.values())
            and all(value.invocation for value in initial.values())
            and all(type(values) is tuple and all(type(value) is ServiceState for value in values)
                    for values in sockets.values())
            and initial['native'].unit==native_unit
            and initial['native'].invocation==intent.predecessor_invocation
            and all(value.unit.endswith('.socket') and value.invocation
                    and value.job in ('','0') and value.active=='active'
                    and value.sub in ('listening','running') and not value.pid and not value.processes
                    for values in sockets.values() for value in values)
            and len({x.unit for x in initial.values()} | {
                value.unit for values in sockets.values() for value in values})
                == len(initial)+sum(map(len,sockets.values()))
            and len({x.invocation for x in initial.values()} | {
                value.invocation for values in sockets.values() for value in values})
                == len(initial)+sum(map(len,sockets.values()))
            and set(authorities)=={'candidate','standby'}
            and all(type(x) is ControlProcessIdentity for x in authorities.values())
            and len({x.pid for x in authorities.values()})==2
            and original['manifest']==manifest and original['operation']==operation_directory.name
            and original['held_intent_sha256']==digest(asdict(intent))
            and original['writer_barrier_sha256']==barrier.pin,'foo_continuity_binding')
    identities = dict(authorities)
    start = dict(initial)
    socket_start = {role:tuple(values) for role,values in sockets.items()}
    samples,seen,forward,forward_sockets,parked = {},{},{},{},set()
    recovery = None if recovery_entry_sha256 is None else pinned_sha(recovery_entry_sha256)
    require((recovery_switch_sha256 is None) == (recovery_group_stop_sha256 is None)
            and (recovery_switch_sha256 is None or recovery is not None),
            'foo_continuity_recovery_pair')
    switch_pin = None if recovery_switch_sha256 is None else pinned_sha(recovery_switch_sha256)
    group_pin = None if recovery_group_stop_sha256 is None else pinned_sha(recovery_group_stop_sha256)
    start_pin = None if recovery_group_start_sha256 is None else pinned_sha(recovery_group_start_sha256)
    terminal_pin = None if recovery_group_terminal_sha256 is None else pinned_sha(recovery_group_terminal_sha256)
    native_start_pin = None if recovery_native_start_sha256 is None else pinned_sha(recovery_native_start_sha256)
    require((terminal_pin is None) == (native_start_pin is None) == (recovery_native_identity is None),
            'foo_continuity_recovery_rebind')
    require(terminal_pin is None or start_pin is not None and recovery is not None
            and type(recovery_native_identity) is ControlProcessIdentity, 'foo_continuity_recovery_rebind')
    require(start_pin is None or switch_pin is not None, 'foo_continuity_recovery_start')
    lock = RLock()

    def guard():
        require(verify_exclusion() is True and observe_authorities()==identities,
                'foo_continuity_authority')

    def sample(direction):
        require(direction in ('forward','rollback'),'foo_continuity_direction')
        require(not (recovery is not None and direction == 'forward'), 'foo_continuity_recovery_forward')
        guard()
        result = read_pre_stop(direction)
        guard()
        require(type(result) is IsolationStopEvidence and result.custody_sha256==intent.custody_sha256
                and result.active_workers==result.active_writes==0,'foo_continuity_sample')
        record = asdict(result)
        for k in ('observed_at','paused_projects','active_workers','active_writes','custody_sha256'):
            del record[k]
        phase = 'apply' if direction=='forward' else 'rollback'
        with lock:
            require(samples.setdefault(phase,record)==record,'foo_continuity_sample_changed')
        return result

    def record(leaf):
        path = operation_directory/(leaf+'.json')
        return protected_record(path) if os.path.lexists(path) else None

    def pin(value):
        pinned_sha(value)
        return value

    def saved_state(value):
        require(type(value) is dict and set(value)=={
                    'unit','invocation','active','sub','pid','group','processes','job','part_of'}
                and type(value['processes']) is list and type(value['part_of']) is list
                and value['job'] in ('','0'),
                'foo_continuity_service_state')
        return ServiceState(**dict(value,processes=tuple(value['processes']),
                                   part_of=tuple(value['part_of'])))

    def is_parked(current, previous):
        return (current.active in ('inactive','failed')
                and current.sub==('dead' if current.active=='inactive' else 'failed')
                and not current.pid and not current.processes
                and current.invocation in ('',previous.invocation)
                and current.group in ('',previous.group) and current.part_of==previous.part_of)

    def validate_stop_action(value, previous, entry, direction):
        require(type(value) is dict and set(value)=={
                    'schema','operation_sha256','direction','entry_sha256','invocation',
                    'enrollment_sha256','unit','control_group','manager'}
                and value['schema']=='uif.foo-isolation-native-stop-action/2'
                and value['operation_sha256']==intent.operation_sha256
                and value['direction']==direction and value['entry_sha256']==digest(entry)
                and value['invocation']==previous.invocation and value['unit']==native_unit
                and value['control_group']==previous.group and pin(value['enrollment_sha256'])
                and type(value['manager']) is dict and set(value['manager'])=={
                    'policy','main_pid','processes'}, 'foo_continuity_stop')
        manager = value['manager']
        _safe_policy(manager['policy'])
        require(manager['main_pid']==previous.pid
                and manager['processes']==list(previous.processes), 'foo_continuity_stop')

    def validate_stopped(value, action, previous, direction):
        receipt = dict(operation_sha256=intent.operation_sha256,direction=direction,
            entry_sha256=action['entry_sha256'],stopped=True,custody_sha256=intent.custody_sha256,
            predecessor_invocation=previous.invocation)
        require(type(value) is dict and value==dict(
                    schema='uif.foo-isolation-native-stopped/1',
                    action_sha256=digest(action),receipt=receipt), 'foo_continuity_stopped')

    def validate_service_stop(value, prior, prior_sockets, stop, switch, direction):
        require(type(value) is dict and set(value)=={
                    'schema','operation_sha256','enrollment_sha256','manifest_sha256','direction',
                    'switch_intent_sha256','prior_stop_sha256','states'}
                and value['schema']=='uif.foo-isolation-service-stop/1'
                and value['operation_sha256']==intent.operation_sha256
                and value['manifest_sha256']==manifest and value['direction']==direction
                and value['prior_stop_sha256']==stop['entry_sha256']
                and value['switch_intent_sha256']==digest(switch)
                and pin(value['enrollment_sha256'])
                and type(value['states']) is dict and set(value['states'])==set(_ROLES),
                'foo_continuity_group')
        result = {}
        for role in _ROLES:
            rows = value['states'][role]
            previous = (prior[role],*prior_sockets[role])
            require(type(rows) is list and len(rows)==len(previous), 'foo_continuity_group')
            saved = tuple(saved_state(row) for row in rows)
            require(tuple(value.unit for value in saved)==tuple(value.unit for value in previous)
                    and all(current==old or native_unit in old.part_of and is_parked(current,old)
                            for current,old in zip(saved,previous,strict=True)),
                    'foo_continuity_group')
            result[role] = saved
        return result

    def validate_service_start(value, stopped, direction):
        require(type(value) is dict and value==dict(
                    schema='uif.foo-isolation-service-start/1',
                    operation_sha256=intent.operation_sha256,direction=direction,
                    stop_sha256=digest(stopped),enrollment_sha256=stopped['enrollment_sha256']),
                'foo_continuity_group')

    def validate_services_started(value, action, prior_sockets):
        receipt = dict(operation_sha256=intent.operation_sha256,started=True,
                       action_sha256=digest(action))
        require(type(value) is dict and set(value)=={'schema','action_sha256','states','receipt'}
                and value['schema']=='uif.foo-isolation-service-started/1'
                and value['action_sha256']==digest(action) and value['receipt']==receipt
                and type(value['states']) is dict and set(value['states'])==set(_ROLES),
                'foo_continuity_group')
        result = {}
        invocations,pids = [],[]
        for role in _ROLES:
            rows = value['states'][role]
            expected = (start[role].unit,*(value.unit for value in prior_sockets[role]))
            require(type(rows) is list and len(rows)==len(expected), 'foo_continuity_group')
            saved = tuple(saved_state(row) for row in rows)
            require(tuple(value.unit for value in saved)==expected, 'foo_continuity_group')
            result[role] = saved
            invocations.extend(value.invocation for value in saved)
            pids.append(saved[0].pid)
        require(all(invocations) and len(invocations)==len(set(invocations))
                and all(pids) and len(pids)==len(set(pids)), 'foo_continuity_group')
        return result

    def validate_switch(value, stop, stopped, previous, direction):
        release = intent.successor_release_sha256 if direction=='forward' else intent.inverse_release
        require(type(value) is dict and set(value)=={
                    'schema','direction','operation_sha256','original_sha256','intent_sha256',
                    'manifest_sha256','stop_entry_sha256','stop_receipt_sha256',
                    'predecessor_invocation','binding_sha256','checkpoint_sha256',
                    'selection_sha256','release_sha256'}
                and value['schema']=='uif.foo-isolation-switch/1' and value['direction']==direction
                and value['operation_sha256']==intent.operation_sha256
                and value['original_sha256']==digest(original)
                and value['intent_sha256']==digest(asdict(intent))
                and value['manifest_sha256']==manifest
                and value['stop_entry_sha256']==stop['entry_sha256']
                and value['stop_receipt_sha256']==digest(stopped['receipt'])
                and value['predecessor_invocation']==previous.invocation
                and value['release_sha256']==release
                and all(pin(value[key]) for key in (
                    'binding_sha256','checkpoint_sha256','selection_sha256')),
                'foo_continuity_start')

    def validate_start_action(value, switch, stop, stopped, previous, direction):
        require(type(value) is dict and set(value)=={
                    'schema','operation_sha256','direction','entry_sha256','enrollment_sha256',
                    'stop_entry_sha256','stop_receipt_sha256','unit','previous_pid',
                    'previous_invocation','launcher_sha256'}
                and value['schema']=='uif.foo-isolation-native-start-action/1'
                and value['operation_sha256']==intent.operation_sha256
                and value['direction']==direction and value['entry_sha256']==digest(switch)
                and value['stop_entry_sha256']==stop['entry_sha256']
                and value['stop_receipt_sha256']==digest(stopped['receipt'])
                and value['unit']==native_unit and value['previous_pid']==previous.pid
                and value['previous_invocation']==previous.invocation
                and pin(value['enrollment_sha256']) and pin(value['launcher_sha256']),
                'foo_continuity_start')

    def validate_started(value, action, switch):
        require(type(value) is dict and set(value)=={
                    'schema','action_sha256','process','argv_sha256','launcher_sha256','receipt'}
                and value['schema']=='uif.foo-isolation-native-started/1'
                and value['action_sha256']==digest(action)
                and type(value['process']) is dict and set(value['process'])=={'pid','invocation'}
                and value['launcher_sha256']==action['launcher_sha256']
                and pin(value['argv_sha256']), 'foo_continuity_start')
        process = ControlProcessIdentity(**value['process'])
        receipt = dict(operation_sha256=intent.operation_sha256,direction=action['direction'],
            entry_sha256=digest(switch),invocation=process.invocation,
            **{key:switch[key] for key in ('release_sha256','selection_sha256','binding_sha256',
                'checkpoint_sha256','stop_entry_sha256','stop_receipt_sha256')})
        require(value['receipt']==receipt, 'foo_continuity_start')

    def check_role(role, previous, current, stopping, replacing, launched, terminal, direction):
        require(current.unit==previous.unit and current.job in ('','0')
                and current.part_of==previous.part_of,'foo_continuity_unit')
        native = role=='native'
        socket = previous.unit.endswith('.socket')
        identity = current.pid,current.invocation
        key = direction,role,previous.unit
        if identity==(previous.pid,previous.invocation) and current.active==previous.active:
            require(current.sub==previous.sub and current.group==previous.group
                    and key not in seen and key not in parked and not terminal
                    and (not launched or (previous.active in ('inactive','failed')
                                          if socket else not previous.pid))
                    and (not current.processes if socket or not previous.pid
                         else previous.pid in current.processes), 'foo_continuity_prior')
            return
        require(stopping and (native or replacing or native_unit in previous.part_of),
                'foo_continuity_unplanned')
        if current.active in ('inactive','failed'):
            require(not current.pid and not current.processes and current.sub==('dead' if current.active=='inactive' else 'failed')
                    and current.invocation in ('',previous.invocation)
                    and current.group in ('',previous.group) and key not in seen and not terminal
                    and (not previous.group or not _processes(previous.group)), 'foo_continuity_parked')
            parked.add(key)
            return
        if socket:
            require(launched and current.active=='active' and current.sub in ('listening','running')
                    and not current.pid and not current.processes and current.invocation
                    and current.invocation!=previous.invocation
                    and (current.group in ('',previous.group)
                         or not previous.group and current.group.startswith('/'))
                    and seen.setdefault(key,identity)==identity,'foo_continuity_replacement')
        else:
            require(launched and current.active=='active' and current.sub=='running'
                    and current.pid in current.processes and current.invocation
                    and current.invocation!=previous.invocation
                    and current.group==(previous.group or '/system.slice/'+previous.unit)
                    and seen.setdefault(key,identity)==identity,'foo_continuity_replacement')
        if terminal:
            if native:
                saved = terminal['process']
                require((saved['pid'],saved['invocation'])==identity, 'foo_continuity_terminal')
            else:
                require(terminal==current, 'foo_continuity_terminal')

    def covered(actual, actual_manifest, entry):
        with lock:
            guard()
            phase = entry['direction']
            require(actual==intent and actual_manifest==manifest and phase in samples
                    and all(entry[k]==v for k,v in samples[phase].items()), 'foo_continuity_entry')
            validate_isolation_entry(entry,intent=intent,manifest=manifest,original=original,
                                     barrier=barrier,phase=phase)
            inverse = 'rollback' in samples
            direction = 'rollback' if inverse else 'forward'
            prior = forward if inverse else start
            prior_sockets = forward_sockets if inverse else socket_start
            require(set(prior)==set(start) and set(prior_sockets)==set(socket_start),
                    'foo_continuity_history')
            stop = record('native-stop-'+direction)
            stopped = record('native-stopped-'+direction)
            replacing = record('service-group-stop-'+direction)
            launched = record('service-group-start-'+direction)
            services = record('service-group-started-'+direction)
            switch = record('held-switch-'+direction)
            boot = record('native-start-'+direction)
            ready = record('native-started-'+direction)
            if stop:
                original_entry = record('held-'+('rollback' if inverse else 'apply'))
                require(original_entry, 'foo_continuity_stop')
                validate_stop_action(stop,prior['native'],original_entry,direction)
            if stopped:
                require(stop, 'foo_continuity_stopped')
                validate_stopped(stopped,stop,prior['native'],direction)
            if switch:
                require(stopped, 'foo_continuity_start')
                validate_switch(switch,stop,stopped,prior['native'],direction)
            if replacing:
                require(stopped and switch, 'foo_continuity_group')
                validate_service_stop(replacing,prior,prior_sockets,stop,switch,direction)
            if launched:
                require(replacing, 'foo_continuity_group')
                validate_service_start(launched,replacing,direction)
            terminal_states = None
            if services:
                require(launched, 'foo_continuity_group')
                terminal_states = validate_services_started(services,launched,prior_sockets)
            if boot:
                require(services and switch, 'foo_continuity_start')
                validate_start_action(boot,switch,stop,stopped,prior['native'],direction)
            if ready:
                require(boot, 'foo_continuity_start')
                validate_started(ready,boot,switch)
            observed,observed_sockets = {},{}
            for role,previous in prior.items():
                current = read_unit(previous.unit)
                if role != 'native' and terminal_states:
                    # A status child can briefly share the service cgroup. Never
                    # accept a different process set, even for read-only recovery.
                    expected = terminal_states[role][0]
                    for _ in range(5):
                        if (current == expected or replace(current, processes=expected.processes) != expected
                                or not set(expected.processes) < set(current.processes)):
                            break
                        sleep(.03)
                        current = read_unit(previous.unit)
                    require(current == expected, 'foo_continuity_terminal')
                check_role(role,previous,current,bool(stop),bool(replacing),
                           bool(boot if role=='native' else launched),
                           ready if role=='native' else terminal_states and terminal_states[role][0],direction)
                if role=='native' and stopped and not boot:
                    require(not current.pid and current.active=='inactive','foo_continuity_native')
                observed[role] = current
                if role != 'native':
                    values = []
                    for index,old in enumerate(prior_sockets[role],1):
                        socket = read_unit(old.unit)
                        check_role(role,old,socket,bool(stop),bool(replacing),bool(launched),
                                   terminal_states and terminal_states[role][index],direction)
                        values.append(socket)
                    observed_sockets[role] = tuple(values)
            if ready and not inverse and not forward:
                forward.update(observed)
                forward_sockets.update(observed_sockets)
            guard()
            return True
    if recovery is not None:
        def stopped_scope():
            guard()
            require(record('intent') == original and barrier.sealed(intent, manifest)
                    and not barrier.successor_entered()
                    and all(not os.path.lexists(operation_directory/(name+'.json')) for name in (
                        'held-rollback','held-switch-rollback','held-resume',
                        *(() if start_pin is not None else ('service-group-start-forward','service-group-started-forward')),
                        'native-start-forward','native-started-forward')),
                    'foo_continuity_recovery_scope')
            current = read_unit(native_unit)
            require(current.active == 'inactive' and current.sub == 'dead'
                    and not current.pid and not current.processes,
                    'foo_continuity_recovery_native')

        def recovery_scope():
            if terminal_pin is None:
                stopped_scope()
                return
            guard()
            require(record('intent') == original and barrier.sealed(intent, manifest)
                    and not barrier.successor_entered()
                    and all(not os.path.lexists(operation_directory/(name+'.json')) for name in (
                        'held-rollback','held-switch-rollback','held-resume','native-started-forward')),
                    'foo_continuity_recovery_scope')
            current = read_unit(native_unit)
            require(current.active == 'active' and current.sub == 'running'
                    and current.pid in current.processes and not current.job
                    and (current.pid, current.invocation) ==
                        (recovery_native_identity.pid, recovery_native_identity.invocation),
                    'foo_continuity_recovery_native')

        recovery_scope()
        entry = record('held-apply')
        require(entry is not None and digest(entry) == recovery, 'foo_continuity_recovery_entry')
        validate_isolation_entry(entry, intent=intent, manifest=manifest, original=original,
                                 barrier=barrier, phase='apply')
        action = record('native-stop-forward')
        require(action is not None, 'foo_continuity_recovery_stop')
        validate_stop_action(action, start['native'], entry, 'forward')
        switch, group = record('held-switch-forward'), record('service-group-stop-forward')
        stopped = record('native-stopped-forward')
        if switch_pin is None:
            require(switch is None and group is None, 'foo_continuity_recovery_scope')
        else:
            require(switch is not None and group is not None and stopped is not None
                    and digest(switch) == switch_pin and digest(group) == group_pin,
                    'foo_continuity_recovery_records')
            validate_stopped(stopped, action, start['native'], 'forward')
            validate_switch(switch, action, stopped, start['native'], 'forward')
            saved = validate_service_stop(group, start, socket_start, action, switch, 'forward')
            started = record('service-group-start-forward')
            if start_pin is None:
                for values in saved.values():
                    require(all(is_parked(read_unit(value.unit), value) for value in values),
                            'foo_continuity_recovery_parked')
            else:
                require(started is not None and digest(started) == start_pin,
                        'foo_continuity_recovery_start')
                validate_service_start(started, group, 'forward')
                for role, values in saved.items():
                    current = (read_unit(values[0].unit), *(read_unit(x.unit) for x in values[1:]))
                    require(current[0].active == 'active' and current[0].sub == 'running'
                            and current[0].pid and current[0].processes,
                            'foo_continuity_recovery_started')
                    check_role(role, values[0], current[0], True, True, True, None, 'forward')
                    for old, value in zip(values[1:], current[1:], strict=True):
                        require(value.active == 'active' and value.sub in ('listening','running')
                                and not value.pid and not value.processes,
                                'foo_continuity_recovery_started')
                        check_role(role, old, value, True, True, True, None, 'forward')
        samples['apply'] = {key: entry[key] for key in (
            'capture_sha256','accounting_epoch','accounting_baseline',
            'accounting_gap_sha256','direct_evidence_sha256',
            'predecessor_invocation','release_sha256')}
        covered(intent, manifest, entry)
        require(record('held-apply') == entry and record('native-stop-forward') == action
                and record('native-stopped-forward') == stopped and record('held-switch-forward') == switch
                and record('service-group-stop-forward') == group,
                'foo_continuity_recovery_changed')
        if terminal_pin is not None:
            require(start_pin is not None, 'foo_continuity_recovery_rebind')
            terminal, native_start = record('service-group-started-forward'), record('native-start-forward')
            require(terminal is not None and native_start is not None and digest(terminal) == terminal_pin
                    and digest(native_start) == native_start_pin
                    and type(recovery_native_identity) is ControlProcessIdentity,
                    'foo_continuity_recovery_rebind')
            validate_services_started(terminal, started, socket_start)
            validate_start_action(native_start, switch, action, stopped, start['native'], 'forward')
            current = read_unit(native_unit)
            require((current.pid, current.invocation) ==
                    (recovery_native_identity.pid, recovery_native_identity.invocation),
                    'foo_continuity_recovery_native')
        recovery_scope()
    return sample,covered
