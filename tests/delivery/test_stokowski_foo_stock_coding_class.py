"""A newly visible coding model joins the real roster without a name table."""
from dataclasses import replace
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock,Mock,patch
from types import SimpleNamespace as NS

from uif.handoff_store import digest
from uif.provider_discovery import Adapter,NormalProviderDiscovery
from uif.provider_pool import ProviderRoute,RouteAvailability
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding,StockCodexRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment,QualifiedModelRoster
from uif.stokowski_foo_stock_author_site import FooStockAuthorSender,StockAuthorMetadata
from uif.stokowski_foo_stock_coding_class import CodingModel,CodingClassSnapshot,_read_class_pages,build_stock_coding_class,class_route_pin
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_native_stock_author import StockNativeAuthorPort
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy

W='workspace';P='project';MOD='uif.stokowski_foo_stock_coding_class'
class CodingClassTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now=100.;self.clock=lambda:self.now;self.classpin='a'*64
        self.enrollment=ProviderEnrollment('codex','codex','b'*64,'c'*64,'d'*64,W,P,'maldous/uif',frozenset({'author'}))
        self.tools=StockThreadToolPolicy(frozenset())
        self.base=MixedRoutingRelease(NormalProviderDiscovery((),clock=self.clock,interval=10,timeout=5),
            OrdinaryRouteOwner(Path('/native'),W,P,'maldous/uif','a'*40,(),frozenset({'author'})),
            model_roster=QualifiedModelRoster(clock=self.clock))
        def finalize(sender):
            port=StockNativeAuthorPort(sender.route,sender.stock,sender.owner_pid,sender.credential_epoch,
                AsyncMock(),AsyncMock(),'codex',60,Path('/private'),self.tools)
            def terminal(admission,receipt):
                return sender.route if receipt.get('route_id')==sender.route.route_id else None
            return lambda base,publication:replace(base,stock_author=port),terminal
        p=patch(MOD+'.stock_author_release_ports',side_effect=finalize);p.start();self.addCleanup(p.stop)
        self.make=Mock(side_effect=lambda model,caps,clock:self.sender(model))
        self.seed=self.sender('model-a')
        self.policy_current=Mock(return_value=True)
        self.owner=build_stock_coding_class(seed=self.seed,enrollment=self.enrollment,class_policy_sha256=self.classpin,make_sender=self.make,assert_class_current=self.policy_current,max_cold_restores=2)
        self.site=self.owner.sender_ports.prepare_release(self.base,Mock())
        self.read=AsyncMock(return_value=self.snapshot(('model-a',)))
        p=patch(MOD+'.read_stock_coding_class',self.read);p.start();self.addCleanup(p.stop);self.metadata_patch=p
        self.refresh=self.site.discovery.diagnostics[-1].read
    def sender(self,model):
        route=ProviderRoute('coding-'+model,'codex','codex',model,'b'*64,'c'*64,'d'*64,
            class_route_pin(self.classpin,model),W,P,'maldous/uif',frozenset({'author'}))
        stock=StockCodexBinding.__new__(StockCodexBinding);stock.route=StockCodexRoute(model,'same-user','pro')
        stock.auth_scope_id='same-auth';stock.socket_path='/run/same.sock';stock._cooldown_until=None
        def project(evidence,request):
            if type(evidence) is not StockAuthorMetadata or evidence.route!=route or not evidence.observed_at<=self.now<evidence.expires_at:return None
            return RouteAvailability(route,request,'available',evidence.observed_at,evidence.expires_at,'e'*64,True,True,True)
        return FooStockAuthorSender('same-private',route,stock,lambda:20,lambda:'d'*64,AsyncMock(),'codex',60,
            Adapter(route,AsyncMock(),project,lambda *_:frozenset({'author-general-coding'})),AsyncMock(),self.tools)
    def snapshot(self,names,allowed=True):
        return CodingClassSnapshot(self.seed.route,tuple(CodingModel(name,'Provider model for coding',('text',),'medium',('medium',)) for name in names),allowed,self.now,self.now+30,20)
    async def test_future_coding_model_joins_actual_discovery_without_a_per_name_table(self):
        self.assertEqual(await self.refresh(),{'qualified_models':1})
        self.now+=1;self.read.return_value=self.snapshot(('model-a','brand-new-model'))
        self.assertEqual(await self.refresh(),{'qualified_models':2})
        self.make.assert_called_once_with('brand-new-model',frozenset({'author-general-coding'}),self.clock)
        self.assertEqual({row.route.model for _,row in self.base.model_roster._current().values()},{'model-a','brand-new-model'})
    async def test_withdrawn_original_port_is_retained_and_reentry_uses_identical_identity(self):
        self.read.return_value=self.snapshot(('model-a','new-model'));await self.refresh()
        route=next(route for route in self.owner.models.routes if route.model=='new-model')
        port=self.owner.models.port_for_route(route)
        self.now+=1;self.read.return_value=self.snapshot(('model-a',));await self.refresh()
        self.assertIs(self.owner.models.port_for_route(route),port)
        self.assertEqual({row.route.model for _,row in self.base.model_roster._current().values()},{'model-a'})
        self.now+=1;self.read.return_value=self.snapshot(('new-model',));await self.refresh()
        self.assertIs(self.owner.models.port_for_route(route),port);self.assertEqual(self.make.call_count,1)
    async def test_unknown_quota_hold_foreign_epoch_stale_peer_and_noncoding_never_add(self):
        for snapshot in (None,replace(self.snapshot(('future',)),ordinary_usage_allowed=False),
            replace(self.snapshot(('future',)),peer_pid=21),replace(self.snapshot(('future',)),expires_at=self.now),
            replace(self.snapshot(('future',)),route=replace(self.seed.route,credential_epoch_sha256='9'*64)),
            replace(self.snapshot(('future',)),rows=(CodingModel('future','visual-only',('image',),'medium',('medium',)),))):
            self.now+=1
            self.read.return_value=snapshot
            await self.refresh()
        self.make.assert_not_called()
    async def test_sender_factory_cannot_change_account_or_class_policy_identity(self):
        self.make.side_effect=lambda model,caps,clock:replace(self.sender(model),route=replace(self.sender(model).route,account_sha256='9'*64))
        self.read.return_value=self.snapshot(('future',))
        with self.assertRaises(Exception):await self.refresh()
        self.assertEqual(len(self.owner.models.routes),1)
    async def test_model_name_alone_does_not_grant_coding_or_other_roles(self):
        row=CodingModel('coding-model','fast response model',('text',),'medium',('medium',))
        self.assertFalse(row.qualifies())
        self.assertTrue(replace(row,description='Fast model for CODING').qualifies())
        self.assertFalse(replace(row,description='Not recommended for coding').qualifies())
        self.assertFalse(replace(row,model='../coding',description='coding').qualifies())
    async def test_bounded_model_metadata_parser_refuses_duplicate_or_alias_inference(self):
        row=dict(id='a',model='a',hidden=False,description='Model for coding',inputModalities=['text'],
            defaultReasoningEffort='medium',supportedReasoningEfforts=[dict(reasoningEffort='medium')])
        rpc=NS(request=AsyncMock(return_value={'data':[row], 'nextCursor':None}))
        self.assertTrue((await _read_class_pages(rpc))[0].qualifies())
        rpc.request.return_value={'data':[row,row],'nextCursor':None}
        with self.assertRaises(Exception):await _read_class_pages(rpc)
        rpc.request.return_value={'data':[{**row,'model':'alias'}],'nextCursor':None}
        self.assertEqual(await _read_class_pages(rpc),())
    async def test_cold_retained_selector_reconstructs_port_without_admitting_withdrawn_model(self):
        receipt={'route_id':'coding-withdrawn','client':'codex','model':'withdrawn','role':'author'}
        route=self.owner.sender_ports.read_terminal_route(NS(),receipt)
        self.assertEqual(route.model,'withdrawn')
        self.assertIsNotNone(self.owner.models.port_for_route(route))
        self.read.assert_not_awaited()
        self.assertEqual(self.base.model_roster._current(),{})
        self.read.return_value=self.snapshot(('model-a',));await self.refresh()
        self.assertEqual({row.route.model for _,row in self.base.model_roster._current().values()},{'model-a'})
        self.assertIsNotNone(self.owner.models.port_for_route(route))
    async def test_malformed_or_foreign_cold_identity_never_caches_a_port(self):
        self.assertIsNone(self.owner.sender_ports.read_terminal_route(NS(),{
            'route_id':'wrong-route','model':'withdrawn','role':'author'}))
        self.assertEqual(len(self.owner.models.routes),1)
        self.assertIsNone(self.owner.sender_ports.read_terminal_route(NS(),{
            'route_id':'coding-../bad','model':'../bad','role':'author'}))
        self.assertEqual(len(self.owner.models.routes),1)
    async def test_authenticated_metadata_reader_rechecks_peer_binary_epoch_account_and_quota_without_turns(self):
        from uif.handoff_store import digest
        self.metadata_patch.stop()
        from uif.stokowski_foo_stock_coding_class import read_stock_coding_class
        stock=self.seed.stock;stock._connection_error=ConnectionError;stock._verify_account=Mock()
        context=AsyncMock();context.__aenter__.return_value=AsyncMock()
        stock._connect=Mock(return_value=context)
        route=replace(self.seed.route,account_sha256=digest('account'),credential_epoch_sha256=digest('session'))
        port=StockNativeAuthorPort(route,stock,lambda:20,lambda:route.credential_epoch_sha256,
            AsyncMock(),AsyncMock(),'codex',60,Path('/private'),self.tools)
        row=dict(id='model-a',model='model-a',hidden=False,description='Model for coding',inputModalities=['text'],
            defaultReasoningEffort='medium',supportedReasoningEfforts=[dict(reasoningEffort='medium')])
        calls=[]
        async def request(method,params):
            calls.append(method)
            if method=='initialize':return {}
            if method=='accountSession/list':return {'activeSessionId':'session','sessions':[{
                'isActive':True,'sessionId':'session','userId':'same-user','selectedWorkspaceAccountId':'account'}]}
            if method=='account/read':return {}
            if method=='account/rateLimits/read':return {'accountId':'account'}
            if method=='model/list':return {'data':[row],'nextCursor':None}
            raise AssertionError('Forbidden effect API '+method)
        rpc=NS(request=AsyncMock(side_effect=request))
        allowance=NS(ordinary_usage_allowed=True,spend_control_reached=False,windows=(NS(used_percent=1),))
        with patch(MOD+'._StockRPC',return_value=rpc),patch(MOD+'._socket_identity',return_value=20),\
             patch(MOD+'._binary_matches',side_effect=(True,True)) as binary,\
             patch(MOD+'.parse_account_rate_limits',return_value=allowance):
            snapshot=await read_stock_coding_class(port,clock=self.clock)
        self.assertTrue(snapshot.ordinary_usage_allowed);self.assertTrue(snapshot.rows[0].qualifies())
        self.assertEqual(calls.count('accountSession/list'),2)
        self.assertEqual(calls.count('account/rateLimits/read'),2)
        self.assertEqual(binary.call_count,2);self.assertEqual(stock._verify_account.call_count,4)
        self.assertEqual(set(calls),{'initialize','accountSession/list','account/read','account/rateLimits/read','model/list'})
        with patch(MOD+'._StockRPC',return_value=rpc),patch(MOD+'._socket_identity',return_value=20),\
             patch(MOD+'._binary_matches',side_effect=(True,False)),\
             patch(MOD+'.parse_account_rate_limits',return_value=allowance):
            self.assertIsNone(await read_stock_coding_class(port,clock=self.clock))

    async def test_delayed_authenticated_catalogue_survives_and_outer_cancellation_propagates(self):
        self.metadata_patch.stop()
        from uif.stokowski_foo_stock_coding_class import read_stock_coding_class
        stock=self.seed.stock;stock._connection_error=ConnectionError;stock._verify_account=Mock()
        context=AsyncMock();connection=AsyncMock();context.__aenter__.return_value=connection
        stock._connect=Mock(return_value=context)
        entered=__import__('asyncio').Event();release=__import__('asyncio').Event()
        route=replace(self.seed.route,account_sha256=digest('account'),credential_epoch_sha256=digest('session'))
        port=StockNativeAuthorPort(route,stock,lambda:20,lambda:route.credential_epoch_sha256,
            AsyncMock(),AsyncMock(),'codex',60,Path('/private'),self.tools)
        row=dict(id='model-a',model='model-a',hidden=False,description='Model for coding',inputModalities=['text'],
            defaultReasoningEffort='medium',supportedReasoningEfforts=[dict(reasoningEffort='medium')])
        async def request(method,params):
            if method=='model/list':
                entered.set();await release.wait();return {'data':[row],'nextCursor':None}
            if method=='initialize' or method=='account/read':return {}
            if method=='accountSession/list':return {'activeSessionId':'session','sessions':[{'isActive':True,'sessionId':'session','userId':'same-user','selectedWorkspaceAccountId':'account'}]}
            if method=='account/rateLimits/read':return {'accountId':'account'}
            raise AssertionError(method)
        rpc=NS(request=AsyncMock(side_effect=request))
        allowance=NS(ordinary_usage_allowed=True,spend_control_reached=False,windows=(NS(used_percent=1),))
        with patch(MOD+'._StockRPC',return_value=rpc),patch(MOD+'._socket_identity',return_value=20),\
             patch(MOD+'._binary_matches',return_value=True),patch(MOD+'.parse_account_rate_limits',return_value=allowance):
            task=__import__('asyncio').create_task(read_stock_coding_class(port,clock=self.clock))
            await entered.wait();self.assertFalse(task.done());release.set()
            self.assertIsNotNone(await task)
            release.clear();entered.clear()
            task=__import__('asyncio').create_task(read_stock_coding_class(port,clock=self.clock))
            await entered.wait();task.cancel()
            with self.assertRaises(__import__('asyncio').CancelledError):await task

    async def test_changed_independent_class_policy_holds_before_and_after_metadata(self):
        self.policy_current.return_value=False
        self.assertIsNone(await self.refresh());self.read.assert_not_awaited()
        self.policy_current.return_value=True;self.policy_current.side_effect=(True,False)
        self.read.return_value=self.snapshot(('brand-new',))
        self.assertIsNone(await self.refresh());self.make.assert_not_called()

    async def test_matching_257th_historical_model_is_admitted_and_old_model_reenters_exactly(self):
        first=None
        for index in range(1,256):
            self.now+=1;self.read.return_value=self.snapshot(('model-a','future-'+str(index)))
            self.assertEqual(await self.refresh(),{'qualified_models':2})
            if index==1:
                first=next(route for route in self.owner.models.routes if route.model=='future-1')
                original=self.owner.models.port_for_route(first)
        self.assertEqual(len(self.owner.models.routes),256)
        self.now+=1;self.read.return_value=self.snapshot(('model-a','future-256'))
        self.assertEqual(await self.refresh(),{'qualified_models':2})
        self.assertEqual(len(self.owner.models.routes),257)
        self.assertEqual({row.route.model for _,row in self.base.model_roster._current().values()}, {'model-a','future-256'})
        self.assertIs(self.owner.models.port_for_route(first),original)
        self.now+=1;self.read.return_value=self.snapshot(('model-a','future-1'))
        self.assertEqual(await self.refresh(),{'qualified_models':2})
        self.assertIs(self.owner.models.port_for_route(first),original)
        self.assertEqual(self.make.call_count,256)

    async def test_cold_selector_budget_does_not_consume_authenticated_catalogue_capacity(self):
        def receipt(model):return {'route_id':'coding-'+model,'model':model,'client':'codex','role':'author'}
        self.assertIsNotNone(self.owner.sender_ports.read_terminal_route(NS(),receipt('cold-one')))
        self.assertIsNotNone(self.owner.sender_ports.read_terminal_route(NS(),receipt('cold-two')))
        with self.assertRaises(Exception):self.owner.sender_ports.read_terminal_route(NS(),receipt('new-authentic'))
        self.now+=1;self.read.return_value=self.snapshot(('model-a','new-authentic'))
        self.assertEqual(await self.refresh(),{'qualified_models':2})
        self.assertIn('new-authentic',{row.route.model for _,row in self.base.model_roster._current().values()})
        self.now+=1;self.read.return_value=self.snapshot(('model-a','cold-one'))
        self.assertEqual(await self.refresh(),{'qualified_models':2})
        self.assertIsNotNone(self.owner.sender_ports.read_terminal_route(NS(),receipt('cold-three')))

    async def test_coding_claim_requires_positive_provider_declaration_and_supported_reasoning(self):
        valid=CodingModel('future','A capable model for complex coding and professional work.',('text',),'medium',('low','medium'))
        self.assertTrue(valid.qualifies())
        for description in ('This model is unsuitable for coding.', 'This model is unsuited for coding.',
                'An unsuitable model for coding.', 'A model not intended for coding.',
                'A model for coding tasks only.', 'A model that discusses coding performance.',
                'A model for images and everyday work.', ''):
            with self.subTest(description=description):
                self.assertFalse(replace(valid,description=description).qualifies())
        for changed in ({'default_effort':'none','efforts':('none',)},
                {'default_effort':'medium','efforts':('low',)},
                {'default_effort':'future-unknown','efforts':('future-unknown',)},
                {'efforts':()}, {'input_modalities':('image',)}):
            with self.subTest(changed=changed):self.assertFalse(replace(valid,**changed).qualifies())


