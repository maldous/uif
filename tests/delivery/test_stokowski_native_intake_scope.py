"""Scope the real reader at scheduler boundaries without hiding retained history."""
import asyncio
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.stokowski_native_intake_scope import install_native_intake_scope

A='df3dabba-f7c0-4029-9a2f-03389013a716'
B='3d53f929-d54c-47ec-8266-88b10d26ea81'
OLD='a3df3215-cdae-498f-83f1-25bff74de105'
ALL=(A,B,OLD)


def fixture(*,install=True):
    rows=[SimpleNamespace(id=key) for key in ALL]
    class Reader:
        def __init__(self):self.calls=[]
        async def fetch_candidate_issues(self,*args,**kwargs):
            self.calls.append(('candidates',args));await asyncio.sleep(0);return list(rows)
        async def fetch_issues_by_states(self,*args,**kwargs):
            self.calls.append(('states-list',args));await asyncio.sleep(0);return list(rows)
        async def fetch_issue_states_by_ids(self,keys):
            self.calls.append(('state-ids',tuple(keys)));return {key:'In Progress' for key in keys}
        async def fetch_comments(self,key):return [{'id':'retained-'+key,'body':'historical report'}]
    class ProtectedClient:
        def __init__(self,reader):self._reader=reader
        def __getattr__(self,name):return getattr(self._reader,name)
    reader=Reader();protected=ProtectedClient(reader)
    class Core:
        def __init__(self,project='UIF'):
            self.project_name=project;self.reader=protected;self.advanced=[];self.child_queries=False
            self._last_issues={OLD:rows[-1]};self._pending_gates={OLD:'retained-gate'}
            self._issue_current_state={OLD:'retained-stage'};self.history=[{'original':'retained'}]
        async def _tick(self):
            candidates=await self.reader.fetch_candidate_issues('fixture',['In Progress'])
            gates=await self.reader.fetch_issues_by_states('fixture',['Gate Approved'])
            states=await self.reader.fetch_issue_states_by_ids(ALL)
            child=None
            if self.child_queries:
                async def inherited_child():
                    return {'candidates':await self.reader.fetch_candidate_issues('fixture',['In Progress']),
                            'gates':await self.reader.fetch_issues_by_states('fixture',['Blocked']),
                            'states':await self.reader.fetch_issue_states_by_ids(ALL)}
                child=await asyncio.create_task(inherited_child())
            return {'candidates':candidates,'gates':gates,'states':states,'child':child}
        async def _startup_cleanup(self):return await self.reader.fetch_issues_by_states('fixture',['Done'])
        def _is_eligible(self,issue,**kwargs):self.advanced.append(('eligible',issue.id));return True
        async def _handle_retry(self,key,*args,**kwargs):self.advanced.append(('retry',key));return 'retry-original'
        async def _resume_settlement(self,issue,*args,**kwargs):
            self.advanced.append(('settle',issue.id));return True
    # This is the installed shape: orchestration has a protected function,
    # whereas tracker.LinearClient is the actual reader class to wrap.
    protected_factory=lambda *args,**kwargs:protected
    orchestration=SimpleNamespace(Orchestrator=Core,LinearClient=protected_factory)
    tracker=SimpleNamespace(LinearClient=Reader)
    if install:install_native_intake_scope(orchestration,tracker,project='UIF',issues=(A,B))
    return SimpleNamespace(Core=Core,Reader=Reader,reader=reader,protected=protected,rows=rows,
                           orchestration=orchestration,tracker=tracker)


class IntakeScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_raw_reader_not_protected_factory_is_wrapped(self):
        f=fixture();owner=f.Core()
        self.assertIsInstance(f.orchestration.LinearClient,type(lambda:None))
        self.assertFalse(hasattr(f.orchestration.LinearClient,'fetch_candidate_issues'))
        self.assertIs(f.protected._reader,f.reader)
        observed=await owner._tick()
        self.assertEqual([row.id for row in observed['candidates']],[A,B])
        self.assertEqual([row.id for row in observed['gates']],[A,B])
        self.assertEqual(set(observed['states']),{A,B})
        self.assertIn(('state-ids',(A,B)),f.reader.calls)
    async def test_concurrent_unrelated_project_uses_full_reader(self):
        f=fixture();selected=f.Core();other=f.Core('OffMenu')
        a,b=await asyncio.gather(selected._tick(),other._tick())
        self.assertEqual([row.id for row in a['candidates']],[A,B])
        self.assertEqual([row.id for row in b['candidates']],list(ALL))
        self.assertEqual([row.id for row in b['gates']],list(ALL))
        self.assertEqual(set(b['states']),set(ALL))
    async def test_inherited_child_task_does_not_inherit_poll_filter(self):
        f=fixture();owner=f.Core();owner.child_queries=True
        observed=await owner._tick()
        self.assertEqual([row.id for row in observed['candidates']],[A,B])
        self.assertEqual([row.id for row in observed['child']['candidates']],list(ALL))
        self.assertEqual([row.id for row in observed['child']['gates']],list(ALL))
        self.assertEqual(set(observed['child']['states']),set(ALL))
    async def test_outside_poll_dashboard_and_history_reads_remain_complete(self):
        f=fixture();owner=f.Core();before=deepcopy((owner._pending_gates,owner._issue_current_state,owner.history))
        await owner._tick()
        self.assertEqual([row.id for row in await f.protected.fetch_issues_by_states('fixture',['Blocked'])],list(ALL))
        self.assertEqual(set(await f.protected.fetch_issue_states_by_ids(ALL)),set(ALL))
        self.assertEqual(await f.protected.fetch_comments(OLD),[{'id':'retained-'+OLD,'body':'historical report'}])
        self.assertEqual((owner._pending_gates,owner._issue_current_state,owner.history),before)
        self.assertIn(OLD,owner._last_issues)
    async def test_retry_settlement_and_eligibility_keep_originals_in_scope(self):
        f=fixture();selected=f.Core();other=f.Core('ANQR');issue=f.rows[-1]
        self.assertFalse(selected._is_eligible(issue))
        self.assertIsNone(await selected._handle_retry(OLD,expected=object()))
        self.assertFalse(await selected._resume_settlement(issue,object()))
        self.assertEqual(selected.advanced,[])
        self.assertTrue(selected._is_eligible(f.rows[0]))
        self.assertEqual(await selected._handle_retry(A),'retry-original')
        self.assertTrue(await selected._resume_settlement(f.rows[1],object()))
        self.assertTrue(other._is_eligible(issue))
        self.assertEqual(await other._handle_retry(OLD),'retry-original')
        self.assertTrue(await other._resume_settlement(issue,object()))
    async def test_startup_workspace_cleanup_is_scoped_only_for_selected_project(self):
        f=fixture()
        self.assertEqual([row.id for row in await f.Core()._startup_cleanup()],[A,B])
        self.assertEqual([row.id for row in await f.Core('CIX')._startup_cleanup()],list(ALL))
        self.assertEqual([row.id for row in await f.reader.fetch_issues_by_states('fixture',['Done'])],list(ALL))
    async def test_exception_resets_filter_in_same_task(self):
        f=fixture();owner=f.Core()
        original=f.Reader.fetch_candidate_issues.__wrapped__
        # A raw reader failure exits through the wrapper's finally boundary.
        with patch.object(f.Reader,'fetch_candidate_issues',AsyncMock(side_effect=RuntimeError('synthetic read failure'))):
            with self.assertRaises(RuntimeError):await owner._tick()
        self.assertEqual([r.id for r in await original(f.reader,'fixture',[])],list(ALL))
        self.assertEqual([r.id for r in await f.reader.fetch_candidate_issues('fixture',[])],list(ALL))
    async def test_invalid_project_ids_and_duplicate_install_refuse(self):
        for project in (123,None,'',' ',' UIF','UIF '):
            f=fixture(install=False)
            with self.subTest(project=project),self.assertRaises(ValueError):
                install_native_intake_scope(f.orchestration,f.tracker,project=project,issues=(A,B))
        for ids in ((),('invalid',),(123,),('DF3DABBA-F7C0-4029-9A2F-03389013A716',)):
            f=fixture(install=False)
            with self.subTest(ids=ids),self.assertRaises(ValueError):
                install_native_intake_scope(f.orchestration,f.tracker,project='UIF',issues=ids)
        f=fixture()
        with self.assertRaisesRegex(ValueError,'already selected'):
            install_native_intake_scope(f.orchestration,f.tracker,project='UIF',issues=(A,B))


