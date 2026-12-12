"""Run the pinned Core behavior in disposable workspaces; no live owner imports."""
import ast
import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import importlib.util
import logging
import os
from pathlib import Path
import shutil
import signal
import stat
import sys
import tempfile
from tempfile import TemporaryDirectory
import time
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('cleanup_preparer', ROOT/'tools/delivery/prepare_native_terminal_cleanup.py')
PORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORT)
CORE = Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages/stokowski')


def extract(raw, names, namespace, *, owner=None):
    parsed = ast.parse(raw)
    body = parsed.body
    if owner:
        body = next(n.body for n in body if isinstance(n, ast.ClassDef) and n.name == owner)
    selected = [n for n in body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names]
    if {n.name for n in selected} != set(names):
        raise AssertionError('Expected exact executable Core methods')
    if owner:
        selected = [ast.ClassDef(name=owner,bases=[],keywords=[],body=selected,decorator_list=[])]
    module = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')],level=0), *selected],type_ignores=[])
    ast.fix_missing_locations(module)
    exec(compile(module,'<pinned offline Core methods>','exec'),namespace)
    return namespace


@dataclass
class Issue:
    id: str
    identifier: str
    title: str
    state: str = 'Active'


class NativeCleanupPort(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        if not all((CORE/name).is_file() for name in ('orchestrator.py','runner.py','workspace.py')):
            raise unittest.SkipTest('Requires the pinned Foo Core source, never a live service')
        cls.before = {name:(CORE/name).read_bytes() for name in ('orchestrator.py','runner.py','workspace.py')}
        cls.after, cls.manifest = PORT.prepare(cls.before)

    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory(prefix='uif-core-cleanup-'))
        self.root = Path(self.temp)
        self.original = self.root/'old'; self.original.mkdir()
        self.reloaded = self.root/'new'; self.reloaded.mkdir()
        self.path = self.original/'UIF-1'; self.path.mkdir()
        (self.path/'recoverable.txt').write_text('original bytes')
        (self.reloaded/'UIF-1').mkdir()
        self.events = []
        self.hooks = NS(before_remove='fixture', timeout_ms=1000)
        async def hook(*args):
            self.events.append('hook'); return True
        self.workspace = ModuleType('cleanup_fixture.workspace')
        self.workspace.__dict__.update(dict(Path=Path,os=os,stat=stat,shutil=shutil,run_hook=hook))
        extract(self.after['workspace.py'], {'_cleanup_identity','recorded_workspace_identity','remove_recorded_workspace'}, self.workspace.__dict__)
        self.enterContext(patch.dict(sys.modules,{'cleanup_fixture.workspace':self.workspace}))
        scope = dict(__package__='cleanup_fixture',asyncio=asyncio,Path=Path,datetime=datetime,
            timezone=timezone,Issue=Issue,replace=replace,logger=logging.getLogger('cleanup-fixture'),
            time=time,publication_mod=NS(scope=lambda issue:'scope'),sanitize_key=lambda value:value,
            state_key=lambda value:''.join(value.lower().split()))
        extract(self.after['orchestrator.py'],{'_reconcile','_join_reconciled_worker',
            '_finish_worker_bookkeeping','_handle_retry','_on_worker_exit'},scope,owner='Orchestrator')
        self.owner = scope['Orchestrator']()
        self.issue = Issue('one','UIF-1','Fixture')
        self.attempt = NS(issue_identifier='UIF-1',state_name='investigate',status='streaming',
            workspace_path=str(self.path),_uif_cleanup_root=self.original,_uif_cleanup_hooks=self.hooks,
            _uif_cleanup_identity=self.workspace.recorded_workspace_identity(self.path),
            _uif_cleanup_parent_identity=self.workspace.recorded_workspace_identity(self.original),
            started_at=None,session_id=None,error=None,attempt=1,**{k:0 for k in (
                'input_tokens','output_tokens','cache_creation_tokens','cache_read_tokens',
                'total_tokens','cost_usd','tool_call_count')})
        o = self.owner
        o.running={'one':self.attempt}; o._tasks={}; o.claimed={'one'};o._slot_held={'one'}
        o._last_issues={'one':self.issue};o._pending_gates={};o._last_session_ids={};o._last_completed_at={}
        o._issue_current_state={'one':'investigate'};o._issue_state_runs={'one':1};o._announced_states=set()
        o.retry_attempts={};o._retry_timers={}
        for name in ('input_tokens','output_tokens','cache_creation_tokens','cache_read_tokens','tokens','cost_usd','tool_calls','seconds_running'):
            setattr(o,'total_'+name,0)
        o.cfg=NS(workspace=NS(resolved_root=lambda:self.reloaded),hooks=NS(before_remove='wrong'),
            tracker=NS(project_slug='fixture'),linear_states=NS(review='Review'),
            terminal_linear_states=lambda:['Done'],active_linear_states=lambda:['Active'])
        self.client=NS(fetch_issue_states_by_ids=AsyncMock(return_value={'one':'Done'}),fetch_issue=AsyncMock(return_value=self.issue))
        o._ensure_linear_client=lambda:self.client
        o._retains_recipient_entry=Mock(return_value=False)
        o._states_for=lambda issue:{'investigate':NS(admission_review=False)}
        o._release_slot=lambda issue:o._slot_held.discard(issue)
        self.started=asyncio.Event();self.finish=asyncio.Event()

    async def worker(self):
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await self.finish.wait()
            self.events.append('drained')
            self.attempt.status='canceled'
            await self.owner._on_worker_exit(self.issue,self.attempt)

    async def start_worker(self):
        task=asyncio.create_task(self.worker());self.owner._tasks['one']=task
        self.addAsyncCleanup(self.drain,task)
        await self.started.wait();return task

    async def drain(self,task):
        self.finish.set()
        if not task.done():task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        for timer in self.owner._retry_timers.values():timer.cancel()

    async def test_terminal_waits_for_drain_then_uses_original_workspace_and_hooks(self):
        await self.start_worker()
        reconcile=asyncio.create_task(self.owner._reconcile())
        await asyncio.sleep(0);await asyncio.sleep(0)
        self.assertEqual(self.owner._slot_held,{'one'});self.assertTrue(self.path.exists())
        self.assertEqual(self.owner.claimed,{'one'});self.assertEqual(self.events,[])
        self.finish.set();await reconcile
        self.assertEqual(self.events,['drained','hook'])
        self.assertFalse(self.path.exists());self.assertTrue((self.reloaded/'UIF-1').exists())
        self.assertEqual(self.owner._slot_held,set());self.assertEqual(self.owner.claimed,set())

    async def test_reconciler_cancellation_joins_child_and_preserves_original_for_next_tick(self):
        await self.start_worker();reconcile=asyncio.create_task(self.owner._reconcile())
        await asyncio.sleep(0);await asyncio.sleep(0);reconcile.cancel()
        await asyncio.sleep(0);self.assertFalse(reconcile.done())
        self.finish.set()
        with self.assertRaises(asyncio.CancelledError):await reconcile
        self.assertTrue(self.path.exists());self.assertEqual(self.owner._slot_held,{'one'})
        self.assertEqual(self.owner.claimed,{'one'})
        await self.owner._reconcile();self.assertFalse(self.path.exists())

    async def test_replacement_during_join_cannot_be_cleaned_or_released(self):
        await self.start_worker();reconcile=asyncio.create_task(self.owner._reconcile())
        await asyncio.sleep(0);await asyncio.sleep(0)
        replacement=NS(state_name='investigate',status='streaming');replacement_task=Mock()
        self.owner.running['one']=replacement;self.owner._tasks['one']=replacement_task
        self.finish.set();await reconcile
        self.assertIs(self.owner.running['one'],replacement)
        self.assertEqual(self.owner._slot_held,{'one'});self.assertTrue(self.path.exists())

    async def test_settlement_discovered_during_drain_retains_custody(self):
        await self.start_worker();self.attempt.settlement_record={'phase':'report-unknown'}
        self.finish.set();await self.owner._reconcile()
        self.assertTrue(self.path.exists());self.assertEqual(self.owner._slot_held,{'one'})

    async def test_executor_drain_failure_keeps_slot_and_workspace(self):
        async def fail():raise RuntimeError('unverified child')
        task=asyncio.create_task(fail());await asyncio.sleep(0);self.owner._tasks['one']=task
        await self.owner._reconcile()
        self.assertTrue(self.path.exists());self.assertEqual(self.owner._slot_held,{'one'})
        self.assertIn('drain failed',self.attempt.error)

    async def test_management_hold_waits_without_deleting_or_clearing_claim(self):
        await self.start_worker();self.client.fetch_issue_states_by_ids.return_value={'one':'Blocked'}
        self.finish.set();await self.owner._reconcile()
        self.assertTrue(self.path.exists());self.assertEqual(self.events,['drained'])
        self.assertEqual(self.owner._slot_held,set());self.assertEqual(self.owner.claimed,{'one'})

    async def test_missing_recorded_context_never_guesses_reloaded_root(self):
        await self.start_worker();del self.attempt._uif_cleanup_root
        self.finish.set();await self.owner._reconcile()
        self.assertTrue(self.path.exists());self.assertEqual(self.owner._slot_held,{'one'})
        self.assertIn('context unavailable',self.attempt.error)

    async def test_workspace_replaced_during_worker_lifetime_is_not_adopted_for_cleanup(self):
        await self.start_worker()
        self.path.rename(self.original/'original-retained')
        self.path.mkdir();(self.path/'replacement.txt').write_text('new owner bytes')
        self.finish.set()
        with self.assertRaisesRegex(ValueError,'changed'):
            await self.owner._reconcile()
        self.assertEqual(self.events,['drained'])
        self.assertEqual((self.path/'replacement.txt').read_text(),'new owner bytes')
        self.assertEqual((self.original/'original-retained/recoverable.txt').read_text(),'original bytes')
        self.assertEqual(self.owner._slot_held,{'one'});self.assertEqual(self.owner.claimed,{'one'})

    async def test_workspace_parent_replaced_during_worker_lifetime_is_not_adopted(self):
        await self.start_worker()
        self.original.rename(self.root/'old-retained')
        self.original.mkdir();self.path.mkdir()
        (self.path/'replacement.txt').write_text('replacement parent')
        self.finish.set()
        with self.assertRaisesRegex(ValueError,'parent changed'):
            await self.owner._reconcile()
        self.assertEqual(self.events,['drained']);self.assertTrue((self.path/'replacement.txt').is_file())
        self.assertTrue((self.root/'old-retained/UIF-1/recoverable.txt').is_file())
        self.assertEqual(self.owner._slot_held,{'one'})

    async def test_symlink_escape_is_rejected_before_cleanup_hook(self):
        external=self.root/'external';external.mkdir()
        shutil.rmtree(self.path);self.path.symlink_to(external,target_is_directory=True)
        with self.assertRaises(ValueError):
            await self.workspace.remove_recorded_workspace(self.path,self.original,self.hooks,expected_identity=self.attempt._uif_cleanup_identity,
                expected_parent_identity=self.attempt._uif_cleanup_parent_identity,still_current=lambda:True)
        self.assertEqual(self.events,[]);self.assertTrue(external.is_dir())

    async def test_hook_replacing_directory_is_rejected_and_replacement_preserved(self):
        async def replace_directory(*args):
            self.path.rename(self.original/'retained');self.path.mkdir();return True
        self.workspace.run_hook=replace_directory
        with self.assertRaises(ValueError):
            await self.workspace.remove_recorded_workspace(self.path,self.original,self.hooks,expected_identity=self.attempt._uif_cleanup_identity,
                expected_parent_identity=self.attempt._uif_cleanup_parent_identity,still_current=lambda:True)
        self.assertTrue(self.path.is_dir());self.assertTrue((self.original/'retained/recoverable.txt').is_file())

    async def test_hook_can_modify_files_without_replacing_recorded_directory(self):
        async def write_file(*args):(self.path/'hook-output').write_text('done');return True
        self.workspace.run_hook=write_file
        await self.workspace.remove_recorded_workspace(self.path,self.original,self.hooks,expected_identity=self.attempt._uif_cleanup_identity,
                expected_parent_identity=self.attempt._uif_cleanup_parent_identity,still_current=lambda:True)
        self.assertFalse(self.path.exists())

    async def test_actual_legacy_child_is_joined_before_pid_unregister(self):
        namespace=dict(asyncio=asyncio,os=os,signal=signal)
        extract(self.after['runner.py'],{'_drain_cancelled_turn'},namespace)
        proc=await asyncio.create_subprocess_exec('/usr/bin/python3','-c','import time;time.sleep(60)',start_new_session=True)
        self.addAsyncCleanup(proc.wait)
        observed=[]
        await namespace['_drain_cancelled_turn'](proc,(),lambda pid,registered:observed.append((pid,registered,proc.returncode)))
        self.assertIsNotNone(proc.returncode);self.assertEqual(observed,[(proc.pid,False,proc.returncode)])
        with self.assertRaises(ProcessLookupError):os.killpg(proc.pid,0)

    async def test_both_legacy_runner_cancellation_paths_drain_their_published_child(self):
        for function in ('run_codex_turn', 'run_agent_turn'):
            with self.subTest(function=function):
                namespace=dict(asyncio=asyncio,os=os,signal=signal,datetime=datetime,tempfile=tempfile,
                    timezone=timezone,logger=logging.getLogger('cleanup-fixture'),
                    build_codex_args=lambda *a,**k:('/fixture',),
                    build_claude_args=lambda *a,**k:('/fixture',))
                extract(self.after['runner.py'],{'_drain_cancelled_turn',function},namespace)
                proc=await asyncio.create_subprocess_exec('/usr/bin/python3','-c',
                    'import time;time.sleep(60)',start_new_session=True,
                    stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                task=None
                async def cleanup(proc=proc):
                    if task is not None:
                        if not task.done():task.cancel()
                        await asyncio.gather(task,return_exceptions=True)
                    if proc.returncode is None:proc.kill()
                    await proc.communicate()
                self.addAsyncCleanup(cleanup)
                registered=asyncio.Event();events=[]
                def pid_event(pid,active):
                    events.append((pid,active))
                    if active:registered.set()
                attempt=NS(started_at=None,turn_count=0,status='pending',session_id=None)
                options=dict(hooks_cfg=NS(before_run=None,after_run=None),prompt='fixture',
                    workspace_path=self.path,issue=self.issue,attempt=attempt,on_pid=pid_event)
                if function=='run_codex_turn':options['model']='fixture'
                else:options['claude_cfg']=NS(turn_timeout_ms=60000,stall_timeout_ms=60000)
                with patch.object(asyncio,'create_subprocess_exec',AsyncMock(return_value=proc)):
                    task=asyncio.create_task(namespace[function](**options))
                    await asyncio.wait_for(registered.wait(),1)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):await task
                self.assertEqual(events,[(proc.pid,True),(proc.pid,False)])
                self.assertIsNotNone(proc.returncode)
                with self.assertRaises(ProcessLookupError):os.killpg(proc.pid,0)

    async def test_setup_hook_cancellation_drains_before_propagating(self):
        runner=ModuleType('cleanup_fixture.runner')
        runner.__dict__.update(dict(asyncio=asyncio,os=os,signal=signal))
        extract(self.after['runner.py'],{'_drain_cancelled_turn'},runner.__dict__)
        self.enterContext(patch.dict(sys.modules,{'cleanup_fixture.runner':runner}))
        namespace=dict(__package__='cleanup_fixture',asyncio=asyncio,
            logger=logging.getLogger('cleanup-fixture'))
        extract(self.after['workspace.py'],{'run_hook'},namespace)
        proc=await asyncio.create_subprocess_exec('/usr/bin/python3','-c',
            'import time;time.sleep(60)',start_new_session=True,
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
        with patch.object(asyncio,'create_subprocess_shell',AsyncMock(return_value=proc)) as start:
            task=asyncio.create_task(namespace['run_hook']('fixture',self.path,60000,'after_create'))
            await asyncio.sleep(0);await asyncio.sleep(0);task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
        self.assertTrue(start.call_args.kwargs['start_new_session'])
        self.assertIsNotNone(proc.returncode)
        with self.assertRaises(ProcessLookupError):os.killpg(proc.pid,0)

    async def test_saturated_stderr_is_drained_while_joining_canceled_process(self):
        namespace=dict(asyncio=asyncio,os=os,signal=signal)
        extract(self.after['runner.py'],{'_drain_cancelled_turn'},namespace)
        proc=await asyncio.create_subprocess_exec('/usr/bin/python3','-c',
            "import os,time;print('ready',flush=True);os.write(2,b'x'*(4*1024*1024));time.sleep(60)",
            start_new_session=True,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
        async def cleanup():
            if proc.returncode is None:proc.kill()
            await proc.communicate()
        self.addAsyncCleanup(cleanup)
        self.assertEqual(await asyncio.wait_for(proc.stdout.readline(),1),b'ready\n')
        async def paused():
            while not proc.stderr._paused:await asyncio.sleep(0)
        await asyncio.wait_for(paused(),1)
        await asyncio.wait_for(namespace['_drain_cancelled_turn'](proc,(),None),2)
        self.assertIsNotNone(proc.returncode);self.assertTrue(proc.stderr.at_eof())
        with self.assertRaises(ProcessLookupError):os.killpg(proc.pid,0)

    async def test_setup_timeout_drains_child_and_pipes_before_removing_partial_workspace(self):
        runner=ModuleType('cleanup_fixture.runner')
        runner.__dict__.update(dict(asyncio=asyncio,os=os,signal=signal))
        extract(self.after['runner.py'],{'_drain_cancelled_turn'},runner.__dict__)
        self.enterContext(patch.dict(sys.modules,{'cleanup_fixture.runner':runner}))
        namespace=dict(__package__='cleanup_fixture',asyncio=asyncio,Path=Path,shutil=shutil,
            sanitize_key=lambda value:value,WorkspaceResult=NS,logger=logging.getLogger('cleanup-fixture'))
        extract(self.after['workspace.py'],{'run_hook','ensure_workspace'},namespace)
        proc=await asyncio.create_subprocess_exec('/usr/bin/python3','-c',
            'import time;time.sleep(60)',start_new_session=True,
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
        async def cleanup():
            if proc.returncode is None:proc.kill()
            await proc.communicate()
        self.addAsyncCleanup(cleanup)
        removed=[];remove=shutil.rmtree
        def checked_remove(path,**kwargs):
            removed.append((path,proc.returncode,proc.stdout.at_eof(),proc.stderr.at_eof()))
            return remove(path,**kwargs)
        hooks=NS(after_create='fixture',timeout_ms=1)
        with patch.object(asyncio,'create_subprocess_shell',AsyncMock(return_value=proc)), \
                patch.object(shutil,'rmtree',side_effect=checked_remove):
            with self.assertRaisesRegex(RuntimeError,'after_create hook failed'):
                await namespace['ensure_workspace'](self.original,'new-setup',hooks)
        self.assertEqual(len(removed),1);self.assertIsNotNone(removed[0][1])
        self.assertEqual(removed[0][2:],(True,True));self.assertFalse((self.original/'new-setup').exists())

    async def test_stale_retry_lookup_cannot_dispatch_or_discard_replacement(self):
        prior=NS();replacement=NS();self.owner.retry_attempts['one']=prior
        async def refresh(*args):self.owner.retry_attempts['one']=replacement;return self.issue
        self.client.fetch_issue.side_effect=refresh;self.owner._dispatch=Mock()
        await self.owner._handle_retry('one',prior)
        self.owner._dispatch.assert_not_called();self.assertIs(self.owner.retry_attempts['one'],replacement)
        self.assertEqual(self.owner.claimed,{'one'})

    async def test_missing_retry_issue_retains_original_reconciliation_instead_of_stale_dispatch(self):
        prior=NS();self.owner.retry_attempts['one']=prior;self.client.fetch_issue.return_value=None
        self.owner._workflow_name_for=lambda issue:'default';self.owner._dispatch=Mock()
        self.owner.running={};self.owner._observe_terminal=Mock(return_value=False)
        await self.owner._handle_retry('one',prior)
        self.assertIs(self.owner.retry_attempts['one'],prior);self.assertEqual(self.owner.claimed,{'one'})
        self.owner._dispatch.assert_not_called();self.assertIn('reconciliation retained',prior.error)

    def test_source_drift_and_already_patched_inputs_refuse(self):
        with self.assertRaises(ValueError):PORT.prepare(self.before | {'workspace.py':self.before['workspace.py']+b'\n'})
        with self.assertRaises(ValueError):PORT.prepare(self.after)
        self.assertFalse(self.manifest['installed'])
