"""Mocked manager effects only; durable records use real private test files."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch, Mock

import test_stokowski_foo_isolation_issuer as fixtures
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_held_cutover import HeldReservation, HeldReadback, custody_sha256
from uif.stokowski_foo_isolation_stop_owner import (
    NativeStopController, NativeUnitState, bind_foo_isolation_stop_owner,
    _read_native_unit, _stop_native_unit,
)


class NativeStopOwnerTests(TestCase):
    stop = fixtures.IsolationIssuerTests.stop
    bind_issuer = fixtures.IsolationIssuerTests.bind

    def setUp(self):
        fixtures.IsolationIssuerTests.setUp(self)
        self.reservations = (HeldReservation('1'*64,'2'*64,'3'*64,'4'*64),)
        custody = digest(dict(projects=self.projects,reservations=[asdict(r) for r in self.reservations]))
        self.intent = replace(self.intent,predecessor_invocation='a'*32,custody_sha256=custody)
        self.bindings['intent'] = self.intent
        self.evidence = replace(self.evidence,predecessor_invocation='a'*32,custody_sha256=custody)
        path = self.directory/'intent.json'
        original = json.loads(path.read_bytes()); original['held_intent_sha256'] = digest(asdict(self.intent))
        path.write_bytes(wire(original))
        self.unit = 'enrolled-native.service'
        self.group = '/system.slice/enrolled-native.service'
        self.state = NativeUnitState(self.unit,'a'*32,'active','running',100,0,self.group,(100,101),'control-group',True,'no',90000000,'')
        self.profile = dict(schema='uif.foo-isolation-native-stop/1',role='native',
            installation_sha256=self.intent.installation_sha256,operation_sha256=self.intent.operation_sha256,
            intent_sha256=digest(asdict(self.intent)),original_sha256=digest(original),manifest_sha256='6'*64,
            writer_barrier_sha256=self.barrier.pin,native_unit=self.unit,control_group=self.group,
            projects=list(self.projects),directions={'forward':{'invocation':'a'*32},
                'rollback':{'invocation_source':'forward-start-original'}})
        self.enrollment = self.directory/'native-enrollment.json'
        self.enrollment.write_bytes(wire(self.profile)); self.enrollment.chmod(0o600)
        self.controller_calls = []
        self.lost = False
        self.survivor = False
        self.change_claims = False
        self.starts = {}
        self.enterContext(patch('uif.stokowski_foo_isolation_stop_owner.protected_record',
                                side_effect=lambda p:json.loads(Path(p).read_bytes())))
        self.enterContext(patch('uif.stokowski_foo_isolation_stop_owner.os.getresuid',return_value=(0,0,0)))
        self.owner = self.bind_owner()

    def manager_stop(self,unit):
        self.assertEqual(unit,self.unit)
        self.assertTrue((self.directory/'held-apply.json').exists())
        self.controller_calls.append(unit)
        self.state = replace(self.state,active_state='inactive',sub_state='dead',main_pid=0,
                             processes=(101,) if self.survivor else ())
        if self.change_claims:
            self.reservations = ()
        if self.lost:
            raise TimeoutError

    def bind_owner(self,**overrides):
        arguments = dict(enrollment_path=self.enrollment,enrollment_sha256=digest(self.profile),
            intent=self.intent,manifest_sha256='6'*64,operation_directory=self.directory,barrier=self.barrier,
            verify_installer_exclusion=lambda:self.excluded,
            verify_persistent_exclusion=lambda *a:self.persistent,read_reservations=lambda:self.reservations,
            observe_start=lambda op,d,pin:self.starts.get(pin),
            controller=NativeStopController(lambda unit,group:self.state,self.manager_stop))
        return bind_foo_isolation_stop_owner(**(arguments | overrides))

    def issuer(self):
        return self.bind_issuer(stop=self.owner.stop,observe_stop=self.owner.observe_stop,
                               read_successor_invocation=lambda:'b'*32)

    def test_entered_stop_native_only_lost_reply_reconstruction_never_replays(self):
        self.lost = True
        with self.assertRaises(TimeoutError):
            self.issuer().apply()
        self.assertTrue((self.directory/'native-stop-forward.json').exists())
        self.assertFalse((self.directory/'native-stopped-forward.json').exists())
        self.owner = self.bind_owner()
        receipt = self.issuer().reconcile_apply()
        self.assertTrue(receipt['stopped'])
        self.assertTrue((self.directory/'native-stopped-forward.json').exists())
        with self.assertRaisesRegex(Hold,'replay'):
            self.owner.stop(self.intent,'6'*64,'forward',receipt['entry_sha256'])
        self.assertEqual(self.controller_calls,[self.unit])

    def test_wrong_invocation_exclusion_claims_and_original_refuse_before_manager(self):
        self.state = replace(self.state,invocation='c'*32)
        with self.assertRaisesRegex(Hold,'invocation'):
            self.issuer().apply()
        self.assertFalse((self.directory/'native-stop-forward.json').exists())
        self.assertEqual(self.controller_calls,[])

    def test_surviving_descendant_keeps_original_unsettled(self):
        self.survivor = True
        with self.assertRaisesRegex(Hold,'not_stopped'):
            self.issuer().apply()
        with self.assertRaisesRegex(Hold,'not_stopped'):
            self.issuer().reconcile_apply()
        self.assertFalse((self.directory/'native-stopped-forward.json').exists())
        self.assertEqual(self.controller_calls,[self.unit])

    def test_changed_claims_after_effect_holds_original_without_replay(self):
        self.change_claims = True
        with self.assertRaisesRegex(Hold,'claims'):
            self.issuer().apply()
        self.assertTrue((self.directory/'native-stop-forward.json').exists())
        self.assertFalse((self.directory/'native-stopped-forward.json').exists())
        self.assertEqual(self.controller_calls,[self.unit])

    def test_persistent_exclusion_is_required_before_and_after_observation(self):
        self.issuer().apply()
        self.persistent = False
        with self.assertRaisesRegex(Hold,'exclusion'):
            self.issuer().reconcile_apply()
        self.assertEqual(self.controller_calls,[self.unit])

    def test_unentered_stop_and_changed_enrollment_refuse(self):
        self.barrier.sealed_value = True
        with self.assertRaises(FileNotFoundError):
            self.owner.stop(self.intent,'6'*64,'forward','0'*64)
        self.profile['native_unit'] = 'another-role.service'
        self.enrollment.write_bytes(wire(self.profile))
        with self.assertRaises(Hold):
            self.owner.stop(self.intent,'6'*64,'forward','0'*64)
        self.assertFalse(self.controller_calls)

    def test_inverse_uses_exact_authenticated_forward_start_original(self):
        self.issuer().apply()
        original = json.loads((self.directory/'intent.json').read_bytes())
        forward = dict(schema='uif.foo-isolation-switch/1',direction='forward',
            operation_sha256=self.intent.operation_sha256,original_sha256=digest(original),
            intent_sha256=digest(asdict(self.intent)),manifest_sha256='6'*64,
            release_sha256=self.intent.successor_release_sha256,selection_sha256='1'*64,
            predecessor_invocation=self.intent.predecessor_invocation,
            binding_sha256=original['isolated_readers']['forward']['binding_sha256'],
            checkpoint_sha256=original['isolated_readers']['forward']['checkpoint_sha256'],
            stop_entry_sha256=digest(json.loads((self.directory/'held-apply.json').read_bytes())),
            stop_receipt_sha256=digest(json.loads((self.directory/'native-stopped-forward.json').read_bytes())['receipt']))
        path = self.directory/'held-switch-forward.json'; path.write_bytes(wire(forward)); path.chmod(0o600)
        self.starts[digest(forward)] = dict(operation_sha256=self.intent.operation_sha256,direction='forward',
            entry_sha256=digest(forward),invocation='b'*32,
            **{key:forward[key] for key in ('release_sha256','selection_sha256','binding_sha256',
                'checkpoint_sha256','stop_entry_sha256','stop_receipt_sha256')})
        self.state = replace(self.state,invocation='b'*32,active_state='active',sub_state='running',
                             main_pid=200,processes=(200,201))
        self.evidence = replace(self.evidence,predecessor_invocation='b'*32,
            release_sha256=self.intent.successor_release_sha256,accounting_epoch='f'*64,
            accounting_baseline='e'*64,accounting_gap_sha256=None)
        self.issuer().rollback()
        self.assertEqual(self.controller_calls,[self.unit,self.unit])
        receipt = self.issuer().reconcile_rollback()
        self.assertEqual(receipt['predecessor_invocation'],'b'*32)

    def test_default_controller_uses_fixed_manager_commands_only(self):
        fields = dict(Id=self.unit,LoadState='loaded',ActiveState='active',SubState='running',
            MainPID='100',ControlPID='0',InvocationID='a'*32,ControlGroup=self.group,KillMode='control-group',
            SendSIGKILL='yes',Restart='no',TimeoutStopUSec='1min 30s',Job='')
        with patch('uif.stokowski_foo_isolation_stop_owner.subprocess.check_output',
                   return_value='\n'.join(k+'='+v for k,v in fields.items())) as show, \
             patch('uif.stokowski_foo_isolation_stop_owner._processes',return_value=(100,101)), \
             patch('uif.stokowski_foo_isolation_stop_owner.subprocess.run') as effect:
            self.assertEqual(_read_native_unit(self.unit,self.group),self.state)
            _stop_native_unit(self.unit)
            self.assertEqual(effect.call_args.args[0],('/usr/bin/systemctl','stop','--job-mode=fail',self.unit))
            self.assertEqual(show.call_args.args[0][2],self.unit)

    def test_lost_ack_followed_by_unaccounted_restart_is_not_a_stop_receipt(self):
        self.lost = True
        with self.assertRaises(TimeoutError):
            self.issuer().apply()
        self.state = replace(self.state,invocation='c'*32,active_state='active',sub_state='running',
                             main_pid=300,processes=(300,))
        with self.assertRaisesRegex(Hold,'not_stopped'):
            self.issuer().reconcile_apply()
        self.assertFalse((self.directory/'native-stopped-forward.json').exists())
        self.assertEqual(self.controller_calls,[self.unit])

    def test_controller_effect_cannot_alias_an_observer(self):
        from functools import partial
        with self.assertRaisesRegex(Hold,'ports'):
            self.bind_owner(controller=NativeStopController(partial(self.manager_stop),self.manager_stop))
        self.assertFalse(self.controller_calls)

    def test_mixed_mode_only_main_pid_stops_and_pins_manager_policy(self):
        self.state = replace(self.state,kill_mode='mixed',processes=(100,))
        receipt = self.issuer().apply()
        self.assertTrue(receipt['stopped'])
        action = json.loads((self.directory/'native-stop-forward.json').read_bytes())
        self.assertEqual(action['schema'],'uif.foo-isolation-native-stop-action/2')
        self.assertEqual(action['manager']['policy'],dict(kill_mode='mixed',send_sigkill=True,
                                                         restart='no',timeout_stop_usec=90000000))
        self.assertEqual(action['manager']['processes'],[100])
        self.assertEqual(self.controller_calls,[self.unit])

    def test_mixed_descendant_or_control_job_refuses_before_action(self):
        initial = self.state
        for changed in (dict(kill_mode='mixed'),dict(kill_mode='mixed',processes=(100,),control_pid=101),
                        dict(kill_mode='mixed',processes=(100,),job='42'),
                        dict(send_sigkill=False),dict(restart='always'),dict(timeout_stop_usec=91000000)):
            with self.subTest(changed=changed):
                self.state = replace(initial,**changed)
                with self.assertRaises(Hold):
                    if not (self.directory/'held-apply.json').exists():
                        self.issuer().apply()
                    else:
                        # Reuse the already entered held original, without
                        # creating another operation after pre-effect refusal.
                        held = json.loads((self.directory/'held-apply.json').read_bytes())
                        self.owner.stop(self.intent,'6'*64,'forward',digest(held))
                self.assertFalse((self.directory/'native-stop-forward.json').exists())
                self.assertFalse(self.controller_calls)

    def test_manager_or_invocation_drift_before_send_refuses(self):
        initial = self.state
        for changed in (replace(initial,kill_mode='mixed',processes=(100,)),
                        replace(initial,invocation='c'*32)):
            reads = 0
            def read(unit,group):
                nonlocal reads
                reads += 1
                return initial if reads == 1 else changed
            self.owner = self.bind_owner(controller=NativeStopController(read,self.manager_stop))
            if not (self.directory/'held-apply.json').exists():
                with self.assertRaises(Hold):
                    self.issuer().apply()
            else:
                held = json.loads((self.directory/'held-apply.json').read_bytes())
                with self.assertRaises(Hold):
                    self.owner.stop(self.intent,'6'*64,'forward',digest(held))
            self.assertFalse((self.directory/'native-stop-forward.json').exists())
            self.assertFalse(self.controller_calls)

    def test_changed_policy_after_stop_does_not_create_receipt(self):
        self.state = replace(self.state,kill_mode='mixed',processes=(100,))
        def drift(unit):
            self.manager_stop(unit)
            self.state = replace(self.state,kill_mode='control-group')
        self.owner = self.bind_owner(controller=NativeStopController(lambda u,g:self.state,drift))
        with self.assertRaisesRegex(Hold,'not_stopped'):
            self.issuer().apply()
        self.assertTrue((self.directory/'native-stop-forward.json').exists())
        self.assertFalse((self.directory/'native-stopped-forward.json').exists())
        self.assertEqual(self.controller_calls,[self.unit])

    def test_stop_client_covers_ninety_second_manager_window_without_retry(self):
        with patch('uif.stokowski_foo_isolation_stop_owner.subprocess.run',
                   side_effect=TimeoutError) as effect:
            with self.assertRaises(TimeoutError):
                _stop_native_unit(self.unit)
            effect.assert_called_once()
            self.assertEqual(effect.call_args.kwargs['timeout'],120)
