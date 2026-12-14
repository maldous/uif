"""Follow pre-stop coverage through one coupled installer lifetime.

The independent holder separately attests both kernel locks on every call.
This bridge remembers only measurements from this installer and binds them to
the exact enrolled roles, manager transitions and protected one-use actions.
Restarting this reader cannot reconstruct or replay an entered transaction.
"""
from dataclasses import asdict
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
                              verify_exclusion, read_pre_stop, read_unit=_read_unit):
    """Return pre-stop and participant_coverage for the paired holder bridge.

    initial contains all eight enrolled services and Native, including the
    failed feed. Each pre-stop measurement separately authenticates the
    senders, inboxes, custody and full activity census. During replacement
    the old processes must disappear before new identities can take over.
    """
    require(set(initial)==set(_ROLES)|{'native'}
            and all(type(value) is ServiceState for value in initial.values())
            and initial['native'].unit==native_unit
            and initial['native'].invocation==intent.predecessor_invocation
            and len({x.unit for x in initial.values()})==len(initial)
            and set(authorities)=={'candidate','standby'}
            and all(type(x) is ControlProcessIdentity for x in authorities.values())
            and len({x.pid for x in authorities.values()})==2
            and original['manifest']==manifest and original['operation']==operation_directory.name
            and original['held_intent_sha256']==digest(asdict(intent))
            and original['writer_barrier_sha256']==barrier.pin,'foo_continuity_binding')
    identities = dict(authorities)
    start = dict(initial)
    samples,seen,forward,parked = {},{},{},set()
    lock = RLock()

    def guard():
        require(verify_exclusion() is True and observe_authorities()==identities,
                'foo_continuity_authority')

    def sample(direction):
        require(direction in ('forward','rollback'),'foo_continuity_direction')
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
                and type(value['processes']) is list and type(value['part_of']) is list,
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

    def validate_service_stop(value, prior, stop, switch, direction):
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
            require(type(rows) is list and len(rows)==1, 'foo_continuity_group')
            saved = saved_state(rows[0])
            previous = prior[role]
            require(saved==previous or native_unit in previous.part_of and is_parked(saved,previous),
                    'foo_continuity_group')
            result[role] = saved
        return result

    def validate_service_start(value, stopped, direction):
        require(type(value) is dict and value==dict(
                    schema='uif.foo-isolation-service-start/1',
                    operation_sha256=intent.operation_sha256,direction=direction,
                    stop_sha256=digest(stopped),enrollment_sha256=stopped['enrollment_sha256']),
                'foo_continuity_group')

    def validate_services_started(value, action):
        receipt = dict(operation_sha256=intent.operation_sha256,started=True,
                       action_sha256=digest(action))
        require(type(value) is dict and set(value)=={'schema','action_sha256','states','receipt'}
                and value['schema']=='uif.foo-isolation-service-started/1'
                and value['action_sha256']==digest(action) and value['receipt']==receipt
                and type(value['states']) is dict and set(value['states'])==set(_ROLES),
                'foo_continuity_group')
        result = {}
        for role in _ROLES:
            rows = value['states'][role]
            require(type(rows) is list and len(rows)==1, 'foo_continuity_group')
            result[role] = saved_state(rows[0])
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
        identity = current.pid,current.invocation
        key = direction,role
        if identity==(previous.pid,previous.invocation) and current.active==previous.active:
            require(current.sub==previous.sub and current.group==previous.group
                    and key not in seen and key not in parked and not terminal
                    and (not launched or not previous.pid)
                    and (previous.pid in current.processes if previous.pid else not current.processes), 'foo_continuity_prior')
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
            require(set(prior)==set(start), 'foo_continuity_history')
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
                validate_service_stop(replacing,prior,stop,switch,direction)
            if launched:
                require(replacing, 'foo_continuity_group')
                validate_service_start(launched,replacing,direction)
            terminal_states = None
            if services:
                require(launched, 'foo_continuity_group')
                terminal_states = validate_services_started(services,launched)
            if boot:
                require(services and switch, 'foo_continuity_start')
                validate_start_action(boot,switch,stop,stopped,prior['native'],direction)
            if ready:
                require(boot, 'foo_continuity_start')
                validate_started(ready,boot,switch)
            observed = {}
            for role,previous in prior.items():
                current = read_unit(previous.unit)
                check_role(role,previous,current,bool(stop),bool(replacing),
                           bool(boot if role=='native' else launched),
                           ready if role=='native' else terminal_states and terminal_states[role],direction)
                if role=='native' and stopped and not boot:
                    require(not current.pid and current.active=='inactive','foo_continuity_native')
                observed[role] = current
            if ready and not inverse and not forward:
                forward.update(observed)
            guard()
            return True
    return sample,covered
