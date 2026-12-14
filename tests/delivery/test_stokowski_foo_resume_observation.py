"""Real framed Unix exchange, mocked existing authenticated Accounting boundary."""
import asyncio
from dataclasses import asdict,replace
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from uif import stokowski_foo_resume_observation as observation
from uif.handoff_store import Hold,digest,wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_activity import NativeHeldActivity
from uif.stokowski_foo_held_cutover import HeldReservation
from uif.stokowski_foo_independent_health import BoundedReadTrace
from uif.stokowski_foo_isolated_hold import InertUnavailableHold,IsolatedUnavailableReservation,Unavailable


class ResumeObservationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.socket=self.root/'probe.sock';self.path=self.root/'enrollment.json'
        self.projects=('ANQR','CIX','CQ','Cloud','OffMenu','UIF');self.paused=self.projects
        self.native=ControlProcessIdentity(os.getpid(),'a'*32)
        self.probe=ControlProcessIdentity(os.getpid()+1,'b'*32)
        self.pins={key:str(index)*64 for index,key in enumerate(('claim_sha256','fence_sha256','journal_sha256',
            'replay_fence_sha256','owner_sha256','workspace_sha256','original_sha256'),1)}
        self.hold=InertUnavailableHold('forward',IsolatedUnavailableReservation(
            '00000000-0000-4000-8000-000000000001','UIF-1',Unavailable('attempt'),'investigate','failed',
            None,Unavailable('error'),**self.pins))
        self.reservations=(HeldReservation(self.pins['fence_sha256'],self.pins['claim_sha256'],
            self.pins['journal_sha256'],self.pins['replay_fence_sha256']),)
        self.manager=SimpleNamespace(orchestrators={'UIF':SimpleNamespace(_uif_isolated_unavailable_holds={self.hold.reservation.issue_id:self.hold})})
        self.selection=dict(unit='native.service',release_sha256='3'*64,launcher_sha256='a'*64)
        self.profile=dict(schema='uif.foo-resume-observation-enrollment/1',installation_sha256='1'*64,
            operation_sha256='2'*64,release_sha256='3'*64,selection_sha256=digest(self.selection),
            custody_sha256=digest(dict(projects=self.projects,reservations=[asdict(r) for r in self.reservations])),
            continuation_sha256='5'*64,deployment_sha256='6'*64,
            destination=dict(repository='maldous/uif',unit='native.service',selection_path='/selection',
                receipt_root='/receipts',entry_path='/launcher'),accounting_path='/accounting',accounting_sha256='7'*64,
            native_uid=1000,probe_uid=0,probe_unit='probe.service',socket=str(self.socket),projects=list(self.projects))
        self.path.write_bytes(wire(self.profile))
        self.bracket=False;self.events=[];self.effects=0;self.scope=True;self.drift=False
        self.enterContext(patch.object(observation,'protected_record',side_effect=lambda path:
            self.selection if str(path)=='/selection' else self.profile))
        self.enterContext(patch.object(observation,'bind_control_systemd_identity',
            side_effect=lambda unit:lambda:self.native if unit=='native.service' else self.probe))
        self.enterContext(patch.object(observation,'_role',side_effect=lambda identity,uid:identity()))
        self.enterContext(patch.object(observation,'_peer',side_effect=lambda peer,uid,identity:identity()))
        self.enterContext(patch.object(observation,'bind_native_resume_sample',return_value=self.sample))
        self.enterContext(patch.object(observation,'read_inert_unavailable_hold',return_value=self.hold))
        self.enterContext(patch.object(observation.HeldNativeLoop,'_retry_rows',return_value=()))
        self.enterContext(patch.object(observation.HeldNativeLoop,'_settled_rows',return_value=((),())))
        self.enterContext(patch.object(observation,'bind_foo_accounted_read_trace',return_value=self.trace))
        self.serve=observation.bind_probe_resume_observer(enrollment_path=self.path,
            enrollment_sha256=digest(self.profile),verify_scope=lambda:self.scope,clock=lambda:100)
        self.reader=observation.bind_native_resume_observer(manager=self.manager,loop=asyncio.get_running_loop(),
            enrollment_path=self.path,enrollment_sha256=digest(self.profile),read_reservations=lambda:self.reservations,
            read_custody=lambda issue:self.pins,verify_scope=lambda:self.scope,clock=lambda:100)

    def sample(self):
        self.assertIs(asyncio.get_running_loop(),self.loop)
        self.events.append('sample-in-bracket' if self.bracket else 'sample-after-bracket')
        return NativeHeldActivity('1'*64,'3'*64,'2'*64,100,self.paused,0,0,self.native,'8'*64)

    def trace(self,sample,continuation,deployment):
        self.events.append('before');self.bracket=True
        selected,pin=sample()
        self.bracket=False;self.events.append('after')
        trace=BoundedReadTrace(pin,continuation,deployment,selected,0,False,'9'*64)
        if self.drift:
            self.paused=('CIX',)
        return trace,'a'*64,'b'*64,0,self.effects

    def exchange(self):
        errors=[]
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
            listener.bind(str(self.socket));listener.listen(1)
            def server():
                try:
                    peer,_=listener.accept();self.serve(peer)
                except BaseException as error:
                    errors.append(error)
            worker=Thread(target=server);worker.start()
            try:
                return self.reader()
            finally:
                worker.join(timeout=3)
                self.assertFalse(worker.is_alive())
                self.socket.unlink(missing_ok=True)
                self.server_errors=errors

    async def test_paused_and_resumed_samples_measured_inside_independent_bracket(self):
        self.loop=asyncio.get_running_loop()
        before=self.exchange()
        self.assertEqual(before.paused_projects,self.projects)
        self.assertEqual(self.events,['before','sample-in-bracket','after','sample-after-bracket'])
        self.assertEqual(before.accounting_epoch,'a'*64);self.assertEqual(before.accounting_baseline,'b'*64)
        self.assertEqual(before.reservations,self.reservations)
        self.assertEqual(self.server_errors,[])
        self.events=[];self.paused=tuple(p for p in self.projects if p!='UIF')
        after=self.exchange()
        self.assertEqual(after.paused_projects,self.paused)
        self.assertEqual(after.accounting_epoch,before.accounting_epoch)
        self.assertEqual(self.events,['before','sample-in-bracket','after','sample-after-bracket'])

    async def test_effect_or_pause_drift_is_never_clean_observation(self):
        self.loop=asyncio.get_running_loop();self.effects=1
        with self.assertRaises(Hold):
            self.exchange()
        self.assertTrue(self.server_errors)
        self.effects=0;self.drift=True
        with self.assertRaises(Hold):
            self.exchange()

    async def test_claim_change_or_wrong_user_pause_refuses(self):
        self.loop=asyncio.get_running_loop();self.paused=('CIX',)
        with self.assertRaises(Hold):
            self.exchange()
        self.assertTrue(self.server_errors)
        self.paused=self.projects;self.reservations=()
        with self.assertRaises(Hold):
            self.exchange()

    async def test_shared_helper_keeps_ordinary_all_paused_and_forward_resume_separate(self):
        from uif import stokowski_foo_held_activity as activity
        arguments=dict(manager=self.manager,destination=object(),installation_sha256='1'*64,
            operation_sha256='2'*64,selection_sha256='4'*64,verify_exclusion=lambda:True)
        with patch.object(activity,'_bind_native_sample',return_value='reader') as bind:
            self.assertEqual(activity.bind_native_held_sample(**arguments),'reader')
            self.assertIsNone(bind.call_args.kwargs['resume_projects'])
            self.assertEqual(activity.bind_native_resume_sample(**arguments,projects=self.projects),'reader')
            self.assertEqual(bind.call_args.kwargs['resume_projects'],self.projects)
            self.assertEqual(bind.call_args.kwargs['isolated_direction'],'forward')
        with self.assertRaises(Hold):
            activity.bind_native_resume_sample(**arguments,projects=('UIF',))

    async def test_selected_release_drift_refuses_before_contacting_probe(self):
        self.loop=asyncio.get_running_loop()
        self.selection['release_sha256']='0'*64
        with self.assertRaisesRegex(Hold,'selection'):
            self.reader()
        self.assertFalse(self.events)
