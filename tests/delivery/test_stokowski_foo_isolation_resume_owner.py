"""Offline Native-loop resume tests, with socket pairs and mocked credentials."""
import asyncio
from dataclasses import asdict,replace
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import threading
from unittest import IsolatedAsyncioTestCase
from unittest.mock import ANY,Mock,patch

from uif import stokowski_foo_isolation_resume_owner as resume
from uif.handoff_store import Hold,digest,wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_cutover import HeldOverlayIntent,HeldReadback,HeldReservation,custody_sha256
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint


class NativeResumeOwnerTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.operation = self.root/'operation';self.operation.mkdir(mode=0o700)
        self.journal = self.root/'native-journal';self.journal.mkdir(mode=0o700)
        self.projects = ('ANQR','CIX','CQ','Cloud','OffMenu','UIF')
        self.paused = set(self.projects)
        self.native = ControlProcessIdentity(os.getpid(),'a'*32)
        self.caller = ControlProcessIdentity(os.getpid()+100,'b'*32)
        self.loop = asyncio.get_running_loop()
        self.resume_calls = []
        self.raise_after_effect = False
        self.stopped = resume.NativeUserStop(4,False)
        self.scope = True
        self.row = HeldReadback('1'*64,'3'*64,'a'*32,100,self.projects,0,0,
            (HeldReservation('4'*64,'5'*64,'6'*64,'7'*64),),'8'*64,'9'*64,0,0,'c'*64,'d'*64)
        self.intent = HeldOverlayIntent('1'*64,'2'*64,'3'*64,'f'*32,
            sha256(b'operation').hexdigest(),custody_sha256(self.row),'e'*64)
        test = self
        class Manager:
            orchestrators = dict.fromkeys(test.projects)
            pool = type('Pool',(),{'paused':test.paused,'is_paused':lambda _,name:name in test.paused})()
            def resume(self,project):
                test.assertIs(asyncio.get_running_loop(),test.loop)
                test.resume_calls.append(project)
                test.paused.remove(project)
                if test.raise_after_effect:
                    raise TimeoutError
        self.manager = Manager()
        self.profile = dict(schema='uif.foo-isolation-native-resume-owner/1',installation_sha256='1'*64,
            operation_sha256=self.intent.operation_sha256,intent_sha256=digest(asdict(self.intent)),
            manifest_sha256='0'*64,original_sha256='1'*64,selection_sha256='2'*64,control_sha256='3'*64,
            projects=list(self.projects),native_uid=1000,native_unit='native.service',installer_unit='installer.service',
            journal_directory=str(self.journal),user_stop_generation=4)
        self.path = self.root/'resume-owner.json';self.path.write_bytes(wire(self.profile))
        self.entry = dict(schema='uif.foo-isolated-resume/1',operation_sha256=self.intent.operation_sha256,
            original_sha256='1'*64,manifest_sha256='0'*64,control_sha256='3'*64,selection_sha256='2'*64,
            stop_entry_sha256='4'*64,switch_entry_sha256='5'*64,custody_sha256=self.intent.custody_sha256,
            retained=dict(invocation='a'*32,accounting_epoch='8'*64,accounting_baseline='9'*64,
                retained_projection_sha256='c'*64,settlements_sha256='d'*64,
                reservations_sha256=digest([asdict(r) for r in self.row.reservations])))
        (self.operation/'held-resume.json').write_bytes(wire(self.entry));(self.operation/'held-resume.json').chmod(0o600)
        self.enterContext(patch.object(resume,'protected_record',side_effect=lambda p:json.loads(p.read_bytes())))
        self.enterContext(patch.object(resume.os,'getresuid',return_value=(1000,1000,1000)))
        self.auth = self.enterContext(patch.object(resume,'_peer',side_effect=lambda peer,uid,observe:observe()))
        self.receiver = self.bind()

    def bind(self,**overrides):
        args = dict(manager=self.manager,loop=self.loop,enrollment_path=self.path,enrollment_sha256=digest(self.profile),
            intent=self.intent,manifest_sha256='0'*64,
            read_activity_on_loop=lambda deadline:replace(self.row,paused_projects=tuple(sorted(self.paused))),
            read_user_stop_on_loop=lambda:self.stopped,verify_scope_on_loop=lambda entry:self.scope,
            observe_native=lambda:self.native,observe_installer=lambda:self.caller,clock=lambda:101)
        return resume.bind_native_isolation_resume_owner(**(args|overrides))

    async def invoke(self,action,entry=None,lose_reply=False,deadline=None,event=False):
        entry = self.entry if entry is None else entry
        request = dict(schema=resume.SCHEMA,action=action,operation_sha256=self.intent.operation_sha256,
            manifest_sha256='0'*64,entry_sha256=digest(entry),entry=entry,challenge='6'*64)
        if event:
            request['event_protocol'] = True
        else:
            request['deadline_ns'] = int((resume.monotonic()+12 if deadline is None else deadline)*1_000_000_000)
        client,server = socket.socketpair()
        client.settimeout(3)
        try:
            if lose_reply:
                client.close()
            task = asyncio.create_task(asyncio.to_thread(self.receiver,server,wire(request),request))
            if lose_reply:
                with self.assertRaises(BrokenPipeError):
                    await task
                return None
            # On a rejected request the receiver closes its socket and the
            # client sees EOF; the actual Hold is delivered by the handler task.
            data = await asyncio.to_thread(client.recv,16384)
            await task
            return json.loads(data)['value']
        finally:
            client.close();server.close()

    async def test_guarded_resume_before_admission_is_local_and_one_use(self):
        from uif.stokowski_cloudflare import launcher
        from uif import stokowski_foo_retirement_fence as fence
        from uif import stokowski_foo_writer_barrier as writers
        cls = type(self.manager)
        cls.resume = launcher._guard_native_resume(cls.resume)
        self.receiver = self.bind()
        with patch.object(writers, 'guard_send', side_effect=Hold('foo_writer_successor_missing')) as guard:
            with self.assertRaisesRegex(Hold, 'successor_missing'):
                self.manager.resume('UIF')
            await self.invoke('resume',lose_reply=True)
            self.assertEqual(guard.call_count, 1)
            self.assertIsNone(launcher._isolated_resume_check.get())
            with self.assertRaisesRegex(Hold, 'successor_missing'), fence.shared_retirement_fence():
                self.fail('writer admitted')
            with self.assertRaisesRegex(Hold, 'successor_missing'):
                self.manager.resume('UIF')
            await self.invoke('observe')
            with self.assertRaisesRegex(Hold, 'replay'):
                await self.invoke('resume')
            self.assertEqual(self.resume_calls, ['UIF'])

    async def test_guarded_transition_never_authorizes_another_manager_or_toggle(self):
        from uif.stokowski_cloudflare import launcher
        from uif import stokowski_foo_writer_barrier as writers
        cls = type(self.manager)
        original = cls.resume
        toggle = launcher._guard_native_resume(original, toggle=True)
        def inside(manager, project):
            with self.assertRaisesRegex(Hold, 'transition'):
                cls().resume(project)
            with self.assertRaisesRegex(Hold, 'transition'):
                manager.resume(project)
            with self.assertRaisesRegex(Hold, 'successor_missing'):
                toggle(manager,project)
            with self.assertRaisesRegex(Hold, 'successor_missing'):
                manager.resume('Other')
            return original(manager,project)
        cls.resume = launcher._guard_native_resume(inside)
        self.receiver = self.bind()
        with patch.object(writers,'guard_send',side_effect=Hold('foo_writer_successor_missing')):
            await self.invoke('resume')
        self.assertEqual(self.resume_calls,['UIF'])
        self.assertIsNone(launcher._isolated_resume_check.get())

    async def test_pause_read_does_not_call_waiting_loop_or_replay_resume(self):
        await self.invoke('resume')
        with patch.object(resume.asyncio,'run_coroutine_threadsafe',side_effect=AssertionError('loop reentry')):
            self.assertEqual(await self.invoke('pauses'),
                             dict(invocation=self.native.invocation,paused_projects=list(self.projects[:-1])))
            self.paused.add('UIF')
            with self.assertRaisesRegex(Hold,'pause_changed'):
                await self.invoke('pauses')
            self.paused.remove('UIF')
            next(self.journal.glob('native-isolation-resumed-*')).unlink()
            with self.assertRaises(FileNotFoundError):
                await self.invoke('pauses')
        self.assertEqual(self.resume_calls,['UIF'])

    async def test_pause_read_reports_all_paused_successor_without_changing_refusal(self):
        await self.invoke('resume')
        self.paused.add('UIF')
        with patch.object(resume, 'record_diagnostic') as diagnostic:
            with self.assertRaisesRegex(Hold, 'foo_isolation_pause_changed'):
                await self.invoke('pauses')
        diagnostic.assert_called_once_with(
            'native', 'resume', 'hold', 'resume_pause_expected_successor_all_paused', ANY,
            operation=self.intent.operation_sha256, error=ANY)
        self.assertEqual(self.resume_calls, ['UIF'])

    async def test_repaused_diagnostic_is_emitted_with_safe_operation_only(self):
        from uif import stokowski_diagnostics as diagnostics
        await self.invoke('resume')
        self.paused.add('UIF')
        with patch.object(diagnostics, '_SEEN', diagnostics.OrderedDict()), \
             self.assertLogs('uif.native.observation', level='INFO') as logs:
            with self.assertRaisesRegex(Hold, 'foo_isolation_pause_changed'):
                await self.invoke('pauses', event=True)
        self.assertEqual(len(logs.records), 1)
        event = json.loads(logs.records[0].getMessage())
        self.assertEqual(event['operation'], self.intent.operation_sha256)
        self.assertEqual(event['reason'], 'resume_pause_expected_successor_all_paused')
        self.assertEqual(set(event), {'event', 'role', 'stage', 'operation', 'outcome',
                                     'reason', 'elapsed_ms', 'exception_class'})
        self.assertEqual(self.resume_calls, ['UIF'])

    async def test_pause_client_empty_reply_is_observed_as_eof_without_changing_hold(self):
        peer = Mock()
        peer.__enter__ = Mock(return_value=peer)
        peer.__exit__ = Mock(return_value=False)
        caller = ControlProcessIdentity(os.getpid(), 'b'*32)
        with patch.object(resume.socket, 'socket', return_value=peer), \
             patch.object(resume.os, 'getresuid', return_value=(0,0,0)), \
             patch.object(resume, '_read_deadline', return_value=b''), \
             patch.object(resume, 'record_diagnostic') as diagnostic:
            client = resume.bind_isolation_resume_client(
                enrollment_path=self.path, enrollment_sha256=digest(self.profile), intent=self.intent,
                manifest_sha256='0'*64, operation_directory=self.operation,
                endpoint=OwnerEndpoint(self.root/'native.sock',1000),
                observe_native=lambda:self.native, observe_installer=lambda:caller)
            with self.assertRaisesRegex(Hold, 'invalid_json'):
                client.read_paused_projects()
        diagnostic.assert_called_once_with('installer', 'resume', 'eof', 'resume_pause_eof', ANY,
                                            operation=self.intent.operation_sha256, error=ANY)

    async def test_pause_client_classifies_timeout_transport_and_overflow_without_rewriting_errors(self):
        caller = ControlProcessIdentity(os.getpid(), 'b'*32)
        cases = ((socket.timeout(), 'timeout', 'resume_pause_timeout'),
                 (ConnectionResetError(), 'unavailable', 'resume_pause_transport'),
                 (Hold('ordinary_owner_transport_size'), 'invalid_response', 'resume_pause_overflow'))
        for error, outcome, reason in cases:
            with self.subTest(reason=reason):
                peer = Mock()
                peer.__enter__ = Mock(return_value=peer)
                peer.__exit__ = Mock(return_value=False)
                with patch.object(resume.socket, 'socket', return_value=peer), \
                     patch.object(resume.os, 'getresuid', return_value=(0,0,0)), \
                     patch.object(resume, '_read_deadline', side_effect=error), \
                     patch.object(resume, 'record_diagnostic') as diagnostic:
                    client = resume.bind_isolation_resume_client(
                        enrollment_path=self.path, enrollment_sha256=digest(self.profile), intent=self.intent,
                        manifest_sha256='0'*64, operation_directory=self.operation,
                        endpoint=OwnerEndpoint(self.root/'native.sock',1000),
                        observe_native=lambda:self.native, observe_installer=lambda:caller)
                    with self.assertRaises(type(error)):
                        client.read_paused_projects()
                diagnostic.assert_called_once_with('installer', 'resume', outcome, reason, ANY,
                                                    operation=self.intent.operation_sha256, error=error)

    async def test_actual_manager_resume_on_native_loop_once_and_reconstructed_observation(self):
        receipt = await self.invoke('resume')
        self.assertEqual(self.resume_calls,['UIF'])
        self.assertEqual(tuple(sorted(self.paused)),tuple(p for p in self.projects if p!='UIF'))
        self.assertEqual(receipt['entry_sha256'],digest(self.entry))
        self.receiver = self.bind()
        self.assertEqual(await self.invoke('observe'),receipt)
        with self.assertRaisesRegex(Hold,'replay'):
            await self.invoke('resume')
        self.assertEqual(self.resume_calls,['UIF'])
        self.assertTrue(all(call.args[1]==0 for call in self.auth.call_args_list))

    async def test_read_only_activity_before_and_after_resume_creates_no_intent(self):
        before = await self.invoke('activity')
        self.assertEqual(tuple(before['paused_projects']),self.projects)
        self.assertFalse(list(self.journal.iterdir()))
        await self.invoke('resume')
        originals = tuple(sorted(path.name for path in self.journal.iterdir()))
        after = await self.invoke('activity')
        self.assertEqual(tuple(after['paused_projects']),tuple(p for p in self.projects if p!='UIF'))
        self.assertEqual(tuple(sorted(path.name for path in self.journal.iterdir())),originals)
        self.assertEqual(self.resume_calls,['UIF'])

    async def test_authenticated_activity_event_is_not_rejected_for_age(self):
        # A signed event is a statement of the owner state.  Its delivery may
        # be delayed; the legacy five-second sample rule must not turn that
        # delay into a false failure or a reason to issue another request.
        self.row = replace(self.row,observed_at=1)
        event = await self.invoke('activity-event', event=True)
        self.assertEqual(event['schema'], 'uif.foo-accounted-event/1')
        self.assertEqual(event['activity']['observed_at'], 1)
        self.assertFalse(self.resume_calls)
        self.assertFalse(list(self.journal.iterdir()))

    async def test_event_resume_refusal_preserves_original_and_never_replays(self):
        await self.invoke('resume-local', event=True)
        self.assertEqual(self.resume_calls, ['UIF'])
        with self.assertRaisesRegex(Hold, 'replay'):
            await self.invoke('resume-local', event=True)
        self.assertEqual(self.resume_calls, ['UIF'])
        self.assertTrue(list(self.journal.glob('native-isolation-resume-*')))

    async def test_event_reply_waits_through_quiet_polls_without_retrying(self):
        class QuietThenReply:
            def __init__(self):
                self.items = [socket.timeout(), socket.timeout(), b'{"ok":true}', b'']
                self.calls = 0
            def recv(self, _size):
                self.calls += 1
                item = self.items.pop(0)
                if isinstance(item, BaseException):
                    raise item
                return item
        peer = QuietThenReply()
        self.assertEqual(resume._read_event_reply(peer, limit=64), b'{"ok":true}')
        self.assertEqual(peer.calls, 4)

    async def test_activity_refuses_any_pause_state_other_than_all_or_uif_only(self):
        self.paused.remove('OffMenu')
        with self.assertRaisesRegex(Hold,'activity'):
            await self.invoke('activity')
        self.assertFalse(self.resume_calls)
        self.assertFalse(list(self.journal.iterdir()))

    async def test_lost_reply_observes_original_without_another_resume(self):
        await self.invoke('resume',lose_reply=True)
        self.receiver = self.bind()
        self.assertEqual((await self.invoke('observe'))['invocation'],'a'*32)
        self.assertEqual(self.resume_calls,['UIF'])

    async def test_user_stop_after_lost_reply_never_re_resumes(self):
        await self.invoke('resume',lose_reply=True)
        self.stopped = resume.NativeUserStop(5,True);self.paused.add('UIF')
        self.receiver = self.bind()
        with self.assertLogs(resume.__name__, level='WARNING') as logs:
            with self.assertRaisesRegex(Hold,'user_stop'):
                await self.invoke('activity')
        self.assertIn('Native resume activity held (foo_isolation_resume_user_stop)', logs.output[0])
        with self.assertRaisesRegex(Hold,'user_stop'):
            await self.invoke('observe')
        with self.assertRaisesRegex(Hold,'replay'):
            await self.invoke('resume')
        self.assertEqual(self.resume_calls,['UIF'])
        self.assertIn('UIF',self.paused)

    async def test_lost_internal_effect_reply_leaves_intent_for_readback_only(self):
        self.raise_after_effect = True
        with self.assertRaises(TimeoutError):
            await self.invoke('resume')
        self.assertTrue(list(self.journal.glob('native-isolation-resume-*')))
        self.assertFalse(list(self.journal.glob('native-isolation-resumed-*')))
        self.assertEqual((await self.invoke('observe'))['accounting_epoch'],'8'*64)
        self.assertEqual(self.resume_calls,['UIF'])

    async def test_user_stop_bad_epoch_and_unauthenticated_caller_refuse_before_effect(self):
        self.stopped = resume.NativeUserStop(4,True)
        with self.assertRaisesRegex(Hold,'user_stop'):
            await self.invoke('resume')
        self.stopped = resume.NativeUserStop(4,False)
        wrong = dict(self.entry,retained=dict(self.entry['retained'],accounting_epoch='0'*64))
        with self.assertRaisesRegex(Hold,'state'):
            await self.invoke('resume',wrong)
        self.auth.side_effect = Hold('peer_denied')
        with self.assertRaisesRegex(Hold,'peer_denied'):
            await self.invoke('resume')
        self.assertFalse(self.resume_calls)
        self.assertFalse(list(self.journal.iterdir()))

    async def test_resume_alias_as_scope_reader_refused_before_effect(self):
        with self.assertRaisesRegex(Hold,'ports'):
            self.bind(verify_scope_on_loop=self.manager.resume)
        self.assertFalse(self.resume_calls)

    async def test_monotonic_budget_expires_before_resume_original_or_effect(self):
        now=[0]
        deadlines=[]
        def activity(deadline):
            deadlines.append(deadline);now[0]=deadline
            return replace(self.row,paused_projects=tuple(sorted(self.paused)))
        receiver=self.bind(read_activity_on_loop=activity,monotonic_clock=lambda:now[0])
        prior=self.receiver;self.receiver=receiver
        try:
            with self.assertRaisesRegex(Hold,'budget'):
                await self.invoke('resume',deadline=12)
        finally:
            self.receiver=prior
        self.assertEqual(deadlines,[resume._WORK_BUDGET-resume._POST_EFFECT_RESERVE])
        self.assertFalse(self.resume_calls)
        self.assertFalse(list(self.journal.iterdir()))

    async def test_caller_deadline_accounts_for_queue_delay_before_scheduling(self):
        now=[11]
        receiver=self.bind(monotonic_clock=lambda:now[0])
        prior=self.receiver;self.receiver=receiver
        try:
            with self.assertRaisesRegex(Hold,'budget'):
                await self.invoke('resume',deadline=12)
        finally:
            self.receiver=prior
        self.assertFalse(self.resume_calls)
        self.assertFalse(list(self.journal.iterdir()))

    async def test_client_ports_use_exact_root_original_and_never_retry(self):
        captured = {}
        peer = Mock()
        peer.__enter__ = Mock(return_value=peer);peer.__exit__ = Mock(return_value=False)
        peer.sendall.side_effect = lambda raw:captured.update(request=json.loads(raw))
        receipt = dict(operation_sha256=self.intent.operation_sha256,entry_sha256=digest(self.entry),
            invocation='a'*32,project='UIF',selection_sha256='2'*64,accounting_epoch='8'*64,user_stop=False)
        def reply(*args,**kwargs):
            request = captured['request']
            value = asdict(replace(self.row,paused_projects=tuple(sorted(self.paused)))) \
                if request['action']=='activity' else receipt
            return wire(dict(schema=resume.SCHEMA,request_sha256=digest(request),value=value))
        with patch.object(resume.socket,'socket',return_value=peer), \
             patch.object(resume.os,'getresuid',return_value=(0,0,0)), \
             patch.object(resume,'_read_deadline',side_effect=reply), patch.object(resume,'time',return_value=101):
            client = resume.bind_isolation_resume_client(enrollment_path=self.path,enrollment_sha256=digest(self.profile),
                intent=self.intent,manifest_sha256='0'*64,operation_directory=self.operation,
                endpoint=OwnerEndpoint(self.root/'native.sock',1000),
                observe_native=lambda:self.native,observe_installer=lambda:ControlProcessIdentity(os.getpid(),'b'*32))
            self.assertEqual(client.read_accounted_activity(),self.row)
            self.assertEqual(captured['request']['action'],'activity')
            original = self.row
            self.row = replace(original,observed_at=90)
            with self.assertRaisesRegex(Hold,'activity'):
                client.read_accounted_activity()
            self.row = original
            self.assertEqual(client.resume_uif(self.intent,'0'*64,digest(self.entry)),receipt)
            self.assertEqual(captured['request']['action'],'resume')
            self.assertEqual(client.observe_resume(self.intent.operation_sha256,digest(self.entry)),receipt)
            self.assertEqual(captured['request']['action'],'observe')
            peer.connect.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                client.resume_uif(self.intent,'0'*64,digest(self.entry))
            self.assertEqual(peer.connect.call_count,5)

    async def test_event_client_has_no_connect_or_send_timeout_verdict(self):
        captured = {}
        peer = Mock()
        peer.__enter__ = Mock(return_value=peer); peer.__exit__ = Mock(return_value=False)
        peer.sendall.side_effect = lambda raw: captured.update(request=json.loads(raw))
        caller = ControlProcessIdentity(os.getpid(), 'b'*32)

        def reply(*args, **kwargs):
            request = captured['request']
            value = dict(schema='uif.foo-accounted-event/1',request_sha256=digest(request),
                owner=asdict(self.native),caller=asdict(caller),activity=asdict(self.row),generation=4)
            return wire(dict(schema=resume.SCHEMA,request_sha256=digest(request),value=value))

        with patch.object(resume.socket, 'socket', return_value=peer), \
                patch.object(resume.os, 'getresuid', return_value=(0,0,0)), \
                patch.object(resume, '_read_event_reply', side_effect=reply):
            client = resume.bind_isolation_resume_client(enrollment_path=self.path,
                enrollment_sha256=digest(self.profile), intent=self.intent, manifest_sha256='0'*64,
                operation_directory=self.operation, endpoint=OwnerEndpoint(self.root/'native.sock',1000),
                observe_native=lambda:self.native, observe_installer=lambda:caller,
                separate_observation=True)
            self.assertEqual(client.read_accounted_activity(), self.row)
        self.assertEqual(captured['request']['action'], 'activity-event')
        self.assertEqual([item.args for item in peer.settimeout.call_args_list],
                         [(None,), (resume._REPLY_BUDGET,)])

    async def test_user_stop_after_internal_lost_reply_preserves_unknown_original(self):
        self.raise_after_effect = True
        with self.assertRaises(TimeoutError):
            await self.invoke('resume')
        self.stopped = resume.NativeUserStop(5,True);self.paused.add('UIF')
        self.receiver = self.bind()
        with self.assertRaisesRegex(Hold,'user_stop'):
            await self.invoke('observe')
        with self.assertRaisesRegex(Hold,'replay'):
            await self.invoke('resume')
        self.assertFalse(list(self.journal.glob('native-isolation-resumed-*')))
        self.assertEqual(self.resume_calls,['UIF'])
        self.assertIn('UIF',self.paused)
