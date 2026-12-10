"""Scoped permission through the ordinary provider and enrolled stock reserver."""
import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
import json
import os
import runpy
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import ClaimFence, Lease, Scope, SourcePin
from uif.native_model_adapter import Unavailable
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
from uif.stokowski_native_provider_runner import (
    ModelCall, NATIVE_STAGE_POLICIES, NativeRunner, ReservedSender, install_provider_runner, provider_pool_reserver,
)
from uif.native_model_adapter import TurnKey
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority
from uif.stokowski_native_stock_author import bind_stock_native_author, reserve_stock_native_author
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_provider_observer import bind_provider_observer
from uif.stokowski_scoped_author_permission import install_scoped_author_permission
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission


@dataclass
class Config:
    permission_mode: str='plan'
    model: str='gpt-6.2-sol'
    fallback_model: str | None=None


class ReachedEnrolledStockReservation(Exception):pass


class ScopedPermissionTests(IsolatedAsyncioTestCase):
    def setUp(self):
        temporary=TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.workspace=self.root/'UIF-1';self.workspace.mkdir(mode=0o700)
        self.issue=NS(id='00000000-0000-4000-8000-000000000003',identifier='UIF-1',state='Ready',scope='a'*64)
        self.attempt=NS(issue_id=self.issue.id,state_name='investigate',attempt=0,workspace_path=str(self.workspace),status='pending',session_id=None)
        self.state=NS(type='agent',runner='codex',session='fresh',permission_mode='plan',publication=None,
            admission_review=False,hooks=NS(on_stage_enter=None))
        self.hooks=NS(before_run=None,after_run=None)
        self.config=Config();fixture=self
        class Core:
            def _new_settlement(owner,*args,**kwargs):
                raise AssertionError('no model or settlement effect is expected')
            async def _run_worker(owner,issue,attempt):
                if getattr(fixture,'use_actual_core_worker',False):
                    import stokowski.orchestrator as actual
                    return await actual.Orchestrator._run_worker(owner,issue,attempt)
                return await fixture.core.run_turn('codex',fixture.config,fixture.hooks,'prompt',
                    fixture.workspace,issue,attempt)
        self.generic=AsyncMock(side_effect=AssertionError('configured stock fallback used'))
        self.core=NS(Orchestrator=Core,run_turn=self.generic)
        self.native=Core();self.native.project_name='UIF'
        self.native.running={self.issue.id:self.attempt};self.native._tasks={self.issue.id:None}
        self.native.claimed={self.issue.id};self.native._slot_held={self.issue.id};self.native._pending_gates={}
        self.native._issue_current_state={self.issue.id:'investigate'};self.native._issue_state_runs={self.issue.id:1}
        self.native.pool=NS(is_paused=lambda project:False)
        self.native._states_for=lambda issue:{'investigate':self.state}
        self.native._publication_current_issue=AsyncMock(return_value=self.issue)
        self.native.cfg=NS(workspace=NS(resolved_root=lambda:self.root))
        def open_directory(path,parts):
            fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:
                for part in parts:
                    child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                    os.close(fd);fd=child
                return fd
            except BaseException:os.close(fd);raise
        def read_regular(name,*,max_bytes,dir_fd):
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=dir_fd)
            try:return os.read(fd,max_bytes+1)
            finally:os.close(fd)
        self.publication=NS(scope=lambda issue:issue.scope,
            _open_scoped_directory=open_directory,_read_regular_bytes=read_regular,
            _read_working_source=Mock(side_effect=FileNotFoundError))
        self.addCleanup(setattr,OrdinaryRouteOwner,'bind',OrdinaryRouteOwner.bind)
        self.root_source=runpy.run_path(str(Path(__file__).resolve().parents[2]/'tools/delivery/foo_scoped_author_source.py'))
        scope=Scope('1447590493',LinearKey('00000000-0000-4000-8000-000000000001',
            '00000000-0000-4000-8000-000000000002',self.issue.id))
        source=SourcePin('maldous/uif','develop','1'*40,'1'*40,'2'*40)
        self.assignment=NativeAssignment(scope,source,'b'*64,self.issue.scope,4,('author-original',),expected_grant_sha256='c'*64)
        fence=ClaimFence(scope,source,'native-owner',4,1,'lease-original','realm','d'*64,'e'*64)
        self.claim=NativeClaim('UIF','author-original',Lease(fence,2000000000))
        info=self.workspace.stat()
        self.admission=WritableNativeAuthorAdmission('UIF','UIF-1',self.assignment,self.workspace,
            (info.st_dev,info.st_ino),('src/approved.py',),'f'*64)
        self.composition=NativeComposition.__new__(NativeComposition)
        self.composition._running=ContextVar('test_owned_author',default=None)
        self.composition.current=Mock(return_value=self.claim)
        self.composition.resolve_writable_author_admission=Mock(return_value=self.admission)
        self.composition.ordinary_native_broker=lambda:NS(_owner=lambda project:(self.native,asyncio.get_running_loop()))
        self.route=ProviderRoute('enrolled-stock-author','codex','codex','gpt-6.2-sol','1'*64,'2'*64,
            '3'*64,'4'*64,scope.key.workspace_id,scope.key.project_id,'maldous/uif',frozenset({'author'}))
        self.capabilities=frozenset({'author-general-coding'})
        adapter=Adapter(self.route,AsyncMock(),lambda evidence,request:RouteAvailability(self.route,request,
            'available',99,130,'5'*64,True,True,True),lambda evidence,request:self.capabilities)
        self.discovery=NormalProviderDiscovery((adapter,),clock=lambda:100,interval=20,timeout=8)
        self.discovery._running=True
        self.discovery._evidence[self.route.route_id]=object()
        self.discovery._state[self.route.route_id]='observed'
        self.discovery._observation_at[self.route.route_id]=100
        owner=OrdinaryRouteOwner(self.root,scope.key.workspace_id,scope.key.project_id,'maldous/uif','1'*40,(self.route,))
        # No connection constructor or optional websocket package is needed:
        # this test stops at the actual typed reservation boundary.
        self.stock=StockCodexBinding.__new__(StockCodexBinding)
        self.stock.route=StockCodexRoute(self.route.model,'test-user','pro')
        self.stock.ready=Mock(return_value=object())
        self.capture_authority=AsyncMock(side_effect=lambda call:AuthorCaptureAuthority(
            self.assignment.source.head,self.admission.approved_paths,call.turn.invocation,True,True,
            self.admission.workspace_directory))
        from uif.stokowski_stock_author_grant import StockAuthorGrant, bind_stock_author_grant
        async def read_grant(stage,turn):
            authority=await self.capture_authority(ModelCall(turn,stage,'prompt',None,None,AsyncMock()))
            return StockAuthorGrant(stage,turn,self.route,authority)
        self.grant_capture=bind_stock_author_grant(self.route,self.publication,read_grant)
        self.port=bind_stock_native_author(owner,self.publication,route=self.route,stock=self.stock,
            owner_pid=lambda:123,credential_epoch=lambda:self.route.credential_epoch_sha256,
            assert_isolated=AsyncMock(),capture_authority=self.grant_capture,limit_id='included',
            max_turn_seconds=60,private_home=self.root,thread_tool_policy=StockThreadToolPolicy(frozenset()))
        self.reservations=[]
        self.capture_proofs=[]
        self.seen_stages=[]
        async def reserve(stage,choice,review=None):
            sender=await reserve_stock_native_author(stage,choice,self.port)
            if sender is None:return None
            self.assertIs(type(sender),ReservedSender)
            turn=TurnKey(stage.issue_id,stage.stage,stage.run,stage.attempt,
                choice.observation.request.operation_id,self.route.client,self.route.model)
            capture=await self.port.capture_authority(ModelCall(turn,stage,'prompt',None,None,AsyncMock()))
            self.capture_proofs.append(capture)
            self.reservations.append((stage,choice))
            # Stop before invoke: no model, socket, capture or file effects.
            raise ReachedEnrolledStockReservation()
        async def bound_owner(stage):
            # The installed mixed-routing seam binds its canonical owner per
            # stage, after the protected Foo factory has enrolled its adapter.
            return await owner.bind(self.publication)(stage)
        observed=bind_provider_observer(self.discovery,bound_owner)
        async def observe(stage):
            self.seen_stages.append(stage)
            return await observed(stage)
        reserved=provider_pool_reserver(observe,reserve,AsyncMock(return_value=NativeRunner.CONFIGURED))
        install_provider_runner(self.core,self.publication,reserved,
            stage_policies=dict(NATIVE_STAGE_POLICIES),managed_projects=frozenset({'UIF'}))

    def install(self):
        installed=install_scoped_author_permission(self.core,self.publication,composition=self.composition,
            stage_policies=dict(NATIVE_STAGE_POLICIES),managed_projects=frozenset({'UIF'}))
        if installed:self.root_source['_install_source_view']()
        return installed

    async def run_owned(self):
        if self.native._tasks[self.issue.id] is None:
            self.native._tasks[self.issue.id]=asyncio.current_task()
        token=self.composition._running.set((self.assignment,self.claim))
        try:return await self.native._run_worker(self.issue,self.attempt)
        finally:self.composition._running.reset(token)

    async def test_reproduces_selected_plan_without_working_source_before_adapter(self):
        self.assertFalse((self.workspace/'.stokowski/working-source.json').exists())
        result=await self.run_owned()
        self.assertEqual(result.status,'failed')
        self.assertEqual(self.reservations,[])
        self.generic.assert_not_called()

    async def test_enrolled_original_derives_write_and_source_through_normal_stock_reservation(self):
        self.assertTrue(self.install())
        with self.assertRaises(ReachedEnrolledStockReservation):await self.run_owned()
        stage,choice=self.reservations[0]
        self.assertEqual(stage.permission_mode,'auto')
        self.assertEqual(choice.observation.request.source_sha256,sha256(self.assignment.source.head.encode()).hexdigest())
        self.assertEqual(choice.observation.request.scope_sha256,self.issue.scope)
        self.assertFalse((self.workspace/'.stokowski/working-source.json').exists())

    async def test_actual_core_refetch_and_ready_transition_preserve_worker_custody(self):
        import stokowski.orchestrator as actual
        # Exercise the installed worker, including its real issue=current and
        # Ready->In Progress assignments, before the genuine enrolled reserver.
        self.use_actual_core_worker=True
        refreshed=NS(**vars(self.issue))
        client=NS(fetch_issue=AsyncMock(return_value=refreshed),update_issue_state=AsyncMock(return_value=True))
        self.native._ensure_linear_client=lambda:client
        self.native._observe_terminal=Mock(return_value=False)
        self.native.cfg=NS(active_linear_states=lambda:['Ready'],claude=self.config,hooks=self.hooks,
            workspace=NS(resolved_root=lambda:self.root),agent_env=lambda:{},
            linear_states=NS(todo='Ready',active='In Progress'),tracker=NS(project_slug='fixture'))
        self.native._prepare_project_environment=AsyncMock(side_effect=lambda path,env:env)
        self.native._announce_state=AsyncMock();self.native._render_prompt_async=AsyncMock(return_value='prompt')
        self.native._on_agent_event=Mock();self.native._on_child_pid=Mock();self.native._on_worker_exit=AsyncMock()
        self.install()
        with (patch.object(actual,'run_turn',self.core.run_turn),
              patch.object(actual,'merge_state_config',return_value=(self.config,self.hooks)),
              patch.object(actual,'ensure_workspace',AsyncMock(return_value=NS(path=self.workspace))),
              patch.object(actual.artifacts_mod,'prepare',return_value=self.workspace/'.artifacts'),
              patch.object(actual.report_mod,'discard'),patch.object(actual.publication_mod,'scope',self.publication.scope)):
            await self.run_owned()
        self.assertIsNot(refreshed,self.issue)
        self.assertEqual(refreshed.state,'In Progress');self.assertEqual(self.issue.state,'Ready')
        self.assertEqual(len(self.reservations),1)
        self.assertEqual(self.reservations[0][0].permission_mode,'auto')
        self.generic.assert_not_called()
        self.assertEqual(self.publication._read_working_source.call_count,3)
        self.publication._read_working_source.assert_called_with(self.workspace)
        self.assertTrue((self.workspace/'.stokowski').is_dir())
        self.assertEqual(self.config.permission_mode,'plan')
        self.generic.assert_not_called();self.capture_authority.assert_called_once()
        self.assertEqual(self.capture_proofs[0].approved_paths,self.admission.approved_paths)

    async def test_installed_core_reader_missing_record_reaches_real_stock_grant_binding(self):
        try:
            from stokowski import publication as core_publication
        except ModuleNotFoundError:
            self.skipTest('Independent installed Core qualification requires stokowski')
        self.publication._read_working_source=Mock(wraps=core_publication._read_working_source)
        self.assertFalse((self.workspace/'.stokowski/working-source.json').exists())
        self.assertTrue(self.install())
        with self.assertRaises(ReachedEnrolledStockReservation):
            await self.run_owned()
        self.assertEqual(self.publication._read_working_source.call_count,3)
        self.assertEqual(self.capture_proofs[0].workspace_directory,self.admission.workspace_directory)
        self.assertFalse((self.workspace/'.stokowski/working-source.json').exists())

    async def test_same_enrolled_reclaimed_generation_does_not_require_initial_grant_pin(self):
        previous=self.claim.lease
        self.assignment=replace(self.assignment,previous=previous,previous_completion_sha256='9'*64,
            expected_grant_sha256=None)
        self.claim=replace(self.claim,lease=replace(previous,fence=replace(previous.fence,generation=2,lease_id='successor-lease')))
        self.admission=replace(self.admission,assignment=self.assignment)
        self.composition.current.return_value=self.claim
        self.composition.resolve_writable_author_admission.return_value=self.admission
        self.install()
        with self.assertRaises(ReachedEnrolledStockReservation):await self.run_owned()
        self.assertEqual(self.reservations[0][0].permission_mode,'auto')

    async def test_no_enrolled_decision_preserves_plan_and_cannot_reserve(self):
        self.composition.resolve_writable_author_admission.return_value=None
        self.install();result=await self.run_owned()
        self.assertEqual(result.status,'failed');self.assertEqual(self.reservations,[])
        self.assertEqual(self.config.permission_mode,'plan');self.generic.assert_not_called()

    async def test_missing_general_coding_capability_remains_held(self):
        self.capabilities=frozenset({'author-bounded-single-text-edit'})
        self.install();result=await self.run_owned()
        self.assertEqual(result.status,'failed');self.assertEqual(self.reservations,[])

    async def test_changed_root_decision_scope_directory_or_claim_never_reserves(self):
        invalid=(replace(self.admission,approved_paths=()),
            replace(self.admission,workspace_directory=(1,2)),
            replace(self.admission,assignment=replace(self.assignment,scope_sha256='0'*64)))
        self.install()
        for admission in invalid:
            with self.subTest(admission=admission):
                self.composition.resolve_writable_author_admission.return_value=admission
                with self.assertRaises(Unavailable):await self.run_owned()
                self.assertEqual(self.reservations,[])

    async def test_wrong_native_task_or_stage_hook_never_reserves(self):
        self.install();self.native._tasks[self.issue.id]=object()
        with self.assertRaises(Unavailable):await self.run_owned()
        self.native._tasks[self.issue.id]=asyncio.current_task();self.hooks.before_run='unexpected hook'
        with self.assertRaises(Unavailable):await self.run_owned()
        self.assertEqual(self.reservations,[])

    async def test_changed_current_claim_fence_never_reserves(self):
        self.install()
        self.composition.current.return_value=replace(self.claim,
            lease=replace(self.claim.lease,fence=replace(self.claim.lease.fence,lease_id='other-original')))
        with self.assertRaises(Unavailable):await self.run_owned()
        self.assertEqual(self.reservations,[])

    async def test_actual_stock_capture_refuses_authority_for_other_source_or_paths(self):
        self.install()
        self.capture_authority.side_effect=lambda call:AuthorCaptureAuthority(
            '9'*40,('src/other.py',),call.turn.invocation,True,True,self.admission.workspace_directory)
        with self.assertRaises(Unavailable):await self.run_owned()
        self.assertEqual(self.reservations,[])

    async def test_unselected_project_keeps_existing_configured_permission(self):
        self.install();self.native.project_name='OffMenu'
        self.generic.side_effect=None;self.generic.return_value=self.attempt
        await self.run_owned()
        self.assertEqual(self.generic.call_args.args[1].permission_mode,'plan')
        self.composition.current.assert_not_called()
        self.composition.resolve_writable_author_admission.assert_not_called()

    async def test_review_role_stays_plan_without_resolving_writable_author(self):
        self.install();self.attempt.state_name='independent-review'
        self.native._issue_current_state[self.issue.id]='independent-review'
        with self.assertRaises(Unavailable):await self.run_owned()
        self.assertEqual(self.seen_stages[0].permission_mode,'plan')
        self.composition.current.assert_not_called()
        self.composition.resolve_writable_author_admission.assert_not_called()

    def test_legacy_unmanaged_installation_is_unchanged(self):
        before=(self.core.run_turn,self.core.Orchestrator._run_worker)
        self.assertFalse(install_scoped_author_permission(self.core,self.publication,composition=self.composition,
            stage_policies=None,managed_projects=None))
        self.assertEqual(before,(self.core.run_turn,self.core.Orchestrator._run_worker))

    async def test_existing_settlement_is_not_hidden_by_root_source_projection(self):
        metadata=self.workspace/'.stokowski';metadata.mkdir(mode=0o700)
        raw=json.dumps({'issue_id':self.issue.id,'phase':'report-unknown'}).encode()
        (metadata/'settlement.json').write_bytes(raw)
        self.install();result=await self.run_owned()
        self.assertEqual(result.status,'failed');self.assertEqual(self.reservations,[])
        self.assertEqual((metadata/'settlement.json').read_bytes(),raw)

    async def test_future_canonical_request_boundary_still_can_refuse(self):
        from unittest.mock import patch
        self.install()
        with patch.object(OrdinaryRouteOwner,'_request',return_value=None) as canonical_request:
            result=await self.run_owned()
            canonical_request.assert_called_once()
        self.assertEqual(result.status,'failed');self.assertEqual(self.reservations,[])

    async def test_symlinked_state_namespace_is_refused_without_touching_other_directory(self):
        other=self.root/'other';other.mkdir(mode=0o700)
        marker=other/'settlement.json';marker.write_bytes(b'original')
        (self.workspace/'.stokowski').symlink_to(other,target_is_directory=True)
        self.install()
        with self.assertRaises((OSError,Unavailable)):await self.run_owned()
        self.assertEqual(marker.read_bytes(),b'original');self.assertEqual(self.reservations,[])