try:
    from stokowski import orchestrator as native, models
    from stokowski.linear import LinearClient as NativeReader
    from uif.stokowski_cloudflare.native_composition import _LinearClient
except ImportError:
    native=None


@unittest.skipIf(native is None,'requires actual retained production Core')
class ActualCoreScopeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root=TemporaryDirectory();self.addCleanup(root.cleanup);self.root=Path(root.name)
        self.rows=[models.Issue(key,'UIF-'+str(index+1),'scope fixture',state='In Progress')
                   for index,key in enumerate(ALL)]
        rows=self.rows
        class Reader(NativeReader):
            def __init__(self):self.requested=[];self.issue_reads=[]
            async def fetch_candidate_issues(self,*_):return [] if getattr(self,'empty_candidates',False) else list(rows)
            async def fetch_issues_by_states(self,*args):
                if getattr(self,'gate_mode',False) and args[1]!=['Gate Approved']:return []
                return list(rows)
            async def fetch_issue_states_by_ids(self,keys):
                self.requested.append(tuple(keys));return {key:('Done' if key==OLD else 'In Progress') for key in keys}
            async def fetch_issue_snapshots(self,keys,*_):return {}
            async def fetch_issue(self,key,*_):
                self.issue_reads.append(key);return next((row for row in rows if row.id==key),None)
        class Core(native.Orchestrator):
            def _is_eligible(self,issue,**kwargs):return True
        self.Core=Core;self.Reader=Reader;self.reader=Reader()
        self.protected=_LinearClient(self.reader,SimpleNamespace())
        orchestration=SimpleNamespace(Orchestrator=Core,LinearClient=lambda *a,**k:self.protected)
        install_native_intake_scope(orchestration,SimpleNamespace(LinearClient=Reader),project='UIF',issues=(A,B))
        self.owner=Core(self.root/'workflow.yaml','UIF')
        self.config=SimpleNamespace(tracker=SimpleNamespace(project_slug='fixture'),
            linear_states=SimpleNamespace(review='Human Review'),
            terminal_linear_states=lambda:['Done'],active_linear_states=lambda:['In Progress'],
            all_states=lambda:{},polling=SimpleNamespace(interval_ms=30000),
            agent=SimpleNamespace(max_concurrent_agents_by_state={}),
            workspace=SimpleNamespace(resolved_root=lambda:self.root),hooks=SimpleNamespace())
        self.owner.workflow=SimpleNamespace(config=self.config)
        self.owner._ensure_linear_client=lambda:self.protected
        self.owner._load_workflow=lambda:[]
        self.owner._refresh_management_holds=AsyncMock()
        self.owner._resolve_current_state=AsyncMock()
        self.owner._has_slot=lambda:(True,None)
        self.owner._claim_slot=Mock(return_value=True)
        self.owner._dispatch=Mock()
    async def test_actual_poll_dispatch_and_cache_exclude_unselected_rows(self):
        self.owner._reconcile=AsyncMock()
        await self.owner._tick()
        self.assertEqual([call.args[0].id for call in self.owner._dispatch.call_args_list],[A,B])
        self.assertEqual(set(self.owner._last_issues),set(ALL))
        self.assertEqual(self.owner._queued,[])
    async def test_actual_poll_gate_response_can_reach_terminal_only_for_pair(self):
        self.reader.gate_mode=True;self.reader.empty_candidates=True
        gate=SimpleNamespace(type='gate',transitions={'approve':'done'})
        self.config.all_states=lambda:{'review':gate}
        self.config.linear_states.gate_approved='Gate Approved';self.config.linear_states.rework='Rework'
        self.owner._states_for=lambda _:{'review':gate,'done':SimpleNamespace(type='terminal')}
        self.owner._workflow_name_for=lambda _:'fixture'
        self.owner._reconcile=AsyncMock();self.owner._transition=AsyncMock()
        self.owner.ledger=SimpleNamespace(record_gate=Mock())
        self.protected.post_comment=AsyncMock(return_value=True)
        self.owner._pending_gates={key:'review' for key in ALL}
        self.owner._issue_state_runs={key:1 for key in ALL}
        await self.owner._tick()
        self.assertEqual([call.args[0].id for call in self.owner._transition.await_args_list],[A,B])
        self.assertEqual([call.args[0] for call in self.protected.post_comment.await_args_list],[A,B])
        self.assertEqual([call.kwargs['issue_id'] for call in self.owner.ledger.record_gate.call_args_list],[A,B])
        self.assertEqual(self.owner._pending_gates,{OLD:'review'})
        self.assertEqual(self.owner._issue_state_runs[OLD],1)

    async def test_actual_retry_advances_selected_original_and_leaves_other_retry_unchanged(self):
        self.owner._workflow_name_for=lambda _:'fixture'
        self.owner._issue_current_state[A]='investigate';self.owner._issue_state_runs[A]=1
        entry=SimpleNamespace(attempt=2,native_context=('fixture','investigate',1,native.publication_mod.scope(self.rows[0])))
        old_entry=SimpleNamespace(error='retained unknown retry')
        self.owner.retry_attempts={A:entry,OLD:old_entry}
        timer=Mock();self.owner._retry_timers[OLD]=timer
        await self.owner._handle_retry(OLD,old_entry)
        self.assertIs(self.owner.retry_attempts[OLD],old_entry);timer.cancel.assert_not_called()
        await self.owner._handle_retry(A,entry)
        self.assertEqual(self.reader.issue_reads,[A])
        self.owner._dispatch.assert_called_once_with(self.rows[0],attempt_num=2)

    async def test_actual_poll_preserves_unselected_active_and_pending_gate_custody(self):
        pending=asyncio.create_task(asyncio.Event().wait());self.addAsyncCleanup(self.cancel,pending)
        attempt=SimpleNamespace(status='running',issue_identifier='UIF-old')
        self.owner.running[OLD]=attempt;self.owner._tasks[OLD]=pending;self.owner.claimed.add(OLD)
        self.owner._pending_gates[OLD]='retained-gate';self.owner._issue_current_state[OLD]='retained-stage'
        self.owner._issue_state_runs[OLD]=9;self.owner._last_issues[OLD]=self.rows[-1]
        with patch.object(native,'remove_workspace',new_callable=AsyncMock) as remove:
            await self.owner._tick()
        self.assertIs(self.owner.running[OLD],attempt);self.assertIs(self.owner._tasks[OLD],pending)
        self.assertFalse(pending.cancelling());self.assertEqual(self.owner._pending_gates[OLD],'retained-gate')
        self.assertEqual(self.owner._issue_state_runs[OLD],9);remove.assert_not_awaited()
        self.assertTrue(all(OLD not in keys for keys in self.reader.requested))
    async def test_actual_startup_cleanup_never_deletes_unselected_workspace(self):
        self.owner._retains_recipient_entry=lambda *_:False
        with patch.object(native,'remove_workspace',new_callable=AsyncMock) as remove:
            await self.owner._startup_cleanup()
        self.assertEqual([call.args[1] for call in remove.await_args_list],['UIF-1','UIF-2'])
        # Historical reads remain available after the destructive pass ends.
        self.assertEqual([row.id for row in await self.protected.fetch_issues_by_states('fixture',['Done'])],list(ALL))
    async def test_actual_selected_terminal_settlement_keeps_normal_completion_path(self):
        issue=self.rows[0];record=dict(kind='worker',phase='transition',issue_id=A,state='publish',
            run=1,event='complete',target='done',original_status='controller-settled')
        attempt=SimpleNamespace(settlement_record=record,status='settling',error=None)
        self.owner.running[A]=attempt;self.owner._tasks[A]=asyncio.current_task()
        self.owner._issue_current_state[A]='publish';self.owner._issue_state_runs[A]=1
        self.owner._states_for=lambda _:{'publish':SimpleNamespace(transitions={'complete':'done'}),
                                       'done':SimpleNamespace(type='terminal')}
        self.owner._save_settlement=Mock();self.owner._transition=AsyncMock(return_value=True)
        self.owner._finish_worker_bookkeeping=Mock()
        self.assertTrue(await self.owner._resume_settlement(issue,attempt))
        self.owner._transition.assert_awaited_once();self.assertEqual(record['phase'],'complete')
        self.owner._finish_worker_bookkeeping.assert_called_once_with(issue,attempt)
    async def cancel(self,task):
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass

