"""Mocked manager starts joined to real protected stop and switch test originals."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import test_stokowski_foo_isolation_stop_owner as stop_fixtures
from uif.handoff_store import Hold,digest,wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_isolation_start_owner import (
    NativeStartController,bind_foo_isolation_start_owner,_start_native_unit,
)


class NativeStartOwnerTests(TestCase):
    stop = stop_fixtures.NativeStopOwnerTests.stop
    bind_issuer = stop_fixtures.NativeStopOwnerTests.bind_issuer
    manager_stop = stop_fixtures.NativeStopOwnerTests.manager_stop
    bind_owner = stop_fixtures.NativeStopOwnerTests.bind_owner
    issuer = stop_fixtures.NativeStopOwnerTests.issuer

    def setUp(self):
        stop_fixtures.NativeStopOwnerTests.setUp(self)
        self.issuer().apply()
        self.start_calls = []
        self.start_lost = False
        self.selection_ok = self.listening = True
        self.active = None
        self.start_profile = dict(schema='uif.foo-isolation-native-start/1',role='native',
            installation_sha256=self.intent.installation_sha256,operation_sha256=self.intent.operation_sha256,
            intent_sha256=digest(asdict(self.intent)),
            original_sha256=digest(json.loads((self.directory/'intent.json').read_bytes())),
            manifest_sha256='6'*64,writer_barrier_sha256=self.barrier.pin,
            stop_enrollment_sha256=digest(self.profile),native_unit=self.unit,control_group=self.group,
            projects=list(self.projects),directions={direction:dict(destination=dict(repository='maldous/uif',
                unit=self.unit,selection_path=str(self.directory/'selection.json'),
                receipt_root=str(self.directory/'receipts'),entry_path=str(self.directory/(direction+'-launch.py'))),
                launcher_sha256=('1' if direction=='forward' else '2')*64) for direction in ('forward','rollback')})
        self.start_enrollment = self.directory/'start-enrollment.json'
        self.start_enrollment.write_bytes(wire(self.start_profile));self.start_enrollment.chmod(0o600)
        self.enterContext(patch('uif.stokowski_foo_isolation_start_owner.protected_record',
            side_effect=lambda path:json.loads(Path(path).read_bytes())))
        self.enterContext(patch('uif.stokowski_foo_isolation_start_owner.os.getresuid',return_value=(0,0,0)))
        self.switch_pin = self.make_switch('forward')
        self.start_owner = self.bind_start()
        self.owner = self.bind_owner(observe_start=lambda *a:self.start_owner.observe_start(*a))

    def make_switch(self,direction):
        original = json.loads((self.directory/'intent.json').read_bytes())
        selection = dict(unit=self.unit,mode='normal',
            release_sha256=self.intent.successor_release_sha256 if direction=='forward' else self.intent.inverse_release,
            launcher_sha256=self.start_profile['directions'][direction]['launcher_sha256'])
        (self.directory/'selection.json').write_bytes(wire(selection))
        held = json.loads((self.directory/('held-apply.json' if direction=='forward' else 'held-rollback.json')).read_bytes())
        stop_receipt = self.owner.observe_stop(self.intent.operation_sha256,direction,digest(held))
        reader = original['isolated_readers'][direction]
        record = dict(schema='uif.foo-isolation-switch/1',direction=direction,
            operation_sha256=self.intent.operation_sha256,original_sha256=digest(original),
            intent_sha256=self.start_profile['intent_sha256'],manifest_sha256='6'*64,
            stop_entry_sha256=digest(held),stop_receipt_sha256=digest(stop_receipt),
            predecessor_invocation=held['predecessor_invocation'],binding_sha256=reader['binding_sha256'],
            checkpoint_sha256=reader['checkpoint_sha256'],selection_sha256=digest(selection),
            release_sha256=selection['release_sha256'])
        path = self.directory/('held-switch-'+direction+'.json');path.write_bytes(wire(record));path.chmod(0o600)
        return digest(record)

    def manager_start(self,unit):
        self.assertEqual(unit,self.unit)
        selected = json.loads((self.directory/'selection.json').read_bytes())
        direction = 'forward' if selected['release_sha256']==self.intent.successor_release_sha256 else 'rollback'
        self.assertTrue((self.directory/('native-start-'+direction+'.json')).exists())
        self.start_calls.append(direction)
        pid,invocation = (200,'b'*32) if direction=='forward' else (300,'c'*32)
        self.state = replace(self.state,main_pid=pid,invocation=invocation,active_state='active',
                             sub_state='running',control_group=self.group,processes=(pid,))
        self.active = (ControlProcessIdentity(pid,invocation),'d'*64,selected['launcher_sha256'])
        if self.start_lost:
            raise TimeoutError

    def bind_start(self,**overrides):
        args = dict(enrollment_path=self.start_enrollment,enrollment_sha256=digest(self.start_profile),
            intent=self.intent,manifest_sha256='6'*64,operation_directory=self.directory,barrier=self.barrier,
            verify_installer_exclusion=lambda:self.excluded,verify_persistent_exclusion=lambda *a:self.persistent,
            read_reservations=lambda:self.reservations,observe_stop=lambda *a:self.owner.observe_stop(*a),
            verify_selected=lambda *a:self.selection_ok,verify_observer_ready=lambda *a:self.listening,
            controller=NativeStartController(lambda u,g:self.state,self.manager_start,lambda d:self.active))
        return bind_foo_isolation_start_owner(**(args|overrides))

    def test_lost_start_ack_reconstructs_original_and_never_resends(self):
        self.start_lost = True
        with self.assertRaises(TimeoutError):
            self.start_owner.start('forward',self.switch_pin)
        self.assertFalse((self.directory/'native-started-forward.json').exists())
        self.start_owner = self.bind_start()
        result = self.start_owner.observe_start(self.intent.operation_sha256,'forward',self.switch_pin)
        self.assertEqual(result['invocation'],'b'*32)
        self.assertTrue((self.directory/'native-started-forward.json').exists())
        with self.assertRaisesRegex(Hold,'replay'):
            self.start_owner.start('forward',self.switch_pin)
        self.assertEqual(self.start_calls,['forward'])

    def test_forward_receipt_remains_readable_after_lost_inverse_start_ack(self):
        forward = self.start_owner.start('forward',self.switch_pin)
        self.evidence = replace(self.evidence,predecessor_invocation='b'*32,
            release_sha256=self.intent.successor_release_sha256,accounting_epoch='f'*64,
            accounting_baseline='e'*64,accounting_gap_sha256=None)
        self.issuer().rollback()
        inverse_pin = self.make_switch('rollback')
        self.start_lost = True
        with self.assertRaises(TimeoutError):
            self.start_owner.start('rollback',inverse_pin)
        self.start_owner = self.bind_start()
        self.assertEqual(self.start_owner.observe_start(self.intent.operation_sha256,'rollback',inverse_pin)['invocation'],'c'*32)
        self.assertEqual(self.start_owner.observe_start(self.intent.operation_sha256,'forward',self.switch_pin),forward)
        self.assertEqual(self.start_calls,['forward','rollback'])

    def test_selection_or_observer_not_ready_refuses_without_start_action(self):
        self.listening = False
        with self.assertRaisesRegex(Hold,'observer'):
            self.start_owner.start('forward',self.switch_pin)
        self.listening = True;self.selection_ok = False
        with self.assertRaisesRegex(Hold,'selection'):
            self.start_owner.start('forward',self.switch_pin)
        self.assertFalse((self.directory/'native-start-forward.json').exists())
        self.assertFalse(self.start_calls)

    def test_live_or_ambiguous_old_unit_cannot_be_started(self):
        self.state = replace(self.state,active_state='activating',sub_state='start',control_pid=101)
        with self.assertRaisesRegex(Hold,'not_stopped'):
            self.start_owner.start('forward',self.switch_pin)
        self.assertFalse(self.start_calls)

    def test_wrong_fresh_identity_or_launcher_cannot_receive_receipt(self):
        self.start_lost = True
        with self.assertRaises(TimeoutError):
            self.start_owner.start('forward',self.switch_pin)
        original = self.active
        for active in ((ControlProcessIdentity(100,'b'*32),original[1],original[2]),
                       (ControlProcessIdentity(200,'a'*32),original[1],original[2]),
                       (original[0],original[1],'0'*64)):
            self.active = active
            with self.assertRaisesRegex(Hold,'identity'):
                self.start_owner.observe_start(self.intent.operation_sha256,'forward',self.switch_pin)
        self.assertFalse((self.directory/'native-started-forward.json').exists())
        self.assertEqual(self.start_calls,['forward'])

    def test_custody_or_exclusion_drift_blocks_start_and_observation(self):
        self.persistent = False
        with self.assertRaisesRegex(Hold,'exclusion'):
            self.start_owner.start('forward',self.switch_pin)
        self.assertFalse(self.start_calls)
        self.persistent = True
        self.start_owner.start('forward',self.switch_pin)
        self.reservations = ()
        with self.assertRaisesRegex(Hold,'claims'):
            self.start_owner.observe_start(self.intent.operation_sha256,'forward',self.switch_pin)

    def test_default_start_uses_one_manager_bounded_fixed_native_command(self):
        with patch('uif.stokowski_foo_isolation_start_owner.subprocess.run',side_effect=TimeoutError) as effect:
            with self.assertRaises(TimeoutError):
                _start_native_unit(self.unit)
            effect.assert_called_once()
            self.assertEqual(effect.call_args.args[0],('/usr/bin/systemctl','start','--job-mode=fail',self.unit))
            self.assertNotIn('timeout',effect.call_args.kwargs)

    def test_controller_alias_and_switch_tamper_refused_before_effect(self):
        from functools import partial
        with self.assertRaisesRegex(Hold,'ports'):
            self.bind_start(controller=NativeStartController(partial(self.manager_start),self.manager_start,
                                                            lambda d:self.active))
        path = self.directory/'held-switch-forward.json'
        row = json.loads(path.read_bytes());row['selection_sha256'] = '0'*64
        path.write_bytes(wire(row))
        with self.assertRaisesRegex(Hold,'original'):
            self.start_owner.start('forward',self.switch_pin)
        self.assertFalse(self.start_calls)
        self.assertFalse((self.directory/'native-start-forward.json').exists())
