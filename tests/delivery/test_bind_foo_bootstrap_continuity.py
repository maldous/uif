"""The same exclusion must cover both directions and every manager transition."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_service_owner import ServiceState, _ROLES
from uif.stokowski_foo_writer_barrier import WriterBarrier
from tools.delivery import bind_foo_bootstrap_continuity as M


class ContinuityTests(TestCase):
    def setUp(self):
        op = sha256(b'op').hexdigest()
        self.intent = HeldOverlayIntent('1'*64,'2'*64,'3'*64,'a'*32,op,'5'*64,'6'*64)
        self.manifest = '7'*64
        self.barrier = WriterBarrier(Path('/guard'),1,2,'1'*64,op)
        self.original = dict(operation='op',manifest=self.manifest,held_intent_sha256=digest(asdict(self.intent)),
                             writer_barrier_sha256=self.barrier.pin)
        self.value = M.IsolationStopEvidence('8'*64,'5'*64,'a'*32,42,('UIF',),None,None,'b'*64,'c'*64,0,0,'2'*64)
        self.records = {}
        self.live = {}
        for i,r in enumerate((*_ROLES,'native'),1):
            unit = r+'.service'
            self.live[r] = ServiceState(unit,'a'*32 if r=='native' else str(i)*32,
                'active','running',i,'/system.slice/'+unit,(i,),'',('native.service',) if r=='feed' else ())
        self.live['feed'] = replace(self.live['feed'],active='failed',sub='failed',pid=0,group='',processes=())
        self.sockets = {role:() for role in _ROLES}
        self.sockets['custody'] = (ServiceState('custody.socket','b'*32,'active','running',0,
            '/system.slice/custody.socket',(),'',()),)
        self.sockets['publisher'] = (ServiceState('publisher.socket','c'*32,'active','running',0,
            '/system.slice/publisher.socket',(),'',()),)
        self.authorities = {'candidate':M.ControlProcessIdentity(42,'c'*32),
                            'standby':M.ControlProcessIdentity(43,'d'*32)}
        self.enterContext(patch.object(M.os.path,'lexists',side_effect=lambda path:path.stem in self.records))
        self.enterContext(patch.object(M,'protected_record',side_effect=lambda path:self.records[path.stem]))
        self.members = self.enterContext(patch.object(M,'_processes',return_value=()))
        self.owned = True
        self.sample,self.cover = M.bind_bootstrap_continuity(intent=self.intent,manifest=self.manifest,
            original=self.original,operation_directory=Path('/secured/op'),barrier=self.barrier,
            native_unit='native.service',initial=self.live,initial_sockets=self.sockets,
            authorities=self.authorities,
            observe_authorities=lambda:self.authorities,verify_exclusion=lambda:self.owned,
            read_pre_stop=lambda direction:self.value,read_unit=self.read_unit)

    def read_unit(self,unit):
        for value in self.live.values():
            if value.unit == unit:
                return value
        for values in self.sockets.values():
            for value in values:
                if value.unit == unit:
                    return value
        raise KeyError(unit)

    def entry(self,phase='apply'):
        return dict(schema='uif.foo-isolation-intent/1',direction=phase,manifest_sha256=self.manifest,
            intent=asdict(self.intent),original_sha256=digest(self.original),writer_barrier_sha256=self.barrier.pin,
            **{k:getattr(self.value,k) for k in ('capture_sha256','accounting_epoch','accounting_baseline',
                'accounting_gap_sha256','direct_evidence_sha256','predecessor_invocation','release_sha256')})

    def verify(self,phase='apply'):
        self.assertTrue(self.cover(self.intent,self.manifest,self.records.get('held-'+phase,self.entry(phase))))

    def test_no_substitute_for_measurement(self):
        with self.assertRaises(Hold):
            self.verify()
        self.sample('forward')
        self.verify()
        self.value = replace(self.value,direct_evidence_sha256='9'*64)
        with self.assertRaises(Hold):
            self.verify()
        with self.assertRaises(Hold):
            self.sample('forward')
        with self.assertRaises(Hold):
            replace(self.value,active_workers=1)

    def recovery(self):
        prior = dict(self.live)
        self.stop()
        self.records['intent'] = dict(self.original)
        self.seal = self.enterContext(patch.object(WriterBarrier,'sealed',return_value=True))
        self.admitted = self.enterContext(patch.object(WriterBarrier,'successor_entered',return_value=False))
        entry = self.records['held-apply']
        return dict(intent=self.intent,manifest=self.manifest,original=self.original,
            operation_directory=Path('/secured/op'),barrier=self.barrier,native_unit='native.service',
            initial=prior,initial_sockets=self.sockets,authorities=self.authorities,
            observe_authorities=lambda:self.authorities,verify_exclusion=lambda:self.owned,
            read_pre_stop=lambda d:self.fail('unexpected sample '+d),read_unit=self.read_unit,
            recovery_entry_sha256=digest(entry))

    def test_recovery_before_and_after_stop_terminal(self):
        args = self.recovery()
        terminal = self.records.pop('native-stopped-forward')
        for _ in range(2):
            sample,cover = M.bind_bootstrap_continuity(**args)
            with self.assertRaisesRegex(Hold,'recovery_forward'):
                sample('forward')
            self.assertTrue(cover(self.intent,self.manifest,self.records['held-apply']))
            self.records['native-stopped-forward'] = terminal
        self.owned = False
        with self.assertRaises(Hold):
            cover(self.intent,self.manifest,self.records['held-apply'])

    def test_recovery_requires_stop_and_unchanged_scope(self):
        args = self.recovery()
        with self.assertRaisesRegex(Hold,'recovery_entry'):
            M.bind_bootstrap_continuity(**dict(args,recovery_entry_sha256='0'*64))
        for name in ('intent','held-apply','native-stop-forward'):
            with self.subTest(name=name),patch.dict(self.records),self.assertRaises(Hold):
                self.records.pop(name)
                M.bind_bootstrap_continuity(**args)
        for name in ('held-rollback','held-switch-forward','held-resume'):
            with self.subTest(name=name),patch.dict(self.records,{name:{}}),self.assertRaises(Hold):
                M.bind_bootstrap_continuity(**args)
        for mock, value in ((self.seal,False),(self.admitted,True)):
            mock.return_value = value
            with self.assertRaisesRegex(Hold,'recovery_scope'):
                M.bind_bootstrap_continuity(**args)
            mock.return_value = not value
        with patch.dict(self.live,{'native':args['initial']['native']}),self.assertRaises(Hold):
            M.bind_bootstrap_continuity(**args)
        self.live['publisher'] = replace(self.live['publisher'],invocation='f'*32)
        with self.assertRaises(Hold):
            M.bind_bootstrap_continuity(**args)

    def test_changed_authority_or_lock(self):
        self.sample('forward')
        self.owned = False
        with self.assertRaises(Hold):
            self.verify()
        self.owned = True
        self.authorities['candidate'] = M.ControlProcessIdentity(44,'9'*32)
        with self.assertRaises(Hold):
            self.verify()

    def test_active_socket_job_refuses_at_binding(self):
        sockets = dict(self.sockets)
        sockets['custody'] = (replace(sockets['custody'][0],job='91'),)
        with self.assertRaisesRegex(Hold,'binding'):
            M.bind_bootstrap_continuity(intent=self.intent,manifest=self.manifest,
                original=self.original,operation_directory=Path('/secured/op'),barrier=self.barrier,
                native_unit='native.service',initial=self.live,initial_sockets=sockets,
                authorities=self.authorities,observe_authorities=lambda:self.authorities,
                verify_exclusion=lambda:True,read_pre_stop=lambda direction:self.value,
                read_unit=self.read_unit)

    def park(self,r):
        self.live[r] = replace(self.live[r],active='inactive',sub='dead',pid=0,group='',processes=(),invocation='')

    def launch(self,r,i):
        self.live[r] = replace(self.live[r],active='active',sub='running',pid=i,processes=(i,),
                                invocation=f'{i:032x}',group='/system.slice/'+r+'.service')

    def park_sockets(self,r):
        self.sockets[r] = tuple(replace(value,active='inactive',sub='dead',invocation='',group='')
                                for value in self.sockets[r])

    def launch_sockets(self,r,i):
        self.sockets[r] = tuple(replace(value,active='active',sub='running',
            invocation=f'{i+index:032x}',group='/system.slice/'+value.unit)
            for index,value in enumerate(self.sockets[r]))

    def state(self,value):
        value = asdict(value)
        value['processes'] = list(value['processes'])
        value['part_of'] = list(value['part_of'])
        return value

    def service_states(self):
        return {r:[self.state(self.live[r]),*(self.state(value) for value in self.sockets[r])]
                for r in _ROLES}

    def stop(self,direction='forward',phase='apply'):
        self.sample(direction)
        self.verify(phase)
        entry = self.records['held-'+phase] = self.entry(phase)
        n = self.live['native']
        action = self.records['native-stop-'+direction] = dict(
            schema='uif.foo-isolation-native-stop-action/2',entry_sha256=digest(entry),unit=n.unit,
            invocation=n.invocation,enrollment_sha256='d'*64,control_group=n.group,
            manager=dict(policy=dict(kill_mode='control-group',send_sigkill=True,restart='no',
                timeout_stop_usec=90000000),main_pid=n.pid,processes=list(n.processes)),
            operation_sha256=self.intent.operation_sha256,direction=direction)
        self.verify(phase)
        self.park('native')
        self.park('feed')
        self.verify(phase)
        receipt = dict(operation_sha256=self.intent.operation_sha256,direction=direction,
            entry_sha256=digest(entry),stopped=True,custody_sha256=self.intent.custody_sha256,
            predecessor_invocation=n.invocation)
        self.records['native-stopped-'+direction] = dict(
            schema='uif.foo-isolation-native-stopped/1',action_sha256=digest(action),receipt=receipt)
        self.verify(phase)
        return action

    def switch(self,direction,phase,pid,*,park_only=False):
        action = self.stop(direction,phase)
        context = dict(operation_sha256=self.intent.operation_sha256,direction=direction)
        stopped = self.records['native-stopped-'+direction]
        switch = self.records['held-switch-'+direction] = dict(
            schema='uif.foo-isolation-switch/1',**context,original_sha256=digest(self.original),
            intent_sha256=digest(asdict(self.intent)),manifest_sha256=self.manifest,
            stop_entry_sha256=action['entry_sha256'],stop_receipt_sha256=digest(stopped['receipt']),
            predecessor_invocation=action['invocation'],binding_sha256='1'*64,
            checkpoint_sha256='2'*64,selection_sha256='3'*64,
            release_sha256=(self.intent.successor_release_sha256 if direction=='forward'
                            else self.intent.inverse_release))
        stop = self.records['service-group-stop-'+direction] = dict(
            schema='uif.foo-isolation-service-stop/1',**context,enrollment_sha256='e'*64,
            manifest_sha256=self.manifest,switch_intent_sha256=digest(switch),
            prior_stop_sha256=action['entry_sha256'],states=self.service_states())
        for r in _ROLES:
            self.park(r)
            self.park_sockets(r)
        self.verify(phase)
        if park_only:
            return
        start = self.records['service-group-start-'+direction] = dict(
            schema='uif.foo-isolation-service-start/1',**context,stop_sha256=digest(stop),
            enrollment_sha256=stop['enrollment_sha256'])
        for i,r in enumerate(_ROLES,1):
            self.launch_sockets(r,pid+500+i*10)
            self.launch(r,pid+i)
        self.verify(phase)
        self.records['service-group-started-'+direction] = dict(
            schema='uif.foo-isolation-service-started/1',action_sha256=digest(start),
            states=self.service_states(),receipt=dict(operation_sha256=self.intent.operation_sha256,
                started=True,action_sha256=digest(start)))
        self.verify(phase)
        boot = self.records['native-start-'+direction] = dict(
            schema='uif.foo-isolation-native-start-action/1',**context,entry_sha256=digest(switch),
            enrollment_sha256='4'*64,unit='native.service',
            stop_entry_sha256=action['entry_sha256'],stop_receipt_sha256=digest(stopped['receipt']),
            previous_pid=action['manager']['main_pid'],previous_invocation=action['invocation'],
            launcher_sha256='5'*64)
        self.verify(phase)
        self.launch('native',pid)
        self.verify(phase)
        process = {key:getattr(self.live['native'],key) for key in ('pid','invocation')}
        receipt = dict(operation_sha256=self.intent.operation_sha256,direction=direction,
            entry_sha256=digest(switch),invocation=process['invocation'],
            **{key:switch[key] for key in ('release_sha256','selection_sha256','binding_sha256',
                'checkpoint_sha256','stop_entry_sha256','stop_receipt_sha256')})
        self.records['native-started-'+direction] = dict(
            schema='uif.foo-isolation-native-started/1',action_sha256=digest(boot),process=process,
            argv_sha256='6'*64,launcher_sha256=boot['launcher_sha256'],receipt=receipt)
        self.verify(phase)

    def test_placed_recovery_requires_paired_originals_and_all_parked(self):
        prior, sockets = dict(self.live), dict(self.sockets)
        self.switch('forward','apply',100,park_only=True)
        self.records['intent'] = dict(self.original)
        self.enterContext(patch.object(WriterBarrier,'sealed',return_value=True))
        self.enterContext(patch.object(WriterBarrier,'successor_entered',return_value=False))
        args = dict(intent=self.intent,manifest=self.manifest,original=self.original,
            operation_directory=Path('/secured/op'),barrier=self.barrier,native_unit='native.service',
            initial=prior,initial_sockets=sockets,authorities=self.authorities,
            observe_authorities=lambda:self.authorities,verify_exclusion=lambda:self.owned,
            read_pre_stop=lambda d:self.fail('unexpected sample '+d),read_unit=self.read_unit,
            recovery_entry_sha256=digest(self.records['held-apply']),
            recovery_switch_sha256=digest(self.records['held-switch-forward']),
            recovery_group_stop_sha256=digest(self.records['service-group-stop-forward']))
        sample,cover = M.bind_bootstrap_continuity(**args)
        self.assertTrue(cover(self.intent,self.manifest,self.records['held-apply']))
        with self.assertRaisesRegex(Hold,'recovery_forward'):
            sample('forward')
        for key in ('recovery_switch_sha256','recovery_group_stop_sha256','recovery_entry_sha256'):
            for value in (None,'0'*64):
                with self.subTest(key=key,value=value),self.assertRaises(Hold):
                    M.bind_bootstrap_continuity(**dict(args,**{key:value}))
        for name in ('held-resume','native-start-forward','service-group-start-forward'):
            with patch.dict(self.records,{name:{}}),self.assertRaises(Hold):
                M.bind_bootstrap_continuity(**args)
        self.sockets['custody'] = sockets['custody']
        with self.assertRaisesRegex(Hold,'recovery_parked'):
            M.bind_bootstrap_continuity(**args)

    def test_placed_recovery_accepts_only_pinned_fully_active_group(self):
        prior, sockets = dict(self.live), dict(self.sockets)
        self.switch('forward','apply',100,park_only=True)
        self.records['intent'] = dict(self.original)
        self.enterContext(patch.object(WriterBarrier,'sealed',return_value=True))
        self.enterContext(patch.object(WriterBarrier,'successor_entered',return_value=False))
        group = self.records['service-group-stop-forward']
        self.records['service-group-start-forward'] = dict(schema='uif.foo-isolation-service-start/1',
            operation_sha256=self.intent.operation_sha256,direction='forward',stop_sha256=digest(group),
            enrollment_sha256=group['enrollment_sha256'])
        for index, role in enumerate(_ROLES, 200):
            self.launch(role,index)
            self.launch_sockets(role,index+100)
        args = dict(intent=self.intent,manifest=self.manifest,original=self.original,
            operation_directory=Path('/secured/op'),barrier=self.barrier,native_unit='native.service',
            initial=prior,initial_sockets=sockets,authorities=self.authorities,
            observe_authorities=lambda:self.authorities,verify_exclusion=lambda:True,
            read_pre_stop=lambda _:self.fail('sample'),read_unit=self.read_unit,
            recovery_entry_sha256=digest(self.records['held-apply']),
            recovery_switch_sha256=digest(self.records['held-switch-forward']),
            recovery_group_stop_sha256=digest(group),
            recovery_group_start_sha256=digest(self.records['service-group-start-forward']))
        M.bind_bootstrap_continuity(**args)
        with self.assertRaises(Hold):
            M.bind_bootstrap_continuity(**dict(args,recovery_group_start_sha256='0'*64))
        self.park('accounting')
        with self.assertRaises(Hold):
            M.bind_bootstrap_continuity(**args)

    def test_active_recovery_requires_exact_action_without_native_terminal(self):
        prior,sockets = dict(self.live),dict(self.sockets)
        self.switch('forward','apply',100)
        self.records['intent']=dict(self.original)
        self.enterContext(patch.object(WriterBarrier,'sealed',return_value=True))
        self.enterContext(patch.object(WriterBarrier,'successor_entered',return_value=False))
        action = self.records['native-start-forward']
        identity=M.ControlProcessIdentity(100,self.live['native'].invocation)
        args = dict(intent=self.intent,manifest=self.manifest,original=self.original,
            operation_directory=Path('/secured/op'),barrier=self.barrier,native_unit='native.service',
            initial=prior,initial_sockets=sockets,authorities=self.authorities,
            observe_authorities=lambda:self.authorities,verify_exclusion=lambda:True,
            read_pre_stop=lambda _:self.fail('sample'),read_unit=self.read_unit,
            recovery_entry_sha256=digest(self.records['held-apply']),
            recovery_switch_sha256=digest(self.records['held-switch-forward']),
            recovery_group_stop_sha256=digest(self.records['service-group-stop-forward']),
            recovery_group_start_sha256=digest(self.records['service-group-start-forward']),
            recovery_group_terminal_sha256=digest(self.records['service-group-started-forward']),
            recovery_native_start_sha256=digest(action),recovery_native_identity=identity)
        with self.assertRaises(Hold):
            M.bind_bootstrap_continuity(**args)
        del self.records['native-started-forward']
        M.bind_bootstrap_continuity(**args)
        for change in (dict(recovery_native_identity=replace(identity,pid=500)),
                       dict(recovery_native_start_sha256='a'*64),dict(recovery_group_terminal_sha256=None),
                       dict(recovery_group_terminal_sha256='a'*64),dict(recovery_group_start_sha256=None)):
            with self.assertRaises(Hold):
                M.bind_bootstrap_continuity(**dict(args,**change))

    def test_transient_child_must_exit_before_accepting_terminal(self):
        self.switch('forward','apply',100)
        original=self.live['accounting']
        self.live['accounting']=replace(original,processes=original.processes+(2222,))
        with patch.object(M,'sleep'),self.assertRaises(Hold):
            self.verify('apply')
        def completed(_):
            self.live['accounting']=original
        with patch.object(M,'sleep',side_effect=completed) as sleeper:
            self.verify('apply')
            sleeper.assert_called_once()
        self.live['accounting']=replace(original,invocation='f'*32)
        with patch.object(M,'sleep',side_effect=AssertionError),self.assertRaises(Hold):
            self.verify('apply')

    def test_forward_rollback_and_restarted_owner(self):
        self.switch('forward','apply',100)
        self.value = replace(self.value,accounting_epoch='f'*64,accounting_baseline='c'*64,
            accounting_gap_sha256=None,release_sha256='3'*64,predecessor_invocation=self.live['native'].invocation)
        self.switch('rollback','rollback',200)
        self.verify('apply')
        self.launch('accounting',800)
        with self.assertRaises(Hold):
            self.verify('rollback')

    def test_unplanned_start_during_stopped_interval(self):
        self.stop()
        self.launch('native',800)
        with self.assertRaises(Hold):
            self.verify()

    def test_reject_unplanned_service_stop(self):
        self.stop()
        self.park('control')
        with self.assertRaises(Hold):
            self.verify()

    def test_live_cgroup_or_corrupt_stop(self):
        self.stop()
        self.members.return_value=(75,)
        with self.assertRaises(Hold):
            self.verify()
        self.members.return_value=()
        self.records['native-stop-forward']['manager']['main_pid']=700
        with self.assertRaises(Hold):
            self.verify()

    def test_reject_noncanonical_native_stop_receipt(self):
        self.stop()
        self.records['native-stopped-forward']['receipt']['custody_sha256'] = '9'*64
        with self.assertRaisesRegex(Hold,'stopped'):
            self.verify()

    def test_reject_noncanonical_service_terminal_and_extra_unit(self):
        self.switch('forward','apply',100)
        terminal = self.records['service-group-started-forward']
        terminal['receipt']['operation_sha256'] = '9'*64
        with self.assertRaisesRegex(Hold,'group'):
            self.verify()
        terminal['receipt']['operation_sha256'] = self.intent.operation_sha256
        terminal['states']['control'].append(dict(terminal['states']['control'][0],unit='control.socket',pid=0))
        with self.assertRaisesRegex(Hold,'group'):
            self.verify()

    def test_reject_noncanonical_native_start_receipt(self):
        self.switch('forward','apply',100)
        self.records['native-started-forward']['receipt']['selection_sha256'] = '9'*64
        with self.assertRaisesRegex(Hold,'start'):
            self.verify()

    def test_socket_job_and_invocation_drift_refuse(self):
        self.switch('forward','apply',100)
        current = self.sockets['custody'][0]
        self.sockets['custody'] = (replace(current,job='77'),)
        with self.assertRaisesRegex(Hold,'unit'):
            self.verify()
        self.sockets['custody'] = (replace(current,invocation='d'*32),)
        with self.assertRaisesRegex(Hold,'replacement'):
            self.verify()

    def test_inverse_socket_job_refuses(self):
        self.switch('forward','apply',100)
        self.value = replace(self.value,accounting_epoch='f'*64,accounting_baseline='c'*64,
            accounting_gap_sha256=None,release_sha256='3'*64,
            predecessor_invocation=self.live['native'].invocation)
        self.switch('rollback','rollback',200)
        current = self.sockets['publisher'][0]
        self.sockets['publisher'] = (replace(current,job='88'),)
        with self.assertRaisesRegex(Hold,'unit'):
            self.verify('rollback')

    def test_socket_enrollment_order_and_terminal_schema_refuse(self):
        self.switch('forward','apply',100)
        terminal = self.records['service-group-started-forward']
        custody,publisher = terminal['states']['custody'],terminal['states']['publisher']
        custody[1],publisher[1] = publisher[1],custody[1]
        with self.assertRaisesRegex(Hold,'group'):
            self.verify()
        custody[1],publisher[1] = publisher[1],custody[1]
        terminal['schema'] = 'uif.foo-isolation-service-started/0'
        with self.assertRaisesRegex(Hold,'group'):
            self.verify()
