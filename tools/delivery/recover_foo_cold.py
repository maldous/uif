"""One enrolled cold recovery. Only the linked Native lifecycle may change.

This is a distinct commissioning journal under the original exclusion. All
ten previous originals stay immutable. No start or stop is ever reissued.
"""
from dataclasses import asdict
from pathlib import Path
import os
from threading import Event, Lock
from time import monotonic, sleep
import traceback

from uif.handoff_store import Hold, digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from uif.stokowski_foo_isolation_service_owner import _read_unit,_start,read_service_group
from uif.stokowski_foo_isolation_stop_owner import _stop_native_unit
from uif.stokowski_foo_production_readbacks import bind_foo_live_destination_observer
from uif.stokowski_foo_held_installer import bind_foo_isolated_startup_reads
from uif.stokowski_foo_held_startup import _binding
from tools.delivery.observe_foo_cold_group import bind_cold_group,ORDER
from tools.delivery.repair_foo_partial_start import _put, ORIGINALS

TEN=(*ORIGINALS,'service-group-started-forward','native-start-forward','native-started-forward')


class ColdRecovery:
    def __init__(self,*,directory,folder,approval,pin,scope,stopped_pin=None,read_exit=None,
                 registered_pin=None,probe_correction=None,accounting_repair=None,qualified_pin=None,
                 held_resume_pin=None):
        self.directory=directory
        self.folder=folder
        self.approval=approval
        self.pin=pin
        self.scope=scope
        self.phase='initial'
        self.live={}
        self.pins={}
        self.attach=None
        self.probe_started=Event()
        self.done=Event()
        self.lock=Lock()
        self.consumed=False
        self.passed=False
        self.qualified=False
        self.originals=approval['originals']
        require(digest(approval)==pin and approval['schema']=='uif.foo-cold-recovery/1'
                and set(self.originals)==set(TEN) and approval['operation']==directory.name
                and folder.parent==directory.parent.parent and (stopped_pin is not None or registered_pin is not None or not os.path.lexists(folder))
                and approval['linked_roles']==list(ORDER) and approval['authorization'],
                'foo_cold_approval')
        self.group=bind_cold_group(operation_directory=directory,
            group_terminal_sha256=self.originals['service-group-started-forward'],
            native_terminal_sha256=self.originals['native-started-forward'],native_unit=approval['native_unit'])
        self.old=protected_record(directory/'native-started-forward.json')
        self.native=bind_control_systemd_identity(approval['native_unit'])
        self.parked={}
        self.correction=None
        self.accounting_correction=None
        self.feed_correction=None
        self.exit_reader=read_exit
        require(probe_correction is None or (registered_pin is not None and type(probe_correction) is dict
                and set(probe_correction)=={'folder','approval_pin','terminal_pin','manifest_path','manifest_sha256'}),
                'foo_cold_correction_scope')
        require(accounting_repair is None or (probe_correction is not None
                and type(accounting_repair) is dict
                and set(accounting_repair) in ({'folder','approval_pin','terminal_pin'},
                    {'folder','approval_pin','terminal_pin','feed_schedule'})),
                'foo_cold_accounting_scope')
        require(registered_pin is not None or (qualified_pin is None and held_resume_pin is None),
                'foo_cold_qualified_scope')
        if registered_pin is not None:
            from tools.delivery.read_foo_cold_registration import bind_registered
            require(stopped_pin is None and read_exit is None,'foo_cold_resume_scope')
            bind_registered(self,registered_pin,probe_correction=probe_correction,
                            accounting_repair=accounting_repair,qualified_pin=qualified_pin,
                            held_resume_pin=held_resume_pin)
        if stopped_pin is not None:
            require(callable(read_exit) and set(os.listdir(folder))=={'approval.json','stop.json'}
                    and protected_record(folder/'approval.json')==approval,'foo_cold_replay')
            expected=dict(approval=self.pin,unit=self.group.units['native'],previous=self.old['process'],
                          linked=list(ORDER[:-1]))
            require(digest(expected)==stopped_pin and protected_record(folder/'stop.json')==expected,
                    'foo_cold_stop_original')
            self.pins.update(approval=self.pin,stop=stopped_pin)
            self.phase='stopped'
            self.exit_evidence=read_exit()
            require(self.exit_evidence and self.stopped(),'foo_cold_stop_exit')
        self._records()

    def stopped(self):
        return (self.phase=='stopped' and set(self.pins)=={'approval','stop'}
                and set(os.listdir(self.folder))=={'approval.json','stop.json'}
                and self.coverage() and self.exit_reader()==self.exit_evidence)


    def _records(self):
        require(digest(self.approval)==self.pin and all(digest(protected_record(self.directory/(k+'.json')))==v
                for k,v in self.originals.items())
                and (not hasattr(self,'held_resume_pin') or digest(protected_record(self.directory/'held-resume.json'))==self.held_resume_pin)
                and all(digest(protected_record(self.folder/(k+'.json')))==v
                for k,v in tuple(self.pins.items())),'foo_cold_originals')
        return True

    def coverage(self):
        if self.parked:
            require(self.correction is not None and self.phase=='native' and self.passed,
                    'foo_cold_patch_scope')
            if self.feed_correction is not None:
                require(self.accounting_correction is not None and self.feed_correction.verify()
                        and 'stop' in self.feed_correction.receipts and 'accounting' not in self.parked,
                        'foo_cold_feed_scope')
            if 'accounting' in self.parked:
                require(self.accounting_correction is not None and self.accounting_correction.verify()
                        and 'stop' in self.accounting_correction.receipts,'foo_cold_patch_scope')
                return self._records() and self.group.verify(self.phase,self.live,self.parked,
                    accounting_repair=True) and self.scope() is True
            return self._records() and self.group.verify(self.phase,self.live,self.parked) and self.scope() is True
        return self._records() and self.group.verify(self.phase,self.live) and self.scope() is True

    def probe(self,state,old):
        require(tuple(old)==self.group.previous['probe'] and state.unit==self.group.units['probe']
                and self._records(),'foo_cold_probe')
        if 'probe' in self.parked:
            if state.active=='active':
                require(self.probe_started.wait(4) and 'probe' not in self.parked,'foo_cold_probe_wait')
            else:
                return (state.active=='inactive' and state.sub=='dead' and not state.pid and not state.processes
                        and not state.job and state.invocation==self.parked['probe'][1])
        if state.active=='active' and self.phase=='feed' and 'start-probe' in self.pins:
            require(self.probe_started.wait(3),'foo_cold_probe_wait')
        if self.phase in ('initial','probe','native'):
            return (state.active=='active' and state.sub=='running' and not state.job
                    and state.pid in state.processes
                    and [state.pid,state.invocation]==self.live.get('probe',old))
        return (state.active=='inactive' and state.sub=='dead' and not state.pid and not state.processes
                and not state.job and state.invocation in ('',old[1]))

    def _linked_owners(self):
        # Post-repair reads must still describe the live owners. Do not reuse
        # the terminal as an observation or require the retired startup lock.
        units=self.group.units
        states=read_service_group(tuple(units[k] for k in ORDER))
        for role in ORDER:
            unit=units[role]
            state=states[unit]
            require(state.unit==unit and [state.pid,state.invocation]==self.live[role]
                    and state.active=='active' and state.sub=='running' and not state.job
                    and state.group=='/system.slice/'+unit and state.pid in state.processes
                    and (role=='native' or units['native'] in state.part_of),'foo_cold_linked_owner')
        return True

    def bind(self,repair):
        require(repair.terminal_sha256==self.approval['repair_sha256']
                and repair.group_start_sha256==self.originals['service-group-start-forward'],
                'foo_cold_repair')
        def verify():
            linked=self.accounting_correction
            schedule=self.feed_correction
            if not repair.verify() or (self.correction is not None and not self.correction.verify()):
                return False
            if linked is None:
                return schedule is None
            if self.correction is None or not linked.verify():
                return False
            if schedule is not None:
                require('terminal' in linked.receipts and schedule.verify(), 'foo_cold_feed_scope')
                if self.parked:
                    return self.coverage()
            return 'terminal' not in linked.receipts or self._linked_owners()
        def project(members):
            result=repair.project(members)
            if self.correction is not None:
                result=self.correction.project(result)
            if self.accounting_correction is not None:
                require(self.correction is not None,'foo_cold_patch_scope')
                result=self.accounting_correction.project(result)
            if self.feed_correction is not None:
                require(self.accounting_correction is not None,'foo_cold_feed_scope')
                result=self.feed_correction.project(result)
            return result
        self.verify=verify
        self.project=project
        self.group_start_sha256=repair.group_start_sha256
        latest=self.feed_correction or self.accounting_correction or self.correction
        self.terminal_sha256=repair.terminal_sha256 if latest is None else latest.receipts['terminal']
        return self

    def prepare(self,attach):
        require(self.attach is None and callable(attach),'foo_cold_binding')
        self.attach=attach

    def reattach(self, *, owners, exclusion, check_claims, barrier, check_restored):
        # This invocation may read the existing Native, never serve a second registration.
        require(self.phase=='native' and self.passed and self.consumed and 'registered' in self.pins
                and self.attach is not None and not hasattr(self,'observe'),'foo_cold_reattach')
        self.exclusion,self.check_claims,self.barrier=exclusion,check_claims,barrier
        self.destination=owners.binding.destination
        self.observe=bind_foo_live_destination_observer(self.destination)
        require(self._guard() and check_restored()
                and self.descendant(self.old['receipt'])==self.live['native'][1],'foo_cold_reattach')
        def refuse(connection):
            raise Hold('foo_cold_replay')
        ready=self.attach(refuse)
        require(ready() and self._guard() and check_restored(),'foo_cold_reattach')
        return ready

    def _guard(self):
        expected={k+'.json' for k in TEN}
        if hasattr(self,'held_resume_pin'):
            require(self.qualified and self._records(),'foo_cold_qualified_scope')
            expected.add('held-resume.json')
        require(self.coverage() and self.exclusion() is True and self.verify() is True
                and self.check_claims() is True and self.barrier() is True
                and set(os.listdir(self.directory))==expected,
                'foo_cold_exclusion')
        return True

    def _save(self,name,value):
        require(name not in self.pins,'foo_cold_replay')
        _put(self.folder,name,value,self._guard)
        self.pins[name]=digest(value)
        print('cold receipt',name,self.pins[name],flush=True)

    def _cold(self,connection):
        with self.lock:
            require(not self.consumed and 'start-native' in self.pins and self.phase in ('probe','native'),
                    'foo_cold_replay')
            self.consumed=True
        start=monotonic()
        try:
            require(self._records() and self.scope() and self.barrier()
                    and self.native().invocation!=self.old['process']['invocation'],'foo_cold_peer')
            self.serve(connection)
            self.passed=True
            print('cold peer authenticated',self.native(),monotonic()-start,flush=True)
        except BaseException as error:
            print('cold peer refusal',type(error).__name__,str(error)[:96],
                  [(Path(f.filename).name,f.name,f.lineno) for f in traceback.extract_tb(error.__traceback__)][-12:],
                  monotonic()-start,flush=True)
            raise
        finally:
            self.done.set()

    def run(self,*,intent,manifest,projects,owners,verify_owner,exclusion,check_claims,barrier,
            check_old,wait_ready,check_restored,stop=_stop_native_unit,start=_start):
        require(((self.phase=='initial' and not self.pins and not os.path.lexists(self.folder))
                 or (self.phase=='stopped' and self.stopped())) and self.attach is not None,'foo_cold_replay')
        self.exclusion,self.check_claims,self.barrier=exclusion,check_claims,barrier
        self.destination=owners.binding.destination
        self.observe=bind_foo_live_destination_observer(self.destination)
        self.serve,_=bind_foo_isolated_startup_reads(intent=intent,manifest_sha256=manifest,
            operation_directory=self.directory,projects=projects,owners=owners,verify_installer_exclusion=verify_owner)
        if self.phase=='stopped':
            require(self.stopped() and self._guard(),'foo_cold_replay')
            ready=self.attach(self._cold)
            require(ready() and self.stopped() and self._guard(),'foo_cold_changed')
            self._save('stopped',dict(action=self.pins['stop'],previous=self.old['process'],
                                      exits=self.exit_evidence))
        else:
            require(self._guard() and check_old() and self.observe(self.destination)[0]==self.native(),
                    'foo_cold_predecessor')
            _,pair=_binding(owners.checkpoint_path,owners.checkpoint_sha256)
            tick=monotonic()
            owners._check(intent,manifest,projects,'forward',pair())
            elapsed=monotonic()-tick
            print('cold original check seconds',elapsed,flush=True)
            require(elapsed<5,'foo_cold_handshake_budget')
            ready=self.attach(self._cold)
            require(ready() and self._guard() and check_old(),'foo_cold_observers')
            self.folder.mkdir(mode=0o700)
            fd=os.open(self.folder.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
            self._save('approval',self.approval)
            self._save('stop',dict(approval=self.pin,unit=self.group.units['native'],
                previous=self.old['process'],linked=list(ORDER[:-1])))
            require(check_old() and self._guard() and ready(),'foo_cold_scope')
            stop(self.group.units['native'])
            # PartOf stop jobs may finish after the Native job. Wait for all
            # manager results without submitting another request.
            for _ in range(120):
                try:
                    states = [_read_unit(self.group.units[k]) for k in ORDER]
                    if all(not v.pid and not v.job and not v.processes and v.active in ('inactive','failed')
                           for v in states):
                        break
                except Hold as error:
                    if str(error) != 'foo_isolation_service_state':
                        raise
                sleep(.25)
            else:
                raise Hold('foo_cold_stop_timeout')
            self.phase='stopped'
            self._save('stopped',dict(action=self.pins['stop'],previous=self.old['process']))
        for role in ORDER:
            unit=self.group.units[role]
            self._save('start-'+role,dict(approval=self.pin,role=role,unit=unit,
                previous=list(self.group.previous[role]),receipts=digest(self.pins)))
            require(self._guard() and ready(),'foo_cold_start')
            start(unit)
            current=_read_unit(unit)
            require(current.active=='active' and current.pid and current.invocation,'foo_cold_start')
            self.live[role]=[current.pid,current.invocation]
            self.phase=role
            if role=='probe':
                self.probe_started.set()
            if role=='native':
                require(self.done.wait(40) and self.passed,'foo_cold_no_handshake')
            require(wait_ready(role,current) and ready(),'foo_cold_owner_unready')
            self._save('started-'+role,dict(action=self.pins['start-'+role],owner=self.live[role]))
        selected,argv,launcher=self.observe(self.destination)
        require([selected.pid,selected.invocation]==self.live['native'] and selected==self.native()
                and (argv,launcher)==(self.old['argv_sha256'],self.old['launcher_sha256'])
                and check_restored() and ready(),'foo_cold_restore')
        self._save('registered',dict(approval=self.pin,previous_terminal=self.originals['native-started-forward'],
            processes=self.live,argv_sha256=argv,launcher_sha256=launcher,handshake=True,
            checkpoint_sha256=owners.checkpoint_sha256,receipts=digest(self.pins)))

    def descendant(self,original):
        require('registered' in self.pins and self.passed and original==self.old['receipt']
                and self.coverage() and self.verify() and self.exclusion(),'foo_cold_lineage')
        selected,argv,launcher=self.observe(self.destination)
        require([selected.pid,selected.invocation]==self.live['native'] and self.native()==selected
                and (argv,launcher)==(self.old['argv_sha256'],self.old['launcher_sha256'])
                and selected.invocation!=original['invocation'],'foo_cold_destination')
        return selected.invocation

    def qualify(self,state):
        latest=self.feed_correction or self.accounting_correction or self.correction
        require((latest is None or latest.receipts.get('terminal')==self.terminal_sha256)
                and not self.qualified and state.invocation==self.descendant(self.old['receipt'])
                and state.accounting_epoch and state.accounting_baseline and not state.active_workers
                and not state.active_writes and not state.epoch_model_calls and not state.epoch_live_effects,
                'foo_cold_qualification')
        self._save('qualified',dict(registered=self.pins['registered'],readback=digest(asdict(state)),
            repair_sha256=self.terminal_sha256,
            invocation=state.invocation,accounting_epoch=state.accounting_epoch,
            accounting_baseline=state.accounting_baseline))
        self.qualified=True