class CandidateClassTests(CodingClassTests):
    async def test_cold_candidate_preparation_uses_retained_route_without_admission_refresh(self):
        from uif.stokowski_trial_original import ORDINARY_FIELD
        admission=NS(workspace=Path('/native/UIF-1'))
        intent={'route_id':'coding-future-coding-model','client':'codex','model':'future-coding-model'}
        checkpoint=NS(prepare_candidate=AsyncMock(return_value='sealed-candidate'),read_normal_candidate=Mock(return_value='candidate-readback'))
        with patch('uif.stokowski_trial_original.read_settlement',return_value={ORDINARY_FIELD:{'intent':intent}}),patch('uif.stokowski_foo_stock_model_lineage.bind_stock_model_lineage',return_value=checkpoint) as bind:
            self.assertEqual(await self.owner.prepare_candidate('owner','issue','attempt',admission),'sealed-candidate')
            port=self.owner.models.port_for_route(self.owner.models.routes[-1])
            self.assertEqual(port.route.model,'future-coding-model')
            self.assertEqual(self.owner.read_normal_candidate('hint',admission),'candidate-readback')
            self.assertIs(self.owner.models.port_for_route(port.route),port)
            self.assertEqual(self.base.model_roster._current(),{})
            self.read.assert_not_awaited()
            checkpoint.prepare_candidate.assert_awaited_once_with('owner','issue','attempt',admission)
            self.assertTrue(bind.call_count>=2)
