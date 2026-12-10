"""Zero-egress joined qualification of the normal Core delivery lifecycle.

Actual Core dispatch/worker/report/checkpoint/transition/bookkeeping, actual
launcher, stock Author protocol/capture, independent full-candidate review and
deterministic publication sender run here. Only external credential/account,
provider RPC, GitHub/Linear effects and protected owner inputs are fixtures.
This is offline evidence, never a deployed issuer or delivery receipt.

The first scenario replaces the trusted local admission policy and external
effects, then executes the complete Core workflow and distinct refill. It does
not exercise the new standing Control issuer. The second and third scenarios execute
that real issuer, SQLite authority, standing-scope guard, Unix serialization,
Native proof installation and the actual scoped continuation through native
report/worker exit into independent-review admission. Their local candidate is
prepared by the real pre-Control checkpoint helper from the retained unresolved
Author original and sealed Stock result; no manual checkpoint or report seed is
used, and repeated preparation/Review entry preserves the same commit. It does not claim the
entire downstream workflow ran under that new standing claim. Generation two
registers a genuine false stopped completion in the fixture Authority, releases
it, CAS-grants and reclaims, restores Review on the same fence, and verifies
Publish holds without reviewer terminal evidence. It then runs the actual hosted
review adapter over the sealed candidate, captures its registered terminal,
runs the actual pre-reservation gate through Control's independent loopback,
wakes and enters the real first Publish binding. A separate already-claimed
Publish restore requires no new capture, attestation or CAS. The fixture cold
rehydrates completed Review metadata because its adapter join does not execute
Core's entire Review settlement callback. Its two process credentials and approved owner-input readers are explicit fixtures, so kernel
role isolation and deployed owner enrollment remain unqualified by this file.
"""

import asyncio
import base64
from contextlib import asynccontextmanager,nullcontext
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import socket
import sys
from threading import Lock, Thread, current_thread
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import test_stokowski_native_stock_author as stock_fixture

from uif.handoff_store import digest
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute, RouteAvailability
from uif.stokowski_cloudflare import launcher
from uif.stokowski_cloudflare.account_admission import AccountUsageEvidence, FreeRoute
from uif.stokowski_cloudflare.client import MODEL_RESERVATIONS
from uif.stokowski_cloudflare.stock_codex import _StockRPC
from uif.stokowski_foo_delivery_site import FooIndependentReviewer, bind_foo_independent_reviewer
from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority,encode_native_author_receipt
from uif.stokowski_native_git_publisher import (
    NativeGitPublisherSender, ProtectedGitPublicationReceipt, register_native_git_publication,
)
from uif.stokowski_native_provider_runner import NATIVE_STAGE_POLICIES, ReservedSender
from uif.stokowski_native_provider_runner import NativeStage
from uif.stokowski_provider_observer import bind_provider_observer
from uif.provider_pool import select_route
from uif.stokowski_native_stock_author import bind_stock_native_author
from uif.stokowski_native_terminal_settlement import (
    NativeTerminalReceipt, ProtectedNativeTerminalPort,
)
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_workers_ai_sender import WorkersAIReply, WorkersAIReservation, WorkersAISender


CORE = Path(os.environ.get('UIF_FULL_NATIVE_CORE',
    '/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages'))


