"""Exercise the operation boundary with real file originals and no manager effects."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif import stokowski_foo_isolation_listener as listener
from uif import stokowski_foo_isolation_switch as switch


class TransferTests(TestCase):
    def setUp(self):
        self.events = []
        self.lifetime = self.enterContext(ExitStack())
        self.ready = {}
        self.group = SimpleNamespace(stop=self.call('stop', {'stopped':True}),
            start=self.call('restart', {'started':True}), reconcile_start=self.call('read services', {'started':True}))
        self.files = SimpleNamespace(apply_files=self.call('files', True))

    def call(self, label, result):
        def action(*args):
            self.events.append(label)
            return result
        return action

    @contextmanager
    def observer(self, cold):
        self.events.append('listen')
        self.cold = cold
        try:
            yield lambda: True
        finally:
            self.events.append('closed')

    def start(self, direction, pin):
        self.events.append('native')
        self.assertEqual(self.ready[direction][0], pin)
        self.assertTrue(self.ready[direction][1]())
        self.cold(object())

    def apply(self, direction='forward', **kwargs):
        prior = self.ready['forward'][2] if direction == 'rollback' else None
        switch._transfer(direction=direction, pin='1'*64, group=self.group, files=self.files,
            lifetime=self.lifetime, listener=self.observer, ready=self.ready,
            start=kwargs.get('start',self.start), startup_server=self.call('answered', None),
            previous=prior)

    def test_observer_survives_until_authenticated_inverse_stop(self):
        self.apply()
        forward = ['stop','files','listen','restart','read services','native','answered']
        self.assertEqual(self.events,forward)
        self.apply('rollback')
        self.assertEqual(self.events,forward+['stop','closed']+forward[1:])
        self.lifetime.close()
        self.assertEqual(self.events[-1],'closed')

    def test_authenticated_refusal_propagates_without_restarting(self):
        def refused_start(direction, pin):
            self.events.append('native')
            self.cold(object())
        with self.assertRaisesRegex(Hold, 'native_refused'):
            switch._transfer(direction='forward', pin='1'*64, group=self.group, files=self.files,
                lifetime=self.lifetime, listener=self.observer, ready=self.ready,
                start=refused_start, startup_server=lambda _: (_ for _ in ()).throw(Hold('native_refused')),
                previous=None)
        self.assertEqual(self.events.count('native'),1)
        self.assertNotIn('closed',self.events)

    def test_delayed_authenticated_completion_waits_for_event_not_elapsed_time(self):
        entered = Event()
        release = Event()
        returned = Event()
        errors = []

        def delayed_start(direction, pin):
            self.events.append('native')
            def serve():
                try:
                    self.cold(object())
                except Exception as exc:
                    errors.append(exc)
            Thread(target=serve, daemon=True).start()

        def run():
            try:
                switch._transfer(direction='forward', pin='1'*64, group=self.group, files=self.files,
                    lifetime=self.lifetime, listener=self.observer, ready=self.ready,
                    start=delayed_start,
                    startup_server=lambda _: (entered.set(), release.wait()), previous=None)
            except Exception as exc:
                errors.append(exc)
            finally:
                returned.set()

        runner = Thread(target=run, daemon=True)
        runner.start()
        self.assertTrue(entered.wait(1))
        self.assertFalse(returned.is_set())
        release.set()
        self.assertTrue(returned.wait(1))
        runner.join()
        self.assertFalse(errors)

    def test_native_lifecycle_exit_unblocks_pending_cold_exchange(self):
        started = Event()
        returned = Event()
        errors = []
        exit_read, exit_write = os.pipe()
        native = ControlProcessIdentity(7101, 'a'*32)

        def start(direction, pin):
            self.events.append('native')
            started.set()
            return {'invocation': native.invocation}

        def run():
            try:
                switch._transfer(direction='forward', pin='1'*64, group=self.group, files=self.files,
                    lifetime=self.lifetime, listener=self.observer, ready=self.ready, start=start,
                    startup_server=lambda _: self.fail('cold server must not complete'), previous=None,
                    observe_native=lambda: native)
            except Exception as exc:
                errors.append(exc)
            finally:
                returned.set()

        with patch.object(switch.os, 'pidfd_open', return_value=exit_read):
            runner = Thread(target=run, daemon=True)
            runner.start()
            self.assertTrue(started.wait(1))
            os.write(exit_write, b'x')
            self.assertTrue(returned.wait(1))
            runner.join()
        os.close(exit_write)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], Hold)
        self.assertEqual(str(errors[0]), 'foo_switch_native_exit')

    def test_failure_at_each_stage_never_advances(self):
        for name,attr,last in [(self.group,'stop','stop'),(self.files,'apply_files','files'),
                               (self.group,'start','restart'),(self.group,'reconcile_start','read services')]:
            self.events.clear()
            def lost(*args):
                self.events.append(last)
                raise TimeoutError()
            with patch.object(name,attr,lost), self.assertRaises(TimeoutError):
                self.apply()
            self.assertEqual(self.events[-1],last)
            self.assertEqual(self.events.count(last),1)
            self.assertNotIn('native',self.events)

    def test_no_unit_can_replace_an_anchor_or_observer(self):
        services = dict(custody=dict(unit='custody.service',socket_units=['custody.socket']))
        units = {role:dict(unit=role+'.service',socket_units=[])
                 for role in ('native','authority','standby','custody')}
        units['custody']['socket_units'] = [dict(unit='custody.socket')]
        plan = dict(directions=dict(predecessor=dict(units=units)))
        switch._units(plan,services,{},'observer.service')
        for change in (dict(unit='authority.service'),dict(socket_units=[])):
            with patch.dict(services['custody'],change), self.assertRaises(Hold):
                switch._units(plan,services,{},'observer.service')
        with self.assertRaises(Hold):
            switch._units(plan,services,{},'custody.service')

    def test_native_cgroup_residue_blocks_placement(self):
        state = SimpleNamespace(active_state='inactive',sub_state='dead',main_pid=0,
            control_pid=0,processes=(21,),invocation='',job='')
        with patch.object(switch,'_read_native_unit', return_value=state), self.assertRaises(Hold):
            switch._stopped(dict(native_unit='native.service',control_group='/x'), 'a'*32)

    def test_handoff_is_readable_without_allowing_replacement(self):
        target = Path(self.enterContext(TemporaryDirectory()))/'handoff.json'
        record = {'schema':'test-original'}
        real = os.fstat
        def rooted(fd):
            return SimpleNamespace(**{key:getattr(real(fd),key) for key in ('st_mode','st_dev','st_ino')},
                                   st_uid=0)
        with patch.object(listener.os,'getresuid',return_value=(0,)*3), \
                patch.object(listener.os,'fstat',rooted), \
                patch.object(listener,'protected_record',side_effect=lambda path:json.loads(path.read_bytes())):
            with self.assertRaises(Hold):
                listener._publish(target, record, lambda:False)
            self.assertFalse(target.exists())
            listener._publish(target,record,lambda:True)
            self.assertEqual(target.stat().st_mode & 0o777,0o444)
            with self.assertRaises(FileExistsError):
                listener._publish(target,{},lambda:True)
            self.assertEqual(target.read_bytes(),wire(record))


class PlacedContinuationTests(TestCase):
    """Bind the real continuation closure; mock only its already-tested owners."""
    def setUp(self):
        from dataclasses import asdict
        from unittest.mock import Mock
        from uif.handoff_store import digest
        from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation
        from uif.stokowski_foo_isolated_startup import IsolatedStartupOwners
        from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
        self.digest = digest
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.operation = self.root/'operation'; self.operation.mkdir()
        self.events=[]; self.reloaded=False; self.records={}; self.on_listen=lambda:None
        self.projects=('ANQR','CIX','CQ','Cloud','OffMenu','UIF')
        self.reservations=(HeldReservation('a'*64,'b'*64,'c'*64,'d'*64),)
        custody=digest(dict(projects=self.projects,reservations=[asdict(r) for r in self.reservations]))
        self.intent=HeldOverlayIntent('1'*64,'2'*64,'3'*64,'a'*32,'4'*64,custody,'5'*64)
        self.manifest='6'*64; self.control=SimpleNamespace(enrollment_sha256='7'*64,read_successor=lambda:None)
        self.original=dict(successor_control_sha256=self.control.enrollment_sha256,
            manifest=self.manifest,held_intent_sha256=digest(asdict(self.intent)))
        self.save(self.operation/'intent.json',self.original)
        self.stop=dict(predecessor_invocation='a'*32)
        self.save(self.operation/'held-apply.json',self.stop)
        self.stop_receipt=dict(stopped=True,entry_sha256=digest(self.stop),custody_sha256=custody)
        self.barrier=SimpleNamespace(read_immutable_seal_evidence=lambda *a:SimpleNamespace(manifest_sha256=self.manifest),
            sealed=Mock(return_value=True),successor_entered=Mock(return_value=False))
        self.owners={}; self.layouts={}
        for direction,target,release in (('forward','forward','3'*64),('rollback','inverse','5'*64)):
            folder=self.root/target
            checkpoint=folder/'checkpoint.json'; reader=folder/'readers/native.json'
            row=dict(selection_sha256='8'*64)
            binding=SimpleNamespace(path=reader,pin=digest(row),row=row,barrier=self.barrier,
                units=('native.service','probe.service','observer.service'))
            self.save(reader,row); self.save(checkpoint,{'checkpoint':direction})
            owner=IsolatedStartupOwners(checkpoint,digest(self.records[checkpoint]),binding,
                lambda:None,lambda _:None,lambda:self.reservations,lambda *a:True)
            self.owners[direction]=owner
            sites={role:folder/'roles'/(role+'.json') for role in switch.ROLES}
            members={str(checkpoint):{'sha256':owner.checkpoint_sha256},str(reader):{'sha256':binding.pin}}
            members.update({str(path):{'sha256':'9'*64} for path in sites.values()})
            self.layouts[target]=dict(roles={role:dict(startup=str(path),readers=[str(reader)] if role=='native' else [])
                for role,path in sites.items()},members=members,release_sha256=release)
        owner=self.owners['forward']
        self.marker=dict(schema='uif.foo-isolation-switch/1',operation_sha256=self.intent.operation_sha256,
            direction='forward',manifest_sha256=self.manifest,intent_sha256=digest(asdict(self.intent)),
            original_sha256=digest(self.original),predecessor_invocation=self.stop['predecessor_invocation'],
            stop_entry_sha256=digest(self.stop),stop_receipt_sha256=digest(self.stop_receipt),
            binding_sha256=owner.binding.pin,checkpoint_sha256=owner.checkpoint_sha256,
            release_sha256='3'*64,selection_sha256='8'*64)
        self.marker_pin=digest(self.marker)
        self.save(self.operation/'held-switch-forward.json',self.marker)
        self.save(self.operation/'service-group-stop-forward.json',{'group':'protected stop'})
        native=dict(stop_enrollment_sha256='e'*64,original_sha256=digest(self.original),
                    native_unit='native.service',control_group='/native',projects=list(self.projects))
        self.stop_profile=dict(native); self.stop_pin=digest(self.stop_profile)
        native['stop_enrollment_sha256']=self.stop_pin
        self.save(self.root/'native.json',native)
        services=dict(roles={},native_unit='native.service')
        self.save(self.root/'services.json',services)
        self.save(self.root/'control.json',dict(operation_sha256=self.intent.operation_sha256,device=1,inode=2,gid=3))
        self.save(self.root/'stop.json',self.stop_profile)
        self.profile=dict(schema='uif.foo-isolation-switch-owner/1',installation_sha256='1'*64,
            operation_sha256='4'*64,intent_sha256=digest(asdict(self.intent)),manifest_sha256=self.manifest,
            original_sha256=digest(self.original),observer_unit='observer.service',target_roots=['/targets'],
            artifact_roots=['/artifacts'],peer_gid=1000,effective_plan_sha256='f'*64,
            **{key:dict(path=str(self.root/filename),sha256=digest(self.records[self.root/filename]))
               for key,filename in (('native_start','native.json'),('services','services.json'),('control_directory','control.json'))})
        self.save(self.root/'profile.json',self.profile)
        self.plan=dict(installation_sha256='1'*64,manifest_sha256=self.manifest,directions=self.layouts)
        self.identity=ControlProcessIdentity(os.getpid(),'b'*32)
        self.files=SimpleNamespace(apply_files=Mock(side_effect=AssertionError('must not replace files')),
                                   verify_files=Mock(return_value=True))
        self.group=SimpleNamespace(stop=Mock(side_effect=AssertionError('must not stop twice')),
            reconcile_stop=Mock(side_effect=self.reconcile_stop),start=Mock(side_effect=self.group_start),
            reconcile_start=Mock(return_value={'started':True}))
        self.artifacts=SimpleNamespace(verify_reviewed_packages=Mock(return_value=True),
            verify_effective_state=Mock(side_effect=self.effective))
        self.lifetime=self.enterContext(ExitStack())
        patches=dict(protected_record=lambda p:self.records[Path(p)],_plan=lambda _:self.plan,_read=lambda *a:b'plan',
            _units=lambda *a:None,bind_control_systemd_identity=lambda _:lambda:self.identity,
            validate_isolation_entry=lambda *a,**k:None,_stopped=Mock(return_value=True),
            bind_foo_isolation_stop_owner=lambda **k:SimpleNamespace(stop=Mock(),observe_stop=lambda *a:self.stop_receipt),
            bind_foo_isolation_start_owner=self.bind_start,bind_foo_isolation_file_switch=lambda **k:self.files,
            bind_foo_isolation_service_owner=self.bind_group,verify_staged_control=lambda **k:None,
            HeldReadBinding=lambda **k:self.owners['forward'].binding,publish_resume_inputs=Mock(),
            serve_switch_observers=self.observers)
        for name,value in patches.items(): self.enterContext(patch.object(switch,name,value))
        self.enterContext(patch.object(switch.os,'getresuid',return_value=(0,0,0)))
        self.ports=self.bind()

    def save(self,path,row):
        self.records[path]=row
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(wire(row))

    def bind(self,**more):
        return switch.bind_foo_isolation_switch(enrollment_path=self.root/'profile.json',
            enrollment_sha256=self.digest(self.profile),stop_enrollment_path=self.root/'stop.json',
            stop_enrollment_sha256=self.stop_pin,lifetime=self.lifetime,serve_coupled_owner=lambda **k:None,
            intent=self.intent,manifest_path=self.root/'manifest',manifest_sha256=self.manifest,
            effective_plan_path=self.root/'plan',effective_plan_sha256='f'*64,operation_directory=self.operation,
            forward_owners=self.owners['forward'],rollback_owners=self.owners['rollback'],artifacts=self.artifacts,
            verify_installer_exclusion=lambda:True,verify_persistent_exclusion=lambda *a:True,
            read_reservations=lambda:self.reservations,successor_control=self.control,projects=self.projects,**more)

    def bind_group(self,**options): self.group_options=options; return self.group
    def bind_start(self,**options): self.start_options=options; return SimpleNamespace(start=self.native_start,observe_start=getattr(self,'native_observer',lambda *a:None))
    def reconcile_stop(self):
        self.group_options['read_switch_intent']()
        self.group_options['read_prior_stop']()
        return {'stopped':True}
    def effective(self,intent,original,direction):
        self.events.append('effective '+direction)
        self.assertTrue(self.reloaded,'effective manager read before reviewed reload')
        return True
    def group_start(self):
        self.events.append('group start original')
        self.save(self.operation/'service-group-start-forward.json',{'entered':True})
        self.events.append('reload'); self.reloaded=True
        self.assertTrue(self.group_options['verify_reloaded']())
        return {'started':True}
    def native_start(self,direction,pin):
        self.events.append('native start')
        self.assertTrue(self.start_options['verify_selected'](self.intent,self.manifest,direction,self.marker))
        self.assertTrue(self.start_options['verify_observer_ready'](self.intent,self.manifest,direction,pin))
        self.cold(object())
    @contextmanager
    def observers(self,**options):
        self.events.append('listen')
        self.assertIs(options['verify_existing'],True)
        self.cold=options['startup_server']
        self.on_listen()
        yield lambda:True
    def continue_placed(self,**changes):
        arguments=dict(intent=self.intent,manifest=self.manifest,pin=self.marker_pin,startup_server=lambda _:None)
        arguments.update(changes)
        return self.ports['continue_placed'](**arguments)

    def test_continues_only_listener_and_first_starts_without_effective_before_reload(self):
        self.continue_placed()
        self.assertEqual(self.events,['listen','group start original','reload','effective forward','native start','effective forward'])
        self.files.apply_files.assert_not_called(); self.group.stop.assert_not_called()
        switch.publish_resume_inputs.assert_called_once()
        self.assertIs(switch.publish_resume_inputs.call_args.kwargs['verify_existing'],True)
        self.group.start.assert_called_once(); self.group.reconcile_start.assert_called_once()
        self.files.verify_files.assert_called_with('forward')

    def test_any_entered_start_rollback_resume_or_dangling_symlink_refuses(self):
        for name in ('service-group-start-forward.json','service-group-started-forward.json',
                     'native-start-forward.json','native-started-forward.json','held-rollback.json',
                     'held-switch-rollback.json','native-stop-rollback.json','held-resume.json',
                     '.service-start-incomplete','.native-start-incomplete'):
            with self.subTest(name=name):
                leaf=self.operation/name; leaf.symlink_to(self.operation/'absent')
                with self.assertRaisesRegex(Hold,'already_entered'): self.continue_placed()
                leaf.unlink()
        self.group.start.assert_not_called(); self.assertEqual(self.events,[])

    def test_wrong_marker_scope_or_unplaced_files_refuse(self):
        with self.assertRaises(Hold): self.continue_placed(pin='0'*64)
        with self.assertRaises(Hold): self.continue_placed(manifest='0'*64)
        self.marker['selection_sha256']='0'*64
        with self.assertRaises(Hold): self.continue_placed()
        self.marker['selection_sha256']='8'*64
        self.files.verify_files.return_value=False
        with self.assertRaises(Hold): self.continue_placed()
        self.assertEqual(self.events,[]); self.group.start.assert_not_called()

    def test_existing_resume_input_mismatch_or_listener_import_failure_never_starts(self):
        with patch.object(switch,'publish_resume_inputs',side_effect=Hold('mismatched existing input')):
            with self.assertRaises(Hold): self.continue_placed()
        with patch.object(switch,'serve_switch_observers',side_effect=ModuleNotFoundError('missing module')):
            with self.assertRaises(ModuleNotFoundError): self.continue_placed()
        self.assertFalse((self.operation/'service-group-start-forward.json').exists())
        self.group.start.assert_not_called(); self.group.stop.assert_not_called(); self.files.apply_files.assert_not_called()

    def test_rechecks_for_start_and_file_drift_after_listeners_open(self):
        self.on_listen=lambda:self.save(self.operation/'native-start-forward.json',{})
        with self.assertRaisesRegex(Hold,'already_entered'): self.continue_placed()
        self.group.start.assert_not_called()

    def test_lost_group_start_ack_cannot_be_retried_by_fresh_binding(self):
        def lost():
            self.group_start()
            raise TimeoutError('ack lost')
        self.group.start.side_effect=lost
        with self.assertRaises(TimeoutError): self.continue_placed()
        self.ports=self.bind()
        with self.assertRaisesRegex(Hold,'already_entered'): self.continue_placed()
        self.assertEqual(self.events.count('group start original'),1)

    def test_custody_seal_stop_and_review_fail_closed_before_listening(self):
        for owner, attribute, value in ((self.barrier,'sealed',False),
                (self.barrier,'successor_entered',True), (self.group,'reconcile_stop',{'stopped':False}),
                (self.artifacts,'verify_reviewed_packages',False)):
            with self.subTest(attribute=attribute):
                with patch.object(owner,attribute,return_value=value), self.assertRaises(Hold):
                    self.continue_placed()
        with patch.object(switch,'_stopped',return_value=False), self.assertRaises(Hold):
            self.continue_placed()
        previous=self.reservations; self.reservations=()
        with self.assertRaises(Hold): self.continue_placed()
        self.reservations=previous
        self.assertEqual(self.events,[]); self.group.start.assert_not_called()

    def test_forward_file_change_during_listener_setup_blocks_first_start(self):
        self.on_listen=lambda:setattr(self.files.verify_files,'return_value',False)
        with self.assertRaisesRegex(Hold,'placed_preflight'): self.continue_placed()
        self.group.start.assert_not_called()

    def enable_repair(self):
        from unittest.mock import Mock
        group_record={'entered':'approved original group start'}
        self.save(self.operation/'service-group-start-forward.json',group_record)
        self.repair=SimpleNamespace(verify=Mock(return_value=True),group_start_sha256=self.digest(group_record))
        self.reloaded=True
        self.files.verify_files.side_effect=AssertionError('original launcher hashes cannot verify a repair')
        self.group.start.side_effect=AssertionError('must not enter group start again')
        self.group.reconcile_stop.side_effect=AssertionError('repaired group is already active')
        def reconcile():
            self.events.append('reconcile existing')
            self.assertTrue(self.group_options['verify_files']())
            self.assertTrue(self.group_options['verify_reloaded']())
            return {'started':True}
        self.group.reconcile_start.side_effect=reconcile
        self.ports=self.bind(repair=self.repair)

    def test_repair_reconciles_existing_group_and_only_starts_native(self):
        self.enable_repair()
        self.continue_placed()
        self.assertEqual(self.events.count('native start'),1)
        self.assertIn('listen',self.events)
        self.assertIn('reconcile existing',self.events)
        self.assertNotIn('reload',self.events)
        self.assertNotIn('group start original',self.events)
        self.files.apply_files.assert_not_called(); self.files.verify_files.assert_not_called()
        self.group.start.assert_not_called(); self.group.stop.assert_not_called()
        self.group.reconcile_stop.assert_not_called()
        self.assertIs(switch.publish_resume_inputs.call_args.kwargs['verify_existing'],True)

    def test_repair_rejects_stop_restore_and_unplaced_switch(self):
        self.enable_repair()
        for name in ('stop','restore','switch'):
            with self.subTest(name=name):
                with self.assertRaisesRegex(Hold,'repair_scope'):
                    self.ports[name](self.intent,self.manifest,self.marker_pin,lambda _:None)
        self.assertEqual(self.events,[]); self.group.reconcile_start.assert_not_called()

    def test_repair_requires_exact_group_original_and_approved_verifier(self):
        self.enable_repair()
        self.repair.verify.return_value=False
        with self.assertRaisesRegex(Hold,'repair'): self.continue_placed()
        self.repair.verify.return_value=True
        self.save(self.operation/'service-group-start-forward.json',{'entered':'another original'})
        with self.assertRaisesRegex(Hold,'repair'): self.continue_placed()
        self.group.reconcile_start.assert_not_called(); self.assertEqual(self.events,[])

    def test_repair_refuses_incomplete_active_group_and_effective_state(self):
        self.enable_repair()
        self.group.reconcile_start.side_effect=None
        self.group.reconcile_start.return_value={'started':False}
        with self.assertRaises(Hold): self.continue_placed()
        self.events.clear()
        self.artifacts.verify_effective_state.side_effect=None
        self.artifacts.verify_effective_state.return_value=False
        with self.assertRaises(Hold): self.continue_placed()
        self.assertNotIn('listen',self.events)

    def test_repair_rejects_native_start_rollback_and_resume_records(self):
        self.enable_repair()
        for name in ('native-start-forward.json','native-started-forward.json','held-rollback.json',
                     'service-group-stop-rollback.json','held-resume.json','service-group-start-rollback.json'):
            with self.subTest(name=name):
                path=self.operation/name; path.symlink_to(self.operation/'absent')
                with self.assertRaisesRegex(Hold,'already_entered'): self.continue_placed()
                path.unlink()
        self.assertEqual(self.events,[])

    def test_repair_native_start_lost_ack_is_never_replayed(self):
        self.enable_repair()
        def lost(direction,pin):
            self.save(self.operation/'native-start-forward.json',{'entered':True})
            self.events.append('native entered')
            raise TimeoutError('lost first start reply')
        with patch.object(self,'native_start',lost):
            self.ports=self.bind(repair=self.repair)
            with self.assertRaises(TimeoutError): self.continue_placed()
            self.ports=self.bind(repair=self.repair)
            with self.assertRaisesRegex(Hold,'already_entered'): self.continue_placed()
        self.assertEqual(self.events.count('native entered'),1)
        self.group.start.assert_not_called(); self.files.apply_files.assert_not_called()

    def test_repair_drift_after_listener_setup_and_running_native_refuse(self):
        self.enable_repair()
        with patch.object(switch,'_stopped',return_value=False), self.assertRaises(Hold):
            self.continue_placed()
        self.assertNotIn('listen',self.events)
        self.events.clear()
        self.on_listen=lambda:self.save(self.operation/'service-group-start-forward.json',{'different':'original'})
        with self.assertRaisesRegex(Hold,'repair'): self.continue_placed()
        self.assertNotIn('native start',self.events)
        self.group.start.assert_not_called()

    def enable_reattachment(self):
        from unittest.mock import Mock
        self.enable_repair()
        native=dict(self.records[self.root/'native.json'],directions={'forward':{'launcher_sha256':'c'*64}})
        self.save(self.root/'native.json',native)
        self.profile['native_start']['sha256']=self.digest(native)
        self.save(self.root/'profile.json',self.profile)
        old=dict(schema='uif.foo-isolation-native-stop-action/2',operation_sha256=self.intent.operation_sha256,
            direction='forward',entry_sha256=self.digest(self.stop),invocation=self.stop['predecessor_invocation'],
            unit='native.service',control_group='/native',enrollment_sha256=self.stop_pin,manager={'main_pid':111})
        self.save(self.operation/'native-stop-forward.json',old)
        self.native_action=dict(schema='uif.foo-isolation-native-start-action/1',
            operation_sha256=self.intent.operation_sha256,direction='forward',entry_sha256=self.marker_pin,
            enrollment_sha256=self.profile['native_start']['sha256'],stop_entry_sha256=self.digest(self.stop),
            stop_receipt_sha256=self.digest(self.stop_receipt),unit='native.service',previous_pid=111,
            previous_invocation=self.stop['predecessor_invocation'],launcher_sha256='c'*64)
        self.save(self.operation/'native-start-forward.json',self.native_action)
        self.terminal=dict(schema='uif.foo-isolation-service-started/1',action_sha256=self.repair.group_start_sha256,
            states={'active':'verified by existing group observer'},receipt=dict(
                operation_sha256=self.intent.operation_sha256,started=True,action_sha256=self.repair.group_start_sha256))
        self.save(self.operation/'service-group-started-forward.json',self.terminal)
        self.live=SimpleNamespace(active_state='active',sub_state='running',main_pid=222,control_pid=0,
            processes=(222,),control_group='/native',invocation='d'*32,job='')
        self.enterContext(patch.object(switch,'_read_native_unit',side_effect=lambda *a:self.live))
        self.native_observer=Mock(side_effect=lambda *a:self.events.append('native observe'))
        self.ports=self.bind(repair=self.repair)

    def observe_forward(self,**changes):
        values=dict(operation=self.intent.operation_sha256,direction='forward',entry_pin=self.marker_pin)
        values.update(changes)
        return self.ports['observe_start'](**values)

    def test_repaired_live_native_rebinds_only_readers_then_uses_existing_observer(self):
        self.enable_reattachment()
        terminal=self.records[self.operation/'service-group-started-forward.json'].copy()
        self.observe_forward()
        self.assertEqual(self.events.count('listen'),1)
        self.assertEqual(self.events[-1],'native observe')
        self.assertEqual(self.records[self.operation/'service-group-started-forward.json'],terminal)
        self.group.start.assert_not_called(); self.group.stop.assert_not_called()
        self.group.reconcile_stop.assert_not_called(); self.files.apply_files.assert_not_called()
        self.files.verify_files.assert_not_called()
        self.assertNotIn('reload',self.events); self.assertNotIn('native start',self.events)
        with self.assertRaisesRegex(Hold,'reattach_cold_refused'): self.cold(object())
        self.observe_forward()
        self.assertEqual(self.events.count('listen'),1)
        self.assertEqual(self.native_observer.call_count,2)

    def test_reattach_requires_existing_group_terminal_before_reconciliation(self):
        self.enable_reattachment()
        del self.records[self.operation/'service-group-started-forward.json']
        with self.assertRaises((Hold,KeyError)): self.observe_forward()
        self.group.reconcile_start.assert_not_called()
        self.assertNotIn('listen',self.events); self.native_observer.assert_not_called()

    def test_reattach_rejects_changed_action_or_group_terminal_and_no_live_native(self):
        self.enable_reattachment()
        self.native_action['previous_pid']=333
        with self.assertRaisesRegex(Hold,'native_original'): self.observe_forward()
        self.native_action['previous_pid']=111
        self.terminal['action_sha256']='0'*64
        with self.assertRaisesRegex(Hold,'group_terminal'): self.observe_forward()
        self.terminal['action_sha256']=self.repair.group_start_sha256
        self.live.active_state='inactive'
        with self.assertRaisesRegex(Hold,'native_running'): self.observe_forward()
        self.assertNotIn('listen',self.events); self.native_observer.assert_not_called()

    def test_reattach_refuses_wrong_operation_pin_or_later_transition(self):
        self.enable_reattachment()
        with self.assertRaisesRegex(Hold,'reattach_operation'): self.observe_forward(operation='0'*64)
        with self.assertRaises(Hold): self.observe_forward(entry_pin='0'*64)
        self.save(self.operation/'held-resume.json',{})
        with self.assertRaisesRegex(Hold,'already_entered'): self.observe_forward()
        self.assertNotIn('listen',self.events); self.native_observer.assert_not_called()

    def test_reattach_will_not_publish_or_attach_after_repair_revocation(self):
        self.enable_reattachment()
        self.repair.verify.return_value=False
        with self.assertRaisesRegex(Hold,'repair'): self.observe_forward()
        self.assertNotIn('listen',self.events); self.native_observer.assert_not_called()

    def test_reattach_refuses_native_identity_change_while_listeners_open(self):
        self.enable_reattachment()
        self.on_listen=lambda:setattr(self.live,'invocation','e'*32)
        with self.assertRaisesRegex(Hold,'reattach_changed'): self.observe_forward()
        self.native_observer.assert_not_called(); self.group.start.assert_not_called()

    def test_existing_native_terminal_does_not_install_new_handlers(self):
        self.enable_reattachment()
        self.save(self.operation/'native-started-forward.json',{'terminal':'existing'})
        self.observe_forward()
        self.assertEqual(self.events,['native observe'])
        self.group.reconcile_start.assert_not_called()

    def test_ordinary_observation_never_uses_repair_reattachment(self):
        self.enable_reattachment()
        self.ports=self.bind()
        self.observe_forward()
        self.assertEqual(self.events,['native observe'])
        self.group.reconcile_start.assert_not_called()