@unittest.skipIf(native is None,'requires actual retained production Core')
class ActualColdHydrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import json
        from stokowski.config import ServiceConfig,StateConfig,WorkspaceConfig
        from stokowski.pool import ConcurrencyPool
        from stokowski.tracking import make_gate_comment
        temporary=TemporaryDirectory();self.addCleanup(temporary.cleanup);self.root=Path(temporary.name)
        self.settling=[models.Issue(f'20000000-0000-4000-8000-{n:012d}',f'UIF-S{n}',
            'retained result',state='In Progress') for n in range(7)]
        self.gates=[models.Issue(f'10000000-0000-4000-8000-{n:012d}',f'UIF-G{n}',
            'retained management hold',state='Human Review') for n in range(83)]
        self.staged=[models.Issue(key,f'UIF-{1382+n}','authorized staged work',state='Ready') for n,key in enumerate((A,B))]
        rows=self.staged+self.settling+self.gates;by_id={i.id:i for i in rows}
        comments={i.id:[{'body':make_gate_comment('management','waiting',run=n+3)}]
                  for n,i in enumerate(self.gates)}
        self.before={}
        for n,issue in enumerate(self.settling):
            path=self.root/issue.identifier/'.stokowski/settlement.json';path.parent.mkdir(parents=True)
            record={'kind':'worker','phase':'report-unknown','issue_id':issue.id,'state':'investigate',
                'run':n+2,'attempt':1,'session_id':'retained-session-'+str(n),'result_text':'retained private result',
                'report_posted':False,'metrics':{'token_count':n+10}}
            path.write_text(json.dumps(record));self.before[path]=path.read_bytes()
        test=self
        class Reader(NativeReader):
            def __init__(self):self.snapshot_queries=[];self.comment_queries=[];self.gate_hydrations=[]
            async def fetch_candidate_issues(self,project,states):return [i for i in rows if i.state in states]
            async def fetch_issues_by_states(self,project,states):
                if 'Human Review' in states:
                    self.gate_hydrations.append(len(test.owner.running))
                return [i for i in rows if i.state in states]
            async def fetch_issue_snapshots(self,keys,*_):
                self.snapshot_queries.append(tuple(keys));await asyncio.sleep(0.001)
                return {key:(by_id[key],comments.get(key,[])) for key in keys}
            async def fetch_comments(self,key):
                self.comment_queries.append(key);return comments.get(key,[])
            async def fetch_issue_states_by_ids(self,keys):return {key:by_id[key].state for key in keys}
            async def fetch_issue(self,key,*_):return by_id[key]
            post_comment=AsyncMock(side_effect=AssertionError('historical Linear comment'))
            update_issue_state=AsyncMock(side_effect=AssertionError('historical Linear transition'))
        settlement_effect=AsyncMock(side_effect=AssertionError('historical settlement resumed'))
        class Owner(native.Orchestrator):
            _resume_settlement=settlement_effect
        self.reader=Reader();self.protected=_LinearClient(self.reader,SimpleNamespace())
        self.owner=Owner(self.root/'workflow.yaml','UIF')
        self.owner.workflow=SimpleNamespace(config=ServiceConfig(states={
            'investigate':StateConfig(name='investigate',type='agent',runner='codex',linear_state='active'),
            'management':StateConfig(name='management',type='gate',linear_state='review',allow_approval=False),
            'done':StateConfig(name='done',type='terminal')},workspace=WorkspaceConfig(root=str(self.root))))
        self.owner.cfg.linear_states.review='Human Review'
        self.owner._load_workflow=lambda:[]
        self.owner._ensure_linear_client=lambda:self.protected
        self.owner._publication_comments=AsyncMock(side_effect=lambda key:comments.get(key,[]))
        self.owner.pool=ConcurrencyPool(global_cap=64,per_project_caps={'UIF':1},paused={'UIF'})
        self.owner._claim_slot=Mock(side_effect=AssertionError('paused claim'))
        self.owner._dispatch=Mock(side_effect=AssertionError('paused dispatch'))
        self.owner._save_settlement=Mock(side_effect=AssertionError('historical original rewritten'))
        self.owner._transition=AsyncMock(side_effect=AssertionError('historical gate advanced'))
        self.owner._refresh_management_holds=AsyncMock(wraps=self.owner._refresh_management_holds)
        self.owner.ledger.path.parent.mkdir(parents=True,exist_ok=True)
        self.owner.ledger.path.write_text('{"type":"gate","original":"keep unchanged"}\n')
        self.ledger_before=self.owner.ledger.path.read_bytes()
        self.owner.ledger._append=Mock(side_effect=AssertionError('historical ledger write'))
        self.settlement_effect=settlement_effect
        install_native_intake_scope(SimpleNamespace(Orchestrator=Owner),SimpleNamespace(LinearClient=Reader),
            project='UIF',issues=(A,B))

    async def assert_no_effects(self):
        await asyncio.sleep(0)
        await asyncio.gather(*self.owner._tasks.values())
        self.settlement_effect.assert_not_awaited()
        self.owner._claim_slot.assert_not_called();self.owner._dispatch.assert_not_called()
        self.owner._transition.assert_not_awaited();self.owner._save_settlement.assert_not_called()
        self.owner.ledger._append.assert_not_called()
        self.reader.post_comment.assert_not_awaited();self.reader.update_issue_state.assert_not_awaited()
        self.assertEqual(self.owner.ledger.path.read_bytes(),self.ledger_before)
        self.assertEqual({path:path.read_bytes() for path in self.before},self.before)

    async def test_first_real_paused_poll_restores_seven_results_and_eighty_three_gates_once(self):
        import time
        started=time.monotonic()
        await self.owner._tick()
        self.assertEqual(len(self.owner.running),7)
        self.assertEqual({a.status for a in self.owner.running.values()},{'settling'})
        self.assertEqual({a.settlement_record['phase'] for a in self.owner.running.values()},{'report-unknown'})
        self.assertEqual(self.owner.claimed,{i.id for i in self.settling})
        self.assertEqual(self.owner._pending_gates,{i.id:'management' for i in self.gates})
        self.assertEqual({i.id:self.owner._issue_state_runs[i.id] for i in self.gates},
                         {i.id:n+3 for n,i in enumerate(self.gates)})
        self.assertEqual(self.reader.gate_hydrations,[7])
        self.assertEqual(self.reader.comment_queries,[])
        self.assertTrue(all(len(keys)<=16 for keys in self.reader.snapshot_queries))
        self.assertEqual(len(self.reader.snapshot_queries),9) # 7 historical batches plus Core's two selected-pair reads.
        self.assertLess(time.monotonic()-started,5)
        self.assertEqual({r['issue_id'] for r in self.owner._queued},{A,B})
        await self.assert_no_effects()
        prior=len(self.reader.snapshot_queries)
        await self.owner._tick()
        self.assertEqual(self.reader.gate_hydrations,[7])
        self.assertEqual(self.reader.snapshot_queries[prior:],[(A,B),(A,B)])
        self.assertTrue(all({i.id for i in args[0]}.issubset({A,B})
            for args,kwargs in self.owner._refresh_management_holds.await_args_list))
        await self.assert_no_effects()

    async def test_already_captured_older_gate_state_and_custody_are_not_reinterpreted(self):
        issue=self.gates[0]
        self.owner._pending_gates[issue.id]='captured-gate'
        self.owner._issue_current_state[issue.id]='captured-stage'
        self.owner._issue_state_runs[issue.id]=917
        self.owner._issue_workflow[issue.id]='captured-workflow'
        retained=SimpleNamespace(id=issue.id,identifier=issue.identifier,title='captured metadata')
        self.owner._last_issues[issue.id]=retained
        await self.owner._tick()
        self.assertEqual(self.owner._pending_gates[issue.id],'captured-gate')
        self.assertEqual(self.owner._issue_current_state[issue.id],'captured-stage')
        self.assertEqual(self.owner._issue_state_runs[issue.id],917)
        self.assertEqual(self.owner._issue_workflow[issue.id],'captured-workflow')
        self.assertIs(self.owner._last_issues[issue.id],retained)
        self.assertTrue(all(issue.id not in keys for keys in self.reader.snapshot_queries))
        self.assertEqual(len(self.owner._pending_gates),83)
        await self.assert_no_effects()
