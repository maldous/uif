"""Per-model qualification and one account capacity; no stock RPC or turns."""
import asyncio
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.native_model_adapter import Unavailable
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute, PoolRequest, PoolSelection, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment, QualifiedModelRoster
from uif.stokowski_foo_stock_author_models import build_private_stock_author_models
from uif.stokowski_foo_stock_author_site import FooStockAuthorSender, StockAuthorMetadata, StockAuthorModelCatalogue
from uif.stokowski_native_stock_author import StockNativeAuthorPort
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_native_provider_runner import NativeStage, ReservedSender
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy, _KNOWN_FEATURES

W='af4f493a-b39f-4eaf-a9b4-ed11debdf98c';P='ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
I='df3dabba-f7c0-4029-9a2f-03389013a716'
MOD='uif.stokowski_foo_stock_author_models'

class AuthorModelsTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now=100.;self.clock=lambda:self.now
        self.enrollment=ProviderEnrollment('codex','codex','b'*64,'c'*64,'d'*64,W,P,'maldous/uif',frozenset({'author'}))
        self.roster=QualifiedModelRoster(clock=self.clock)
        self.base=MixedRoutingRelease(NormalProviderDiscovery((),clock=self.clock,interval=10,timeout=5),
            OrdinaryRouteOwner(Path('/native'),W,P,'maldous/uif','a'*40,(),frozenset({'author'})),model_roster=self.roster)
        self.tools=StockThreadToolPolicy(_KNOWN_FEATURES)
        self.senders=tuple(self.sender(name) for name in ('model-a','model-b'))
        self.ports={}
        def finalizer(sender):
            port=StockNativeAuthorPort(sender.route,sender.stock,sender.owner_pid,sender.credential_epoch,
                AsyncMock(),AsyncMock(),'codex',60,Path('/private'),self.tools)
            self.ports[sender.route.route_id]=port
            def prepare(base,publication):return replace(base,stock_author=port)
            def terminal(admission,receipt):
                expected=(sender.route.route_id,'codex',sender.route.model,'author')
                return sender.route if tuple(receipt.get(k) for k in ('route_id','client','model','role'))==expected else None
            return prepare,terminal
        self.finalizers=patch(MOD+'.stock_author_release_ports',side_effect=finalizer)
        self.finalizers.start();self.addCleanup(self.finalizers.stop)
        self.catalogue=AsyncMock(return_value=self.snapshot({'model-a','model-b','unqualified-model'}))
        self.reader=patch(MOD+'.read_private_stock_author_catalogue',self.catalogue)
        self.reader.start();self.addCleanup(self.reader.stop)
        self.owner=build_private_stock_author_models(senders=self.senders,enrollment=self.enrollment)
        self.site=self.owner.sender_ports.prepare_release(self.base,object())
        self.refresh=self.site.discovery.diagnostics[-1].read
    def sender(self,model):
        route=ProviderRoute('stock-'+model,'codex','codex',model,'b'*64,'c'*64,'d'*64,'e'*64,W,P,'maldous/uif',frozenset({'author'}))
        stock=object.__new__(StockCodexBinding);stock.route=StockCodexRoute(model,'same-user','pro')
        stock.auth_scope_id='existing';stock.socket_path='/run/private.sock';stock._cooldown_until=None
        def project(evidence,request):
            if type(evidence) is not StockAuthorMetadata or evidence.route!=route or not evidence.observed_at<=self.now<evidence.expires_at:return None
            return RouteAvailability(route,request,'available',evidence.observed_at,evidence.expires_at,'f'*64,True,True,True)
        adapter=Adapter(route,AsyncMock(),project,lambda *_:frozenset({'author-general-coding'}))
        return FooStockAuthorSender('existing-private',route,stock,lambda:20,lambda:'d'*64,
            AsyncMock(),'codex',60,adapter,AsyncMock(),self.tools)
    def snapshot(self,models,*,allowed=True):
        return StockAuthorModelCatalogue(self.senders[0].route,frozenset(models),allowed,self.now,self.now+30,20)
    async def reserve(self,sender,*,operation='a'*32):
        route=sender.route
        request=PoolRequest(LinearKey(W,P,I),'maldous/uif','a'*64,'a'*64,operation,'ordinary-software','author','new',(route.route_id,))
        observed=sender.author_adapter.project(StockAuthorMetadata(route,self.now,self.now+30),request)
        choice=PoolSelection(route,observed,None)
        stage=NativeStage(I,'UIF-1382','investigate','author',1,0,'a'*64,'workspace-write',Path('/native/UIF-1382'))
        return stage,choice
    async def test_full_model_list_adds_only_actual_qualified_sender_ports(self):
        self.assertEqual(await self.refresh(),{'qualified_models':2})
        self.assertEqual(set(self.roster._current()),{'stock-model-a','stock-model-b'})
        self.catalogue.assert_awaited_once()
        self.assertNotIn('unqualified-model',set(self.roster._current()))
        self.assertIsNone(self.base.stock_author)
        self.assertEqual(self.base.observe_owner.routes,())
    async def test_catalogue_withdrawal_and_return_retain_exact_original_port(self):
        await self.refresh();route=self.senders[0].route;port=self.owner.port_for_route(route)
        self.now+=1;self.catalogue.return_value=self.snapshot({'model-b'})
        await self.refresh();self.assertEqual(set(self.roster._current()),{'stock-model-b'})
        self.assertIs(self.owner.port_for_route(route),port)
        self.assertEqual(self.owner.sender_ports.read_terminal_route(None,
            dict(route_id=route.route_id,client='codex',model=route.model,role='author')),route)
        self.now+=1;self.catalogue.return_value=self.snapshot({'model-a','model-b'})
        await self.refresh();self.assertIs(self.owner.port_for_route(route),port)
    async def test_withdrawn_model_lineage_uses_exact_port_without_metadata_requalification(self):
        from uif.stokowski_foo_stock_model_lineage import bind_stock_model_lineage
        from uif.stokowski_native_provider_runner import NativeReviewReservation,NativeIssueObservation
        await self.refresh();self.now+=1;self.catalogue.return_value=self.snapshot({'model-b'})
        await self.refresh();self.catalogue.reset_mock()
        lineage=bind_stock_model_lineage(self.owner,Mock())
        stage=NativeStage(I,'UIF-1382','independent-review','review',1,0,'a'*64,'plan',Path('/native/UIF-1382'))
        assertion=AsyncMock()
        review=NativeReviewReservation(stage,NativeIssueObservation(I,'UIF-1382','In Progress','fixture',None),
                                      b'{}',b'[]',b'{}',b'{}','a'*64,assertion)
        with patch('uif.stokowski_foo_stock_model_lineage.retained_stock_author_proof',
                   side_effect=lambda record,route,*_:route.model=='model-a'):
            self.assertIs(await lineage.read_author(stage,review),self.owner.port_for_route(self.senders[0].route))
        self.catalogue.assert_not_awaited();self.assertEqual(assertion.await_count,2)
        with patch('uif.stokowski_foo_stock_model_lineage.retained_stock_author_proof',return_value=True):
            self.assertIsNone(await lineage.read_author(stage,review))

    async def test_publication_original_readback_uses_withdrawn_exact_model_proof(self):
        from uif.stokowski_foo_stock_model_lineage import bind_stock_model_lineage
        from uif.stokowski_native_git_publisher import GitPublicationBinding,ProtectedGitPublicationRequest
        binding=GitPublicationBinding('UIF-1382',I,'independent-review',1,'a'*64,'a'*40,
            'candidate','maldous/uif','develop','git','b'*32,'a'*40,'c'*64)
        route=self.senders[1].route
        proof=dict(invocation='b'*32,issue_id=I,scope_sha256='a'*64,run=1,attempt=0,
            workspace='/native/UIF-1382',source_commit='a'*40,route_id=route.route_id,
            account_sha256=route.account_sha256,credential_epoch_sha256=route.credential_epoch_sha256,
            client_build_sha256=route.client_build_sha256,model=route.model,
            thread_id='00000000-0000-4000-8000-000000000001',turn_id='turn',result_sha256='f'*64)
        original=dict(disposition='complete',run=1,intent=dict(route_id=route.route_id,client='codex',model=route.model),receipt=dict(stock_author_proof=proof,
            author_workspace_receipt='retained-original',invocation='b'*32,session_id=proof['thread_id']))
        await self.refresh();self.now+=1;self.catalogue.return_value=self.snapshot({'model-a'})
        await self.refresh();self.catalogue.reset_mock()
        assertion=AsyncMock();publication=Mock()
        lineage=bind_stock_model_lineage(self.owner,publication)
        request=ProtectedGitPublicationRequest(Path('/native/UIF-1382'),binding,'d'*32,'e'*64,'merged',assertion)
        mod='uif.stokowski_foo_stock_model_lineage'
        with (patch(mod+'._snapshot',return_value=({},binding,'d'*32,'e'*64)),
              patch(mod+'.read_settlement',return_value={__import__('uif.stokowski_trial_original',fromlist=['ORDINARY_FIELD']).ORDINARY_FIELD:original}),
              patch(mod+'.original_for_stage',side_effect=lambda pub,stage,r,**kw: original if r==route else (_ for _ in ()).throw(Unavailable('wrong model'))),
              patch(mod+'.restore_native_author_receipt',return_value=object()),
              patch(mod+'.stock_author_proof_matches',return_value=True),
              patch(mod+'.verify_author_candidate') as verify):
            result=await lineage.read_author_original(request)
        self.assertEqual(len(result),64);self.assertEqual(assertion.await_count,2)
        self.assertEqual(verify.call_args.args[2],route);self.catalogue.assert_not_awaited()

    async def test_malformed_retained_original_is_not_replaced_by_other_model(self):
        from uif.stokowski_foo_stock_model_lineage import bind_stock_model_lineage
        from uif.stokowski_native_git_publisher import GitPublicationBinding,ProtectedGitPublicationRequest
        binding=GitPublicationBinding('UIF-1382',I,'independent-review',1,'a'*64,'a'*40,
            'candidate','maldous/uif','develop','git','b'*32,'a'*40,'c'*64)
        request=ProtectedGitPublicationRequest(Path('/native/UIF-1382'),binding,'d'*32,'e'*64,'merged',AsyncMock())
        lineage=bind_stock_model_lineage(self.owner,Mock());mod='uif.stokowski_foo_stock_model_lineage'
        with (patch(mod+'._snapshot',return_value=({},binding,'d'*32,'e'*64)),
              patch(mod+'.read_settlement',return_value={__import__('uif.stokowski_trial_original',fromlist=['ORDINARY_FIELD']).ORDINARY_FIELD:
                  {'intent':{'route_id':self.senders[0].route.route_id,'client':'codex','model':'model-a'}}}),
              patch(mod+'.original_for_stage',return_value=dict(disposition='complete',run=1,receipt={})) as original):
            with self.assertRaises(Unavailable):await lineage.read_author_original(request)
        self.assertEqual(original.call_count,1)

    async def test_candidate_of_another_issue_cannot_be_relabelled_from_admission(self):
        from uif.stokowski_foo_stock_model_lineage import bind_stock_model_lineage
        mod='uif.stokowski_foo_stock_model_lineage';publication=Mock();publication.read.return_value={'binding':{}}
        lineage=bind_stock_model_lineage(self.owner,publication)
        admission=SimpleNamespace(assignment=SimpleNamespace(scope=SimpleNamespace(key=SimpleNamespace(issue_id=I)),
            scope_sha256='a'*64),workspace=Path('/native/UIF-1382'))
        with patch(mod+'.validated_git_publication_binding',return_value=SimpleNamespace(issue_id='other')):
            with self.assertRaises(Unavailable):lineage.read_candidate(SimpleNamespace(issue_id=I,scope_sha256='a'*64),admission)

    async def test_shared_quota_hold_withdraws_every_model_immediately(self):
        await self.refresh();self.now+=1;self.catalogue.return_value=self.snapshot({'model-a','model-b'},allowed=False)
        self.assertEqual(await self.refresh(),{'qualified_models':0});self.assertEqual(self.roster._current(),{})
        self.assertIsNotNone(self.owner.port_for_route(self.senders[0].route))
    async def test_unknown_account_metadata_never_renews_old_snapshot(self):
        await self.refresh();self.catalogue.return_value=None;self.now+=1
        self.assertIsNone(await self.refresh());self.now=130.
        self.assertEqual(self.roster._current(),{})
    async def test_two_model_choice_and_shared_capacity_have_no_parallel_send(self):
        await self.refresh();started=asyncio.Event();finish=asyncio.Event();calls=[]
        async def native_reserve(stage,choice,port):
            async def invoke(_):
                calls.append(port.route.model);started.set();await finish.wait();return 'synthetic-result'
            return ReservedSender(stage,port.route.route_id,'codex',port.route.model,choice.observation.request.operation_id,invoke)
        with patch('uif.stokowski_foo_stock_model_feed.reserve_stock_native_author',side_effect=native_reserve):
            a,ca=await self.reserve(self.senders[0]);b,cb=await self.reserve(self.senders[1],operation='b'*32)
            first=await self.roster.reserve(a,ca);second=await self.roster.reserve(b,cb)
            self.assertEqual((first.model,second.model),('model-a','model-b'))
            task=asyncio.create_task(first.invoke(object()));await started.wait()
            with self.assertRaises(Unavailable):await second.invoke(object())
            self.assertEqual(calls,['model-a']);finish.set();self.assertEqual(await task,'synthetic-result')
            await second.invoke(object());self.assertEqual(calls,['model-a','model-b'])
    async def test_account_cooldown_cannot_be_bypassed_by_switching_model(self):
        await self.refresh()
        async def native_reserve(stage,choice,port):
            async def invoke(_):
                port.stock._cooldown_until=datetime.now(UTC)+timedelta(minutes=5)
                return 'synthetic-rate-limit-result'
            return ReservedSender(stage,port.route.route_id,'codex',port.route.model,choice.observation.request.operation_id,invoke)
        with patch('uif.stokowski_foo_stock_model_feed.reserve_stock_native_author',side_effect=native_reserve) as reserve:
            a,ca=await self.reserve(self.senders[0]);first=await self.roster.reserve(a,ca);await first.invoke(object())
            self.assertEqual(self.senders[0].stock._cooldown_until,self.senders[1].stock._cooldown_until)
            b,cb=await self.reserve(self.senders[1]);self.assertIsNone(await self.roster.reserve(b,cb))
            self.assertEqual(reserve.call_count,1)
    async def test_foreign_account_socket_or_policy_cannot_join_same_model_owner(self):
        second=self.senders[1]
        for bad in (replace(second,route=replace(second.route,account_sha256='0'*64)),
                    replace(second,limit_id='different'),replace(second,thread_tool_policy=StockThreadToolPolicy(frozenset()))):
            with self.subTest(bad=bad),self.assertRaises(Exception):
                build_private_stock_author_models(senders=(self.senders[0],bad),enrollment=self.enrollment)
    async def test_changed_pid_or_epoch_withholds_entire_source(self):
        self.catalogue.return_value=replace(self.snapshot({'model-a','model-b'}),peer_pid=99)
        self.assertIsNone(await self.refresh());self.assertEqual(self.roster._current(),{})