class FullNativeDeliveryTest(unittest.IsolatedAsyncioTestCase):
    async def _isolate(self, *, include_retained=True):
        if os.environ.get('UIF_FULL_NATIVE_DELIVERY_CHILD')!='1':
            sources=[(CORE,os.environ.get('UIF_FULL_NATIVE_CORE_SHA256',
                '59b063610dea19c18b736d3949607712f4c3ad0d8187c9956e5d6019b29d0352'))]
            retained=Path('/opt/uif-stokowski/native-core-20261113-a1/python')
            if include_retained and CORE!=retained and retained.is_dir():
                sources.append((retained,'610cbf97a5f36c9dd305cfe456245a9efc29625287b44211adbd5cea77c3511f'))
            for core,pin in sources:
                with self.subTest(core=str(core),source_sha256=pin):
                    env={key:value for key,value in os.environ.items() if not key.startswith('GIT_CONFIG_')}
                    env.update(UIF_FULL_NATIVE_DELIVERY_CHILD='1',UIF_FULL_NATIVE_CORE=str(core),
                        UIF_FULL_NATIVE_CORE_SHA256=pin,
                        PYTHONPATH=str(Path(__file__).resolve().parents[2]/'src')+os.pathsep+
                        '/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages')
                    result=await asyncio.to_thread(subprocess.run,
                        [sys.executable,str(Path(__file__).resolve()),
                         'FullNativeDeliveryTest.'+self._testMethodName],env=env,text=True,
                        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=45)
                    self.assertEqual(result.returncode,0,result.stdout)
            return True
        return False

    async def test_normal_core_delivers_candidate_then_frees_slot_for_waiting_issue(self):
        if await self._isolate():return
        if not CORE.is_dir() or os.getuid() != 1000:
            self.skipTest('requires retained native Core and UID1000')
        expected=os.environ.get('UIF_FULL_NATIVE_CORE_SHA256',
            '59b063610dea19c18b736d3949607712f4c3ad0d8187c9956e5d6019b29d0352')
        self.assertEqual(sha256((CORE/'stokowski/orchestrator.py').read_bytes()).hexdigest(),expected)
        self.enterContext(patch.dict(os.environ, {
            'PATH':'/usr/bin:/bin', 'HOME':'/tmp', 'LANG':'C.UTF-8',
            'GIT_CONFIG_NOSYSTEM':'1', 'GIT_CONFIG_GLOBAL':'/dev/null',
            'GIT_AUTHOR_NAME':'Fixture', 'GIT_AUTHOR_EMAIL':'fixture@example.invalid',
            'GIT_COMMITTER_NAME':'Fixture', 'GIT_COMMITTER_EMAIL':'fixture@example.invalid',
        }, clear=True))
        sys.path.insert(0,str(CORE))
        self.addCleanup(lambda:sys.path.remove(str(CORE)))
        from stokowski import config, models, orchestrator, publication, runner
        from stokowski.pool import ConcurrencyPool
        for module in (orchestrator,runner,publication):
            self.assertEqual(Path(module.__file__).resolve().parent,CORE/'stokowski')
        # Installers mutate their existing normal hooks; preserve original
        # identities so this joined fixture cannot affect other test cases.
        for target,names in (
            (orchestrator.Orchestrator,('_dispatch','_is_eligible','_run_worker','_reconcile',
             '_announce_state','_publish_run_report','_on_worker_exit','_resume_settlement',
             '_save_settlement','_prepare_working_source')),
            (orchestrator.MultiOrchestrator,('start',)),
            (orchestrator,('run_turn',)),(runner,('run_turn',)),
        ):
            for name in names:
                self.enterContext(patch.object(target,name,getattr(target,name)))
        fixture = stock_fixture.StockNativeAuthorTests()
        self.addCleanup(fixture.doCleanups)
        await fixture.setup_fixture()
        root,base = fixture.root,fixture.base
        events=[]
        capture_holds=[]
        terminal_holds=[]
        from uif import stokowski_native_terminal_settlement as terminal_adapter
        original_require=terminal_adapter.require
        def trace_terminal(condition,reason):
            if not condition:terminal_holds.append(reason)
            return original_require(condition,reason)
        self.enterContext(patch.object(terminal_adapter,'require',side_effect=trace_terminal))
        from uif import stokowski_native_provider_runner as native_runner
        capture_native=native_runner._capture_native_review
        async def trace_capture(*args,**kwargs):
            try:return await capture_native(*args,**kwargs)
            except Exception as error:
                capture_holds.append(str(error))
                raise
        self.enterContext(patch.object(native_runner,'_capture_native_review',side_effect=trace_capture))
        issue = models.Issue(fixture.issue_id,'UIF-1','Change proof','Change proof.md to proved postimage.',
                             state='In Progress')
        waiting = models.Issue('00000000-0000-4000-8000-000000000004','UIF-2','Waiting job','Waiting job.',
                               state='Todo')
        waiting.blocked_by=[models.BlockerRef(id=issue.id,identifier=issue.identifier,state=issue.state)]
        issues={issue.id:issue,waiting.id:waiting}
        comments={key:[] for key in issues}
        pool=ConcurrencyPool(global_cap=1,per_project_caps={'UIF':1})
        states={
            'investigate':config.StateConfig(name='investigate',prompt='prompt.md',runner='codex',session='fresh',
                permission_mode='auto',transitions={'complete':'independent-review'}),
            'independent-review':config.StateConfig(name='independent-review',prompt='prompt.md',runner='codex',session='fresh',
                permission_mode='plan',publication={'role':'review'},transitions={'full-accept':'publish'}),
            'publish':config.StateConfig(name='publish',prompt='prompt.md',runner='codex',session='fresh',permission_mode='plan',
                publication={'role':'publish'},transitions={'complete':'done'}),
            'done':config.StateConfig(name='done',type='terminal',linear_state='terminal'),
        }
        service=config.ServiceConfig(workspace=config.WorkspaceConfig(root=str(root.parent)),
            tracker=config.TrackerConfig(project_slug='fixture'),states=states,
            delivery={'repo':'maldous/uif','base':'develop','origin':'https://github.com/maldous/uif.git'},workflow_dir=root.parent)
        owner=orchestrator.Orchestrator(root.parent/'workflow.yaml','UIF',pool=pool)
        (root.parent/'prompt.md').write_text('Complete the original issue using its exact admitted evidence.')
        owner.workflow_path.write_text(json.dumps({'projects':[{'name':'UIF',
            'tracker':{'project_slug':'fixture','api_key':'fixture-only'},
            'workspace':{'root':str(root.parent)},
            'delivery':{'repo':'maldous/uif','base':'develop','origin':'https://github.com/maldous/uif.git'},
            'states':{name:asdict(state) for name,state in states.items()}}],
            'agent':{'max_concurrent_agents':1}}))
        owner.workflow=config.WorkflowDefinition(service,'{{ issue.title }}')
        owner._issue_current_state[issue.id]='investigate'
        owner._issue_state_runs[issue.id]=1
        scope=publication.scope(issue)
        fixture.stage=replace(fixture.stage,run=1,attempt=0,scope_sha256=scope,permission_mode='auto')
        fixture.turn=replace(fixture.turn,run=1,attempt=0)
        now=datetime.now(timezone.utc)

        class LinearBoundary:
            async def fetch_issue(self,_id,*_): return issues.get(_id)
            async def fetch_comments(self,_id): return list(comments[_id])
            async def fetch_candidate_issues(self,*_,**__):
                waiting.blocked_by[0].state=issue.state
                return [value for value in issues.values() if value.state!='Done']
            async def fetch_issue_states_by_ids(self,ids):return {i:issues[i].state for i in ids}
            async def fetch_issues_by_states(self,*_,**__):return []
            async def fetch_issue_snapshots(self,ids,*_):return {i:(issues[i],list(comments[i])) for i in ids}
            async def create_comment(self,_id,body):
                row={'id':str(len(comments[_id])+1),'body':body,
                     'createdAt':now.isoformat(),'updatedAt':now.isoformat()}
                comments[_id].append(row)
                return True
            async def post_comment(self,_id,body):return await self.create_comment(_id,body)
            async def update_issue_state(self,_id,state):
                if state=='Done':raise AssertionError('terminal must use protected owner port')
                issues[_id].state=state
                return True
            async def _graphql(self,_query,variables):
                key=variables.get('issueId',issue.id)
                return {'issue':{'id':key,'project':{'slugId':'fixture'},
                    'comments':{'nodes':comments[key],'pageInfo':{'hasNextPage':False}}}}
        owner._linear=LinearBoundary()
        # The selected source and its exact controller-qualified owning comment
        # are trusted workspace/issuer inputs at the external boundary.
        selection={'repo':'maldous/uif','ref':'refs/heads/develop','commit':base,
                   'tree':fixture.git('rev-parse','HEAD^{tree}'),'branch':fixture.git('branch','--show-current')}
        source={'issue_id':issue.id,'scope_sha256':scope,'run':1,
                'human_context_sha256':publication.human_context([]),'selection':selection,'phase':'prepared'}
        comments[issue.id].append({'id':'source-original','body':'<!-- stokowski:report -->\n\n'
            +publication.WORKING_SOURCE_MARKER+json.dumps(publication.working_source_disposition(source))+' -->',
            'createdAt':now.isoformat(),'updatedAt':now.isoformat()})
        publication._save_working_source(root,source)
        second_root=root.parent/waiting.identifier
        subprocess.run(['/usr/bin/git','clone','-q',str(root),str(second_root)],check=True,
                       capture_output=True)
        subprocess.run(['/usr/bin/git','remote','set-url','origin','https://github.com/maldous/uif.git'],
                       cwd=second_root,check=True,capture_output=True)
        subprocess.run(['/usr/bin/git','update-ref','refs/remotes/origin/develop',base],
                       cwd=second_root,check=True,capture_output=True)
        second_source={**source,'issue_id':waiting.id,'scope_sha256':publication.scope(waiting)}
        comments[waiting.id].append({'id':'second-source-original','body':'<!-- stokowski:report -->\n\n'
            +publication.WORKING_SOURCE_MARKER+json.dumps(publication.working_source_disposition(second_source))+' -->',
            'createdAt':now.isoformat(),'updatedAt':now.isoformat()})
        publication._save_working_source(second_root,second_source)
        fixture.authority=AsyncMock(side_effect=lambda call:AuthorCaptureAuthority(
            base,('proof.md',),call.turn.invocation,True,True))
        native_owner=OrdinaryRouteOwner(root.parent,fixture.workspace_id,fixture.project_id,
                                        'maldous/uif',base,(fixture.route,))
        stock=bind_stock_native_author(native_owner,publication,route=fixture.route,stock=fixture.port.stock,
            owner_pid=fixture.port.owner_pid,credential_epoch=fixture.port.credential_epoch,
            assert_isolated=fixture.port.assert_isolated,capture_authority=fixture.authority,
            limit_id=fixture.port.limit_id,max_turn_seconds=fixture.port.max_turn_seconds,
            private_home=fixture.port.private_home,thread_tool_policy=fixture.tool_policy)
        direct=FreeRoute('b'*32,'@cf/openai/gpt-oss-20b',None,'c'*64)
        review_route=ProviderRoute('separate-review','cloudflare','workers-ai',direct.model,'d'*64,
            digest({'account_id':direct.account_id}),direct.credential_epoch_sha256,digest(asdict(direct)),
            fixture.workspace_id,fixture.project_id,'maldous/uif',frozenset({'review'}))
        publish_route=replace(review_route,route_id='protected-publish',provider='github',client='github',
                              model='protected-native-git',roles=frozenset({'publish'}))

        def project(route):
            return lambda evidence,request:RouteAvailability(route,request,'available',
                now.timestamp()-1,now.timestamp()+90,'e'*64,True,True,True)
        adapters=tuple(Adapter(route,AsyncMock(return_value=route),project(route),
            lambda evidence,request:frozenset({'author-general-coding'}) if request.role=='author' else frozenset())
                       for route in (fixture.route,review_route,publish_route))
        discovery=NormalProviderDiscovery(adapters,clock=lambda:now.timestamp(),interval=30,timeout=2)
        @asynccontextmanager
        async def reserve_review(request):
            async def send(bound):
                events.append('independent-review')
                payload=json.loads(json.loads(bound.body)['messages'][0]['content'].split('\n',1)[1])
                self.assertIn('proved postimage',json.dumps(payload['candidate']))
                report={'summary':'The complete original edit is present in the sealed candidate.',
                    'verdict':'approve','claims':[{'claim':'The requested proof text is committed.',
                    'evidence':'proof.md in the complete candidate diff','source':'sealed candidate'}],
                    'routing':{**payload['routing_binding'],'scope':'full-original-issue','scope_complete':True,
                        'unresolved_findings':[],'remaining_human_decision':False}}
                return WorkersAIReply(bound,'separate-review-original',direct.model,json.dumps(report),20)
            evidence=AccountUsageEvidence(direct,now.date().isoformat(),now,now+timedelta(seconds=90),
                                          0,0,True,True)
            yield WorkersAIReservation(request,evidence,0,MODEL_RESERVATIONS[direct.model],send)
        review_sender=WorkersAISender(direct,'review',now+timedelta(seconds=30),reserve_review,now=lambda:now)
        reviewer=bind_foo_independent_reviewer(publication,FooIndependentReviewer(
            adapters[1],AsyncMock(return_value=review_sender),AsyncMock(return_value=stock)))
        merged={}
        original_command=publication.command
        def external_command(path,*args):
            if args[:2]==('git','ls-remote'):
                return base+'\trefs/heads/develop'
            if args[0]!='gh':return original_command(path,*args)
            binding=publication.read(path,publication.RECORD)['binding']
            pr={'number':17,'url':'https://github.com/maldous/uif/pull/17','state':'MERGED',
                'mergedAt':now.isoformat(),'headRefOid':binding['candidate'],'headRefName':binding['branch'],
                'baseRefName':'develop','headRepository':{'nameWithOwner':'maldous/uif'},
                'mergeCommit':{'oid':binding['candidate']},'statusCheckRollup':[]}
            if args[:2]==('gh','api') and '/compare/' in args[2]:return json.dumps({'status':'identical'})
            if args[:2]==('gh','api'):return json.dumps([
                {'ref':'refs/heads/'+binding['branch'],'object':{'sha':binding['candidate']}}] if str(path) in merged else [])
            if args[:3]==('gh','pr','list'):return json.dumps([pr] if str(path) in merged else [])
            if args[:3]==('gh','pr','view'):return json.dumps(pr)
            raise AssertionError('unexpected external command '+repr(args))
        self.enterContext(patch.object(publication,'command',side_effect=external_command))
        async def protected_publish(request):
            await request.assert_current()
            self.assertEqual(fixture.git('rev-parse','HEAD'),request.binding.candidate)
            self.assertEqual(fixture.git('show',request.binding.candidate+':proof.md'),'proved postimage')
            events.append('protected-publication')
            merged[str(request.workspace)]=request.operation
            return ProtectedGitPublicationReceipt(request.binding,request.operation,request.binding.candidate,
                                                   'https://github.com/maldous/uif/pull/17')
        async def reserve_publish(stage,choice,review=None):
            registered=register_native_git_publication(stage,runner=publish_route.client,
                model=publish_route.model,publication=publication)
            self.assertEqual(registered.operation,choice.observation.request.operation_id)
            return ReservedSender(stage,publish_route.route_id,publish_route.client,publish_route.model,
                registered.operation,NativeGitPublisherSender(registered,publication,protected_publish),
                selected_route=publish_route)
        terminal_receipts={}
        async def terminal_submit(request):
            await request.assert_current()
            self.assertEqual(request.original.publication_operation,
                             merged[str(root.parent/request.original.issue_identifier)])
            events.append('protected-terminal')
            issues[request.original.issue_id].state=request.original.target_state
            terminal_receipts[request.original.operation]=NativeTerminalReceipt(request.original.operation,
                digest(asdict(request.original)),'applied','f'*64)
        terminal=ProtectedNativeTerminalPort('UIF','maldous/uif',terminal_submit,
            AsyncMock(side_effect=lambda original:terminal_receipts.get(original.operation)))
        release=MixedRoutingRelease(discovery,replace(native_owner,routes=tuple(a.route for a in adapters)),
            hosted=((review_route,reviewer),),stock_author=stock,protected_publisher=(publish_route,reserve_publish),
            native_terminal_port=terminal,native_stage_policies=dict(NATIVE_STAGE_POLICIES),
            native_managed_projects=frozenset({'UIF'}))
        # This root-owned fixture policy represents the trusted owner boundary;
        # it is not an installed claim or an enrollment derived from a model.
        policy={'provider_mode':'codex','projects':['UIF'],'credentials':'/protected/unused-credential','accounts':dict(zip(
            ('UIF','OffMenu','ANQR','CIX','CQ'),(letter*32 for letter in 'abcde'))),
            'admissions':{issue.id:{name:{'project':'UIF','scope_sha256':scope,'attempt':'original-'+name,
                'read_paths':[],'write_roots':['proof.md'] if name=='investigate' else []}
                for name in ('investigate','independent-review','publish')}}}
        policy['admissions'][waiting.id]={name:{'project':'UIF','scope_sha256':publication.scope(waiting),
            'attempt':'second-'+name,'read_paths':[],'write_roots':['proof.md'] if name=='investigate' else []}
            for name in ('investigate','independent-review','publish')}
        self.enterContext(patch.object(launcher,'_protected_json',return_value=policy))
        launcher.configure(runner,orchestrator,publication,policy=Path('/protected/offline-policy'),
                           database=root.parent/'offline-budget.sqlite')
        bind_mixed_routing(release)(orchestrator,publication)
        # Refresh through the real discovery path; no provider turn is entered.
        discovery_stop=asyncio.Event()
        discovery_task=asyncio.create_task(discovery.run(discovery_stop.wait))
        async def stop_discovery():
            discovery_stop.set()
            await discovery_task
        self.addAsyncCleanup(stop_discovery)
        async with asyncio.timeout(2):
            while any(discovery.observed(adapter.route.route_id) is None for adapter in adapters):
                await asyncio.sleep(0)
        request_patch,_=fixture.protocol()
        protocol_request=fixture.request.side_effect
        async def model_rpc(name,params):
            if name=='config/read' and params.get('cwd')==str(second_root):
                fixture.root=second_root
                fixture.thread_result['cwd']=str(second_root)
                fixture.thread_result['runtimeWorkspaceRoots']=[str(second_root)]
                fixture.thread_result['sandbox']['writableRoots']=[str(second_root)]
            return await protocol_request(name,params)
        fixture.request.side_effect=model_rpc
        async def completion():
            report='```json\n'+json.dumps({'summary':'Updated proof.md as requested.','verdict':'complete',
                'routing':{'issue':fixture.root.name,'state':'investigate','run':1}})+'\n```'
            return {'method':'turn/completed','params':{'threadId':fixture.thread,'turn':{
                'id':'turn-1','status':'completed','error':None,'itemsView':'summary',
                'items':[{'type':'agentMessage','phase':'final_answer','text':report}]}}}
        self.enterContext(request_patch)
        self.enterContext(patch.object(_StockRPC,'receive',side_effect=completion))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline fixture prohibits network')))
        self.assertTrue(owner._claim_slot(issue.id))
        owner._dispatch(issue)
        task=owner._tasks.get(issue.id)
        attempt=owner.running.get(issue.id)
        self.assertIsNotNone(task,'Normal launcher did not admit the enrolled issue')
        await asyncio.wait_for(asyncio.shield(task),10)
        self.assertTrue((root/'.stokowski/settlement.json').exists(),
                        repr((getattr(attempt,'status',None),getattr(attempt,'error',None),owner.retry_attempts)))
        settlement=publication.read(root,Path('.stokowski/settlement.json'))
        self.assertEqual(settlement.get('target'),'independent-review',
            'Actual Author hold: '+repr(settlement))
        self.assertIsNotNone(settlement.get('provider_receipt',{}).get('author_workspace_receipt'))
        self.assertEqual((root/'proof.md').read_text(),'proved postimage\n')
        # Drive the same ordinary periodic loop; select no issue manually after
        # the first admission. Any missing binding is reported with its stage.
        for _ in range(8):
            await asyncio.sleep(1.05)
            await owner._tick()
            tasks=list(owner._tasks.values())
            if tasks:await asyncio.wait_for(asyncio.gather(*tasks),10)
            if issue.state=='Done':break
        observed=publication.read(root,Path('.stokowski/settlement.json'))
        diagnostic=None
        if issue.state!='Done':
            stage=NativeStage(issue.id,issue.identifier,'independent-review','review',1,0,scope,'plan',root)
            snapshot=await bind_provider_observer(discovery,release.observe_owner.bind(publication))(stage)
            diagnostic=repr(snapshot)
            if snapshot is not None:
                diagnostic=repr(select_route(snapshot.request,routes=snapshot.routes,
                    observations=snapshot.observations,now=snapshot.now,owner_paused=False,pending_original=False,
                    registered_clients=snapshot.registered_clients))
        self.assertEqual(issue.state,'Done','Joined delivery held at '+repr({
            'settlement_state':observed.get('state'),'phase':observed.get('phase'),'error':observed.get('error'),
            'current':owner._issue_current_state,'retry':owner.retry_attempts,
            'running':{k:(a.state_name,a.status,a.error) for k,a in owner.running.items()},
            'events':events,'eligible':owner._is_eligible(issue),'pool':pool.snapshot(),
            'capture_holds':capture_holds,'terminal_holds':terminal_holds,'selection':diagnostic}))
        self.assertEqual(events,['independent-review','protected-publication','protected-terminal'])
        self.assertNotIn(issue.id,owner.running)
        self.assertNotIn(issue.id,owner.claimed)
        self.assertEqual(pool.project_running('UIF'),0)
        await owner._tick()
        second_task=owner._tasks.get(waiting.id)
        self.assertIsNotNone(second_task,'The ordinary intake did not refill the waiting issue')
        await asyncio.wait_for(asyncio.shield(second_task),10)
        second=publication.read(second_root,Path('.stokowski/settlement.json'))
        self.assertEqual(second['state'],'investigate')
        self.assertEqual(second['target'],'independent-review')
        self.assertNotEqual(second['provider_receipt']['invocation'],settlement['provider_receipt']['invocation'])
        self.assertEqual((second_root/'proof.md').read_text(),'proved postimage\n')

    async def test_control_socket_actual_authority_installs_same_candidate_proof(self):
        if await self._isolate(include_retained=False):return
        await self._control_socket_candidate_proof(reclaimed=False)

    async def test_reclaimed_control_socket_hosted_review_attests_and_restores_publish(self):
        if await self._isolate(include_retained=False):return
        await self._control_socket_candidate_proof(reclaimed=True)

    async def _control_socket_candidate_proof(self, *, reclaimed):
        """Biggest new custody join; not a second fabricated full delivery.

        Real SQLite Authority, Control grant CAS/journal, IPC grammar and Native
        candidate verification join here. Separate Unix role credentials are
        fixture inputs; this cannot qualify production kernel role isolation.
        """
        if not CORE.is_dir() or os.getuid()!=1000:self.skipTest('requires selected Core and UID1000')
        self.assertEqual(sha256((CORE/'stokowski/orchestrator.py').read_bytes()).hexdigest(),
                         '59b063610dea19c18b736d3949607712f4c3ad0d8187c9956e5d6019b29d0352')
        sys.path.insert(0,str(CORE))
        self.addCleanup(lambda:sys.path.remove(str(CORE)))
        self.enterContext(patch.dict(os.environ,{'PATH':'/usr/bin:/bin','HOME':'/tmp',
            'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null',
            'GIT_AUTHOR_NAME':'Fixture','GIT_AUTHOR_EMAIL':'fixture@example.invalid',
            'GIT_COMMITTER_NAME':'Fixture','GIT_COMMITTER_EMAIL':'fixture@example.invalid'},clear=True))
        from stokowski import config,models,orchestrator,publication
        from uif.effect_authority import AuthorityIdentity,Scope,SourcePin,Completion,ReleaseRequest
        from uif.quota_handoff import LinearKey
        from uif.stokowski_cloudflare.remote_authority import AccessTransport,NativeAssignment,RemoteAuthority
        from uif.stokowski_cloudflare.native_composition import NativeComposition
        from uif.stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
        from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
        from uif.stokowski_control_normal_delivery import (
            ApprovedNormalDeliveryPlan,NativeNormalDeliveryCandidate,NormalDeliveryGrant,ReclaimedOrdinaryGrant,
            bind_control_normal_delivery,verify_normal_delivery_continuation,
        )
        from uif.stokowski_native_git_publisher import validated_git_publication_binding
        from uif.stokowski_native_stock_author import reserve_stock_native_author
        from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission
        from uif.stokowski_normal_delivery_runtime import bind_normal_delivery_runtime
        from uif.stokowski_native_provider_runner import install_provider_runner
        from uif import stokowski_normal_delivery_transport as ipc
        from uif.handoff_store import Hold,wire
        fixture=stock_fixture.StockNativeAuthorTests()
        self.addCleanup(fixture.doCleanups)
        await fixture.setup_fixture()
        root,base=fixture.root,fixture.base
        if reclaimed:root.chmod(0o700)
        issue=models.Issue(fixture.issue_id,'UIF-1','Candidate','Apply the exact tracked proof edit.',state='In Progress')
        scope_sha=publication.scope(issue)
        fixture.stage=replace(fixture.stage,run=1,attempt=0,scope_sha256=scope_sha)
        fixture.turn=replace(fixture.turn,run=1,attempt=0)
        fixture.call=replace(fixture.call,stage=fixture.stage,turn=fixture.turn)
        fixture.choice=replace(fixture.choice,observation=replace(fixture.choice.observation,
            request=replace(fixture.choice.observation.request,scope_sha256=scope_sha)))
        source=SourcePin('maldous/uif','develop',base,base,fixture.git('rev-parse','HEAD^{tree}'))
        original_command=publication.command
        def remote_git(path,*args):
            if args[:2]==('git','ls-remote'):return base+'\trefs/heads/develop'
            return original_command(path,*args)
        self.enterContext(patch.object(publication,'command',side_effect=remote_git))
        sender=await reserve_stock_native_author(fixture.stage,fixture.choice,fixture.port)
        request_patch,frames=fixture.protocol()
        author_report='```json\n'+json.dumps({'summary':'The exact tracked proof edit is complete.',
            'verdict':'complete','routing':{'issue':issue.identifier,'state':'investigate','run':1}})+'\n```'
        completed={'method':'turn/completed','params':{'threadId':fixture.thread,'turn':{
            'id':'turn-1','status':'completed','error':None,'itemsView':'summary',
            'items':[{'type':'agentMessage','phase':'final_answer','text':author_report}]}}}
        with request_patch,patch.object(_StockRPC,'receive',AsyncMock(return_value=completed)):
            result=await sender.invoke(fixture.call)
        self.assertEqual((root/'proof.md').read_text(),'proved postimage\n')
        self.assertIsNotNone(result.author_receipt)
        info=root.stat()
        key=LinearKey(fixture.workspace_id,fixture.project_id,issue.id)
        scope=Scope('1447590493',key)
        config_path=root.parent/'authority.json'
        engine_config={'workspace_id':key.workspace_id,
            'project_id':'00000000-0000-4000-8000-000000000099','repository_id':'legacy-fixture',
            'authority_id':'joined-native-fixture','deployment_sha256':'a'*64,'policy_sha256':'b'*64,
            'quota_authority_id':'quota','quota_verification_sha256':'c'*64,'lease_seconds':300,
            'peers':{name:{'role':name,'session_id':name+'-session'} for name in ('native','control','quota')}}
        repository=Path(__file__).resolve().parents[2]
        normal_members=('authority.mjs','normal-delivery.mjs','receiver.py','foo_normal_delivery_pins.py',
            'engine-bridge.mjs','protocol.mjs','source-overlay.mjs','chat-tool-envelope.mjs',
            'fresh-assessment-report.mjs','openrouter-metadata.mjs','local-linear-binding.mjs')
        release_sha=digest({name:sha256((repository/'services/shared-authority'/name).read_bytes()).hexdigest()
                            for name in normal_members})
        config_path.write_text(json.dumps({'configuration':engine_config,'trust':None,'normal_delivery':{
            'schema':'uif.foo-normal-delivery-standing/1',
            'installation_sha256':digest({'configuration':engine_config,'trust':None}),
            'release_sha256':release_sha,'native_session':'native-session','control_session':'control-session'}}))
        process=subprocess.Popen(['/usr/bin/node',str(repository/'services/shared-authority/engine-bridge.mjs'),
            str(root.parent/'authority.sqlite'),str(config_path)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,text=True,env={'PATH':'/usr/bin:/bin','LANG':'C'})
        self.assertEqual(json.loads(process.stdout.readline()),{'ready':True})
        def stop_engine():
            process.stdin.close()
            try:process.wait(timeout=3)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
            process.stdout.close();process.stderr.close()
        self.addCleanup(stop_engine)
        lock=Lock();calls=[];authority_errors=[]
        def engine(peer,path,body=None,**options):
            with lock:
                calls.append((peer,path))
                process.stdin.write(json.dumps({'peer':peer,'path':path,
                    'body':None if body is None else base64.b64encode(wire(body)).decode(),'permit':None,
                    'normal_only':not options.get('bootstrap',False) and (path.startswith('/v1/ordinary/delivery/') or path in {'/v1/grant','/v1/claim','/v1/claim/observe','/v1/claim/attempt','/v1/attempt/attest',
                        '/v1/ordinary/delivery/current','/v1/ordinary/delivery/read',
                        '/v1/ordinary/delivery/continue','/v1/transition/original'})})+'\n')
                process.stdin.flush()
                response=json.loads(process.stdout.readline())
            value=json.loads(base64.b64decode(response['body']))
            if response['status']==404 and options.get('allow_absent'):return None
            if response['status']!=200:
                authority_errors.append((path,value['error']));raise Hold(path+': '+value['error'])
            return value
        engine('control','/v1/control',{'request_id':'fixture-start','expected_coordinator_epoch':1,'stopped':False})
        engine('control','/v1/project/enroll',{'request_id':'fixture-uif','expected_coordinator_epoch':2,
            'binding':{'project':'UIF','workspace_id':key.workspace_id,'project_id':key.project_id,
                       'repository_id':scope.repository_id,'repository':'maldous/uif'},'evidence_sha256':'d'*64})
        installation=engine('control','/v1/status')['installation_sha256']
        native=AuthorityIdentity(engine_config['authority_id'],'a'*64,'b'*64,'native-session')
        control=replace(native,session_id='control-session')
        now=int(datetime.now(timezone.utc).timestamp())
        first=FirstOrdinaryGrant('first-grant',scope,source,native.session_id,'author-original','d'*64,
                                now+240,'e'*64,65536)
        engine('control','/v1/grant',first.body())
        assignment=NativeAssignment(scope,source,'d'*64,scope_sha,2,(first.attempt_id,),
                                    expected_grant_sha256=digest(first.body()['grant']))
        native_transport=AccessTransport('https://fixture.invalid','/unused')
        native_transport.request=lambda path,body=None,**kw:engine('native',path,body,**kw)
        control_transport=AccessTransport('https://fixture.invalid','/unused')
        control_transport.request=lambda path,body=None,**kw:engine('control',path,body,**kw)
        remote=RemoteAuthority(native_transport,native=native,quota_issuer=None,route=None,
            repository_id=engine_config['repository_id'],workspace_id=key.workspace_id,
            project_id=engine_config['project_id'],
            clock=lambda:datetime.now(timezone.utc))
        original_claim=remote.acquire(assignment,first.attempt_id,project='UIF')
        stopped_claim=None
        if reclaimed:
            # Register the authentic false completion and release of the exact
            # existing lease before granting/reclaiming generation two.
            stopped_claim=original_claim
            stopped={'schema':'uif.claimed-author-stopped-completion/1',
                'disposition':'stopped-before-author','fence':asdict(stopped_claim.lease.fence),
                'attempt_id':first.attempt_id,'claim_request_id':assignment.claim(native).request_id,
                'grant_sha256':digest(first.body()['grant']),'admission_original_sha256':'1'*64,
                'before_author_evidence_sha256':'2'*64,'workspace_quiescence_sha256':'3'*64}
            completion=Completion(stopped_claim.lease.fence,False,digest(stopped))
            engine('control','/v1/attest',{'request_id':'stopped-attest',
                'fact':{'kind':'completion','completion':asdict(completion)}})
            release_request=ReleaseRequest(native,completion,digest({'release':asdict(completion)}))
            # Bootstrap completion is outside the new normal continuation lane;
            # use the real authenticated generic release API, not an invented receipt.
            released=remote._validated_release(release_request,engine('native','/v1/release',{
                'request_id':release_request.request_id,'completion':asdict(completion)}))
            old=first
            first=ReclaimedOrdinaryGrant(**{**asdict(old),'scope':old.scope,'source':old.source,
                'request_id':'reclaimed-grant','attempt_id':'reclaimed-author',
                'reconstruction_sha256':'7'*64},previous=stopped_claim.lease,
                previous_release=released,previous_grant_sha256=stopped['grant_sha256'],
                stopped_predecessor=stopped)
            engine('control','/v1/grant',first.body(),bootstrap=True)
            assignment=replace(assignment,attempts=(first.attempt_id,),
                reconstruction_sha256=first.reconstruction_sha256,previous=stopped_claim.lease,
                previous_completion_sha256=completion.receipt_sha256,expected_grant_sha256=None)
            original_claim=remote.acquire(assignment,first.attempt_id,project='UIF')
            self.assertEqual(original_claim.lease.fence.generation,2)
            self.assertNotEqual(original_claim.lease.fence.lease_id,stopped_claim.lease.fence.lease_id)
        placement={'path':str(root),'device':info.st_dev,'inode':info.st_ino,
            'git_config_sha256':sha256((root/'.git/config').read_bytes()).hexdigest(),
            'prepared_tree_sha256':source.tree}
        if reclaimed:
            from uif.stokowski_cloudflare.native_composition import workspace_recovery_digest
            placement['prepared_tree_sha256']=workspace_recovery_digest(root)
        admission=WritableNativeAuthorAdmission('UIF',issue.identifier,assignment,root,
            (info.st_dev,info.st_ino),('proof.md',),digest(placement))
        delivery=NormalDeliveryGrant(first,'delivery-original',(
            ('investigate',first.attempt_id),('independent-review','review-original'),('publish','publish-original')),
            True,False)
        plan=ApprovedNormalDeliveryPlan(admission,delivery)
        composition=NativeComposition(remote,'/fixture/selected-native')
        owner=orchestrator.Orchestrator(root.parent/'workflow.yaml','UIF')
        owner.workflow=config.WorkflowDefinition(config.ServiceConfig(workspace=config.WorkspaceConfig(
            root=str(root.parent)),tracker=config.TrackerConfig(project_slug='fixture'),
            delivery={'repo':'maldous/uif','base':'develop','origin':'https://github.com/maldous/uif.git'},
            states={'investigate':config.StateConfig(name='investigate',runner='codex',session='fresh',
                permission_mode='auto',transitions={'complete':'independent-review'}),
                'independent-review':config.StateConfig(name='independent-review',runner='codex',
                    session='fresh',permission_mode='plan',publication={'role':'review'})}),'')
        attempt=models.RunAttempt(issue.id,issue.identifier,state_name='investigate',session_id=result.session_id)
        attempt.status='succeeded';attempt.result_text=result.text;attempt.workspace_path=str(root)
        route={**asdict(fixture.route),'roles':sorted(fixture.route.roles)}
        attempt.native_provider_receipt={'route_id':fixture.route.route_id,'client':fixture.route.client,
            'model':fixture.route.model,'invocation':result.turn.invocation,'role':'author',
            'selected_route':route,'session_id':result.session_id,
            'author_workspace_receipt':encode_native_author_receipt(result.author_receipt).decode(),
            'stock_author_proof':asdict(result.stock_author_proof)}
        owner.running[issue.id]=attempt
        owner._tasks[issue.id]=asyncio.current_task();owner.claimed.add(issue.id)
        owner._issue_current_state[issue.id]='investigate';owner._issue_state_runs[issue.id]=1
        # Use the installed Native receipt-preservation seam when hydrating the
        # already captured terminal; do not fabricate a successful settlement.
        self.enterContext(patch.object(orchestrator.Orchestrator,'_new_settlement',
                                      orchestrator.Orchestrator._new_settlement))
        install_provider_runner(orchestrator,publication,AsyncMock(return_value=None),
                                managed_projects=frozenset({'UIF'}))
        from uif.stokowski_trial_original import retain_trial_original
        self.enterContext(patch.object(orchestrator.Orchestrator,'_save_settlement',orchestrator.Orchestrator._save_settlement))
        retain_trial_original(orchestrator,publication,issue_id=issue.id,workspace=root,scope=scope_sha,route=fixture.route,ordinary=True)
        original=owner._new_settlement(issue,attempt)
        original.update(scoped_author_original={'attempt_id':first.attempt_id,'scope_sha256':scope_sha,
            'workspace_sha256':admission.placement_sha256},scoped_author_delivery=True)
        attempt.settlement_record=original
        from stokowski.pool import ConcurrencyPool
        owner.pool=ConcurrencyPool(global_cap=1,per_project_caps={'UIF':1})
        self.assertTrue(owner.pool.try_claim('UIF'))
        owner._slot_held.add(issue.id)
        owner._linear=SimpleNamespace(fetch_issue=AsyncMock(return_value=issue),fetch_comments=AsyncMock(return_value=[]),
            _graphql=AsyncMock(return_value={'issue':{'comments':{'nodes':[],'pageInfo':{'hasNextPage':False}}}}))
        from uif.stokowski_normal_candidate_checkpoint import prepare_normal_author_candidate
        async def prepare_candidate(owner,issue,attempt,admission):
            return await prepare_normal_author_candidate(composition=composition,publication=publication,
                port=fixture.port,owner=owner,issue=issue,attempt=attempt,admission=admission)
        self.assertFalse((root/publication.BINDING).exists())
        self.assertEqual(publication.read(root,Path('.stokowski/settlement.json'))[
            'uif1359_ordinary_author_original']['disposition'],'unresolved')
        binding=await prepare_candidate(owner,issue,attempt,admission)
        prepared_head=fixture.git('rev-parse','HEAD')
        self.assertEqual(binding['candidate'],prepared_head)
        self.assertEqual(await prepare_candidate(owner,issue,attempt,admission),binding)
        self.assertEqual(fixture.git('rev-parse','HEAD'),prepared_head)
        self.assertFalse(attempt.report_posted)
        candidate=NativeNormalDeliveryCandidate(validated_git_publication_binding(binding),
            fixture.git('rev-parse','HEAD^{tree}'),first.attempt_id,
            sha256(encode_native_author_receipt(result.author_receipt)).hexdigest(),
            admission.workspace_directory)
        journal=root.parent/'control-journal';journal.mkdir(mode=0o700)
        advance=bind_control_normal_delivery(control_uid=os.geteuid(),control_identity=control,
            native_identity=native,installation_sha256=installation,transport=control_transport,
            original_directory=journal,read_approved_plan=lambda hint:plan,
            pin_approved_plan=lambda hint:digest(plan.proof()),observe_candidate=lambda plan:candidate,
            observe_source=lambda expected:CurrentOrdinarySource(source,base,root.parent/'source.bundle','c'*64),
            read_native_claim=remote.read_claim,verify_native_claim=remote.verify_claim,
            clock=lambda:datetime.now(timezone.utc).timestamp())
        endpoint=OwnerEndpoint(root.parent/'control.sock',os.geteuid())
        # Only the two externally authenticated process credentials are mocked.
        # The session-role checks inside the actual SQLite Authority remain real.
        fake_native_uid=1001
        role_os=SimpleNamespace(**{name:getattr(os,name) for name in dir(os) if name!='geteuid'},
            geteuid=lambda:os.geteuid() if current_thread().name=='fixture-control' else fake_native_uid)
        real_peer=ipc._peer_equals
        def fixture_peer(connection,uid):
            return real_peer(connection,os.geteuid() if uid==fake_native_uid else uid)
        server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);server.bind(str(endpoint.path));server.listen(2)
        self.addCleanup(server.close)
        ingress=ipc.bind_control_normal_delivery_ingress(control_uid=os.geteuid(),native_uid=fake_native_uid,
            release_sha256='9'*64,advance=advance)
        errors=[]
        def serve():
            try:
                for _ in range(6 if reclaimed else 3):ingress(server.accept()[0])
            except Exception as error:errors.append(error)
        with patch.object(ipc,'os',role_os),patch.object(ipc,'_peer_equals',side_effect=fixture_peer):
            thread=Thread(target=serve,name='fixture-control',daemon=True);thread.start()
            client=ipc.bind_native_normal_delivery_client(endpoint=endpoint,native_uid=fake_native_uid,
                                                         release_sha256='9'*64)
            hint=OrdinaryAdmissionCandidate('UIF',issue.id,scope_sha)
            try:proof=await asyncio.to_thread(client,hint,action='advance')
            except Exception as error:
                self.fail('Control ingress held: '+repr(errors)+'; client '+repr(error))
            recovered=await asyncio.to_thread(client,hint,action='read')
        self.assertFalse(errors,repr(errors))
        self.assertEqual(proof,recovered)
        self.assertEqual(calls.count(('control','/v1/ordinary/delivery/continue')),1)
        verify_normal_delivery_continuation(proof,admission=admission,remote=remote,
            control_identity=control,installation_sha256=installation)
        self.assertEqual(remote.read_claim('UIF',issue.id,False).lease,original_claim.lease)
        config_sha=sha256((root/'.git/config').read_bytes()).hexdigest()
        template={'project':'UIF','grant_sha256':proof.predecessor_grant_sha256,'assignment':{
            'attempts':[first.attempt_id],'scope_sha256':scope_sha,'source':asdict(source),
            'reconstruction_sha256':assignment.reconstruction_sha256,'git_config_sha256':config_sha,
            'prepared_tree_sha256':source.tree,'workspace_binding':{
                'path':str(root),'device':info.st_dev,'inode':info.st_ino}}}
        composition._provisioned_record=lambda *_:template
        if reclaimed:
            composition._provisioned_record=lambda *_:self.fail('Reclaimed restore consulted first provisioned row')
            composition.observe_writable_author_workspace=lambda claim,locator:(admission,{
                'workspace':placement,'workspace_receipt_sha256':digest(placement)})
        current=composition.install_normal_delivery(owner,issue,attempt,proof)
        self.assertEqual(current.lease,original_claim.lease)
        admitted=composition.ordinary_admissions('UIF',issue.id,scope_sha)
        self.assertEqual(set(admitted),{'investigate','independent-review','publish'})
        self.assertEqual(admitted['independent-review']['review_of'],first.attempt_id)
        self.assertEqual(composition.normal_delivery_proof(issue.id),proof)
        self.assertEqual(fixture.git('rev-parse','HEAD'),binding['candidate'])
        # Drive the new launcher continuation into its actual captured native
        # report/worker-exit/transition hooks, with the socket-read proof above.
        posts=[]
        class ReportBoundary:
            async def fetch_issue(self,*_):return issue
            async def fetch_comments(self,*_):return list(posts)
            async def post_comment(self,key,body):
                posts.append({'id':str(len(posts)+1),'body':body,
                    'createdAt':datetime.now(timezone.utc).isoformat(),
                    'updatedAt':datetime.now(timezone.utc).isoformat()})
                return True
            async def _graphql(self,*_):
                return {'issue':{'comments':{'nodes':posts,'pageInfo':{'hasNextPage':False}}}}
            async def update_issue_state(self,*_):return True
        owner._linear=ReportBoundary()
        for target,names in ((orchestrator.Orchestrator,('_dispatch','_is_eligible','_run_worker',
                '_announce_state','_publish_run_report','_on_worker_exit','_resume_settlement','_save_settlement')),
                (orchestrator.MultiOrchestrator,('start',)),(orchestrator,('run_turn',)),):
            for name in names:self.enterContext(patch.object(target,name,getattr(target,name)))
        composition.installation=lambda:{'assignments':{},'workspace_root':str(root.parent),
            'coordinator_epoch':2,'workspace_id':key.workspace_id}
        callbacks=bind_normal_delivery_runtime(composition=composition,installation_sha256=installation,
            control_identity=control,read_approved_plan=lambda hint:plan,
            review_owner_ready=lambda plan:True,publisher_owner_ready=lambda plan:True,
            read_control=client,read_admission=lambda *_:admission,scope_for=publication.scope,
            prepare_candidate=prepare_candidate,publication=publication)
        async def legacy_settle(*_):raise AssertionError('ordinary delivery entered Author-only settlement')
        policy={'provider_mode':'codex','projects':['UIF'],'accounts':dict(zip(
            ('UIF','OffMenu','ANQR','CIX','CQ'),(letter*32 for letter in 'abcde'))),'admissions':{}}
        with patch.object(launcher,'_protected_json',return_value=policy), \
                patch.object(ipc,'os',role_os),patch.object(ipc,'_peer_equals',side_effect=fixture_peer):
            from stokowski import runner
            launcher.configure(runner,orchestrator,publication,policy=Path('/fixture/normal-policy'),
                database=root.parent/'normal-budget.sqlite',authority_lifecycle=composition,
                author_admission=lambda *_:admission,bind_author_dispatch=lambda *_:nullcontext(),
                settle_author_dispatch=legacy_settle,continue_author_dispatch=callbacks.continue_dispatch,
                normal_delivery_ready=callbacks.normal_delivery_ready)
            self.assertTrue(await owner._resume_settlement(issue,attempt))
            if not reclaimed:await asyncio.to_thread(thread.join,3)
        self.assertFalse(errors,repr(errors))
        self.assertEqual(calls.count(('control','/v1/ordinary/delivery/continue')),1)
        self.assertEqual(owner._issue_current_state[issue.id],'independent-review')
        self.assertTrue(posts)
        self.assertEqual(fixture.git('rev-parse','HEAD'),prepared_head,
            'Control reply recovery or Review entry created a second checkpoint')
        self.assertEqual(publication.read(root,publication.BINDING),binding)
        retained=publication.read(root,Path('.stokowski/settlement.json'))
        self.assertEqual((retained['state'],retained['phase'],retained['target']),
                         ('investigate','complete','independent-review'))
        self.assertEqual(composition.ordinary_admissions('UIF',issue.id,scope_sha)['independent-review']['attempt'],
                         'review-original')
        if reclaimed:
            from uif import stokowski_normal_delivery_native as normal
            for stage in ('review-original',):
                try:current=normal.advance(composition,composition.normal_delivery_proof(issue.id),stage)
                except Hold as error:self.fail(str(error)+repr(authority_errors))
                self.assertEqual(current.lease.fence,original_claim.lease.fence)
                with patch.object(ipc,'os',role_os),patch.object(ipc,'_peer_equals',side_effect=fixture_peer):
                    cold=await asyncio.to_thread(client,hint,action='read')
                composition._normal_deliveries.clear()
                composition.install_normal_delivery(owner,issue,None,cold)
                self.assertEqual(composition.normal_delivery_proof(issue.id),cold)
                self.assertEqual(cold.claim.attempt_id,stage)
                self.assertIsNone(cold.assignment.expected_grant_sha256)
            # This custody fixture has no independent review terminal. Prove
            # Publish remains held by the real Authority, without synthetic
            # reviewer attestation or Native-created successor permission.
            with self.assertRaisesRegex(Hold,'prior_attempt_terminal_unverified'):
                engine('native','/v1/claim/attempt',{'request_id':'forbidden-unattested-publish',
                    'current':asdict(current.lease),'expected_attempt_id':'review-original',
                    'attempt_id':'publish-original'})
            self.assertEqual(authority_errors[-1],('/v1/claim/attempt','prior_attempt_terminal_unverified'))
            self.assertEqual(remote.read_claim('UIF',issue.id,False).attempt_id,'review-original')
            # Now execute the selected ordinary hosted review adapter using the
            # actual sealed stock Author/candidate. Only the external provider
            # completion/readback boundary is replaced, as in the other turns.
            from uif.native_model_adapter import ModelResult,TurnKey
            from uif.provider_pool import PoolRequest,PoolSelection
            from uif.stokowski_native_provider_runner import ModelCall,_capture_native_review,NativeStage
            from uif.stokowski_local_candidate_review import LocalCandidateReview
            from uif.stokowski_uif1359_composition import native_review_context
            from uif.stokowski_ordinary_hosted_review_recovery import (retain_ordinary_hosted_review,
                retain_hosted_review_author,_provider_intent)
            from uif.stokowski_normal_review_terminal import (build_native_normal_review_terminal,
                normal_review_terminal_sha256,validate_normal_review_terminal)
            import test_stokowski_ordinary_stock_reviewer as reviewer_fixture
            rf=reviewer_fixture.OrdinaryStockReviewerTest();rf.setUp()
            self.addCleanup(rf.doCleanups)
            review_route=replace(rf.route,workspace_id=fixture.route.workspace_id,
                project_id=fixture.route.project_id,repository=fixture.route.repository)
            from uif.stokowski_trial_hosted_transport import OrdinaryHostedReviewBinding
            from uif.stokowski_ordinary_hosted_ports import bind_ordinary_stock_reviewer_port
            review_port=bind_ordinary_stock_reviewer_port(review_route,
                enrollment=OrdinaryHostedReviewBinding(review_route,'3'*64),max_prompt_bytes=65536)
            review_stage=NativeStage(issue.id,issue.identifier,'independent-review','review',1,0,scope_sha,'plan',root)
            async def assert_review_current():
                claimed=await asyncio.to_thread(remote.read_claim,'UIF',issue.id,False)
                self.assertEqual(claimed.attempt_id,'review-original')
                self.assertEqual(claimed.lease.fence,original_claim.lease.fence)
            reservation=await _capture_native_review(owner,issue,review_stage,publication,assert_review_current)
            request=PoolRequest(key,source.repository,
                sha256(json.dumps(binding,sort_keys=True).encode()).hexdigest(),scope_sha,'a'*32,
                'ordinary-software','review','new',(review_route.route_id,),
                author_account_sha256=fixture.route.account_sha256,author_model=fixture.route.model)
            observation=RouteAvailability(review_route,request,'available',rf.now-1,rf.now+30,'5'*64,
                True,True,True,openrouter_offer=rf.offer)
            review_turn=TurnKey(issue.id,'independent-review',1,0,request.operation_id,review_route.client,review_route.model)
            report={'summary':'The exact tracked proof edit satisfies the complete issue.','verdict':'approve',
                'claims':[{'claim':'Requested edit is present','evidence':'Full candidate proof.md postimage',
                    'source':'proof.md'}], 'routing':{**binding,'scope':'full-original-issue',
                    'scope_complete':True,'unresolved_findings':[],'remaining_human_decision':False}}
            external_result=ModelResult(review_turn,'reviewer-generation',json.dumps(report))
            review_record={'issue_id':issue.id,'identifier':issue.identifier,'state':'independent-review',
                'run':1,'attempt':0,'scope_sha256':scope_sha,'kind':'worker','phase':'report-unknown',
                'provider_intent':_provider_intent(review_route,review_turn,rf.offer)}
            def retain_request(value):
                review_record['ordinary_hosted_review_request']=value
                retain_hosted_review_author(root,value,reservation)
                publication.save(root,Path('.stokowski/settlement.json'),review_record)
            port=FooIndependentReviewer(Adapter(review_route,AsyncMock(),lambda *_:observation),
                AsyncMock(side_effect=AssertionError('Generic unregistered sender was selected')),
                AsyncMock(return_value=fixture.port),read_hosted_reviewer=lambda *_:review_port)
            async def external_review(call):
                await call.assert_current()
                return external_result
            with patch('uif.stokowski_trial_hosted_transport.bind_hosted_trial_sender',return_value=external_review):
                reserved=await bind_foo_independent_reviewer(publication,port)(review_stage,
                    PoolSelection(review_route,observation,None),reservation)
            self.assertIsNotNone(reserved)
            self.assertEqual(reserved.selected_route,review_route)
            reviewed=await reserved.invoke(ModelCall(review_turn,review_stage,'',None,None,
                assert_review_current,retain_hosted_review_request=retain_request,owns_review_dispatch=lambda:True))
            self.assertTrue(publication.retain_acceptance(root,issue,1,report))
            review_record.update(phase='complete',target='publish',original_status='succeeded',report_posted=True,
                report=report,result_text=reviewed.text,session_id=reviewed.session_id,
                provider_receipt={**review_record['provider_intent'],'session_id':reviewed.session_id})
            publication.save(root,Path('.stokowski/settlement.json'),review_record)
            owner._states_for=lambda _: {'independent-review':SimpleNamespace(publication={'role':'review'}),
                'publish':SimpleNamespace(publication={'role':'publish'})}
            capture=build_native_normal_review_terminal(composition=composition,publication=publication,
                owner=lambda _:owner,read_reviewers=lambda:(review_port,),
                read_author=AsyncMock(return_value=fixture.port))
            with patch('uif.stokowski_trial_hosted_transport.bind_ordinary_completion_readback',
                    return_value=AsyncMock(return_value=external_result)):
                terminal=await capture(hint)
                self.assertEqual(await capture(hint),terminal)
            # Refuse incomplete settlement and an authenticated-but-different
            # original response before any Control attestation is issued.
            review_record['phase']='transition'
            publication.save(root,Path('.stokowski/settlement.json'),review_record)
            with self.assertRaisesRegex(Hold,'normal_review_terminal_incomplete'):await capture(hint)
            review_record['phase']='complete'
            publication.save(root,Path('.stokowski/settlement.json'),review_record)
            with patch('uif.stokowski_trial_hosted_transport.bind_ordinary_completion_readback',
                    return_value=AsyncMock(return_value=replace(external_result,session_id='other-generation'))):
                with self.assertRaisesRegex(Hold,'normal_review_terminal_result_changed'):await capture(hint)
            unbound=build_native_normal_review_terminal(composition=composition,publication=publication,
                owner=lambda _:owner,read_reviewers=lambda:(),read_author=AsyncMock(return_value=fixture.port))
            with self.assertRaisesRegex(Hold,'normal_review_terminal_reviewer_unbound'):await unbound(hint)
            validate_normal_review_terminal(terminal,cold)
            self.assertEqual(terminal['review_result_sha256'],digest(asdict(reviewed)))
            self.assertEqual(normal_review_terminal_sha256(terminal),digest(terminal))
            from uif.stokowski_control_review_terminal import bind_normal_review_attestation
            loop=asyncio.get_running_loop()
            attest=bind_normal_review_attestation(read_continuation=advance.read_original,
                read_terminal=lambda hint,proof:asyncio.run_coroutine_threadsafe(capture(hint),loop).result(5),
                transport=control_transport,journal_root=journal,control_identity=control,
                installation_sha256=installation,control_uid=os.geteuid())
            # The review adapter above is an exact offline provider/registration
            # join, not Core's entire Review settlement callback. Rehydrate its
            # completed original through real Control IPC before new dispatch;
            # production's normal settlement wrapper retains this postimage.
            with patch.object(ipc,'os',role_os),patch.object(ipc,'_peer_equals',side_effect=fixture_peer):
                cold=await asyncio.to_thread(client,hint,action='read')
            composition._normal_deliveries.clear()
            composition.install_normal_delivery(owner,issue,None,cold)
            self.assertEqual(cold.claim.attempt_id,'review-original')
            from stokowski.pool import ConcurrencyPool
            from uif.stokowski_review_publish_gate import install_review_publish_gate
            owner.pool=ConcurrencyPool(global_cap=1,per_project_caps={'UIF':1})
            composition.install_ordinary_native_broker(projects=('UIF',),approved_scope=lambda *_:scope)
            composition.register_ordinary_native_owner(owner)
            composition.installation=lambda:{'assignments':{issue.id:normal.assignment_data(composition,issue.id)},
                'workspace_root':str(root.parent),'coordinator_epoch':2,'workspace_id':key.workspace_id}
            wake=asyncio.Event()
            owner._uif_request_refill=wake.set
            gate_reads=[]
            async def gate_read(hint):
                gate_reads.append(hint)
                return await capture(hint)
            install_review_publish_gate(composition,read_terminal=gate_read,attest_terminal=attest,
                issue_scopes={issue.id:scope_sha})
            publish_record=composition.ordinary_admissions('UIF',issue.id,scope_sha)['publish']
            stage_original=digest({'lease':original_claim.lease.fence.lease_id,'attempt':'publish-original'})
            stage_path=root/'.git/uif-original-effects'/(stage_original+'.normal-delivery-attempt')
            before_stage_calls=calls.count(('native','/v1/claim/attempt'))
            with patch('uif.stokowski_trial_hosted_transport.bind_ordinary_completion_readback',
                    return_value=AsyncMock(return_value=external_result)):
                # The actual gate must stop before the original Native binding
                # reserves any first Publish CAS, including concurrent polls.
                for _ in range(2):
                    with self.assertRaisesRegex(Hold,'normal_review_publish_awaiting_control'):
                        with composition.bind_dispatch(owner,issue,scope_sha,publish_record,stage='publish'):
                            self.fail('Unconfirmed Publish entered original dispatch')
                self.assertFalse(stage_path.exists())
                self.assertEqual(calls.count(('native','/v1/claim/attempt')),before_stage_calls)
                self.assertEqual(remote.read_claim('UIF',issue.id,False).attempt_id,'review-original')
                await asyncio.wait_for(wake.wait(),5)
                self.assertEqual(calls.count(('control','/v1/attempt/attest')),1)
                self.assertFalse(stage_path.exists())
                # This is real bound dispatch: the gate delegates to the actual
                # NativeComposition binder, which advances the same claim and
                # establishes its real current execution context.
                with composition.bind_dispatch(owner,issue,scope_sha,publish_record,stage='publish'):
                    pair=composition._running.get()
                    self.assertEqual(pair[1].attempt_id,'publish-original')
                    self.assertEqual(pair[1].lease.fence,original_claim.lease.fence)
                self.assertIsNone(composition._running.get())
            self.assertTrue(stage_path.exists())
            self.assertEqual(len(gate_reads),1)
            self.assertEqual(calls.count(('native','/v1/claim/attempt')),before_stage_calls+1)
            current=remote.read_claim('UIF',issue.id,False)
            self.assertEqual(current.lease.fence,original_claim.lease.fence)
            with patch.object(ipc,'os',role_os),patch.object(ipc,'_peer_equals',side_effect=fixture_peer):
                published=await asyncio.to_thread(client,hint,action='read')
            composition._normal_deliveries.clear()
            composition.install_normal_delivery(owner,issue,None,published)
            self.assertEqual(published.claim.attempt_id,'publish-original')
            self.assertEqual(composition.normal_delivery_proof(issue.id),published)
            reads_before_cold=len(gate_reads)
            cas_before_cold=calls.count(('native','/v1/claim/attempt'))
            with composition.bind_dispatch(owner,issue,scope_sha,publish_record,stage='publish'):
                self.assertEqual(composition._running.get()[1].attempt_id,'publish-original')
            self.assertEqual(len(gate_reads),reads_before_cold)
            self.assertEqual(calls.count(('native','/v1/claim/attempt')),cas_before_cold)
            self.assertEqual(calls.count(('control','/v1/attempt/attest')),1)
            # Re-enter the actual cold settlement context, not only the map:
            # workspace claim binding/source postimage and current fence must
            # survive without a process-local running context.
            composition.installation=lambda:{'assignments':{issue.id:normal.assignment_data(composition,issue.id)},
                'workspace_root':str(root.parent),'coordinator_epoch':2,'workspace_id':key.workspace_id}
            publish_attempt=models.RunAttempt(issue.id,issue.identifier,state_name='publish',session_id='publisher-original')
            publish_attempt.settlement_record={'issue_id':issue.id,'state':'publish','run':1,
                'scope_sha256':scope_sha,'session_id':publish_attempt.session_id,
                'normal_delivery_control_request_id':published.control_request_id,
                'normal_delivery_receipt_sha256':published.receipt_sha256,
                'normal_delivery_authority_attempt_id':'publish-original'}
            owner.running[issue.id]=publish_attempt
            with composition.settlement_context(owner,issue,publish_attempt) as pair:
                self.assertEqual(pair[1].attempt_id,'publish-original')
                self.assertEqual(pair[1].lease.fence,original_claim.lease.fence)
            self.assertEqual(calls.count(('control','/v1/attempt/attest')),1)
            await asyncio.to_thread(thread.join,3)
            self.assertEqual(calls.count(('control','/v1/ordinary/delivery/continue')),1)


if __name__=='__main__':unittest.main()