class CatalogueAccountTests(IsolatedAsyncioTestCase):
    async def observe(self,*,allowed=True,peer_changed=False,quota_known=True,last_allowed=None):
        from uif import stokowski_foo_stock_author_site as site
        from uif import stokowski_foo_stock_catalogue as catalogue
        from uif.handoff_store import digest
        route=ProviderRoute('seed','codex','codex','model-a','b'*64,digest('account'),'d'*64,'e'*64,
                            W,P,'maldous/uif',frozenset({'author'}))
        stock=object.__new__(StockCodexBinding);stock.route=StockCodexRoute('model-a','same-user','pro')
        stock.socket_path='/run/private.sock';stock._connection_error=ConnectionError
        connection=AsyncMock();stock._connect=Mock(return_value=AsyncMock())
        stock._connect.return_value.__aenter__.return_value=connection
        port=StockNativeAuthorPort(route,stock,lambda:20,lambda:'d'*64,AsyncMock(),AsyncMock(),'codex',60)
        account_response={'account':{'type':'chatgpt','planType':'pro'},'userId':'same-user'}
        rpc=AsyncMock();rpc.request.side_effect=[{},account_response,{'accountId':'account'},account_response,
            account_response,{'accountId':'account'},account_response]
        quota=SimpleNamespace(ordinary_usage_allowed=allowed,spend_control_reached=False,
                              windows=(SimpleNamespace(used_percent=0),)) if quota_known else None
        final_quota=(SimpleNamespace(ordinary_usage_allowed=allowed if last_allowed is None else last_allowed,
                spend_control_reached=False,windows=(SimpleNamespace(used_percent=0),)) if quota_known else None)
        with (patch.object(catalogue,'_StockRPC',return_value=rpc),
              patch.object(catalogue,'_catalogue_peer',side_effect=[20,21 if peer_changed else 20]),
              patch.object(catalogue,'_binary_matches',return_value=True),
              patch.object(catalogue,'_verify_private_login',new_callable=AsyncMock) as login,
              patch.object(catalogue,'_read_pages',new=AsyncMock(return_value=frozenset({'model-b'}))) as pages,
              patch.object(catalogue,'parse_account_rate_limits',side_effect=[quota,final_quota])):
            observed=await site.read_private_stock_author_catalogue(port,clock=lambda:100.)
        methods=[call.args[0] for call in rpc.request.await_args_list]
        self.assertTrue(all(method in {'initialize','account/read','account/rateLimits/read'} for method in methods))
        if quota_known:
            pages.assert_awaited_once()
            self.assertEqual(methods.count('account/rateLimits/read'),2)
        else:
            pages.assert_not_awaited()
        self.assertGreaterEqual(login.await_count,1)
        return observed
    async def test_same_peer_catalogue_survives_seed_model_disappearance(self):
        observed=await self.observe()
        self.assertEqual(observed.models,frozenset({'model-b'}))
        self.assertTrue(observed.ordinary_usage_allowed);self.assertEqual(observed.peer_pid,20)
    async def test_proved_quota_exhaustion_is_positive_hold_not_missing_metadata(self):
        observed=await self.observe(allowed=False)
        self.assertFalse(observed.ordinary_usage_allowed);self.assertEqual(observed.models,frozenset({'model-b'}))
    async def test_later_authenticated_exhaustion_overrides_initial_available_quota(self):
        observed=await self.observe(allowed=True,last_allowed=False)
        self.assertFalse(observed.ordinary_usage_allowed)

    async def test_unknown_quota_or_changed_peer_never_qualifies_snapshot(self):
        self.assertIsNone(await self.observe(quota_known=False))
        self.assertIsNone(await self.observe(peer_changed=True))
