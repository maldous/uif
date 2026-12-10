"""Concrete versioned sender recipe; protected inputs are synthetic, no RPC/turns."""
from dataclasses import asdict, replace
from contextlib import nullcontext
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.handoff_store import digest
from uif.provider_discovery import NormalProviderDiscovery
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding
from uif.stokowski_dynamic_roster import ProviderEnrollment, QualifiedModelRoster
from uif.stokowski_foo_stock_author_site import StockAuthorModelCatalogue
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

path=Path(__file__).resolve().parents[2]/'tools/delivery/stock_author_models_v2.py'
spec=importlib.util.spec_from_file_location('stock_author_models_v2_recipe',path)
recipe=importlib.util.module_from_spec(spec);spec.loader.exec_module(recipe)
W='af4f493a-b39f-4eaf-a9b4-ed11debdf98c';P='ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'


class VersionedRecipeTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enrollment=ProviderEnrollment('codex','codex','b'*64,'c'*64,'d'*64,W,P,'maldous/uif',frozenset({'author'}))
        self.record=asdict(self.enrollment);self.record['roles']=['author']
        self.policy=dict(schema='uif.foo-stock-author-model-policy/2',enrollment=self.record,
            private_policy_sha256='e'*64,model_qualifications={
                model:dict(capabilities=['author-general-coding'],included_only=True,fallback_disabled=True)
                for model in ('model-a','model-b')})
        self.metadata=dict(service='uif1359-stock-writer-fixture.service',socket='/run/uif1359-stock-writer-fixture/app.sock',
            user_id='existing-user',plan_type='pro',model='model-a',client_build_sha256='b'*64,
            account_sha256='c'*64,credential_epoch_sha256='d'*64)
        existing=object.__new__(StockCodexBinding);existing.auth_scope_id='existing-auth-scope'
        self.composition=SimpleNamespace(managed_codex=existing)
        self.bind_policy=Mock(side_effect=lambda *_:AsyncMock())
        self.now=100.;self.clock=lambda:self.now
        self.base=MixedRoutingRelease(NormalProviderDiscovery((),clock=self.clock,interval=10,timeout=5),
            OrdinaryRouteOwner(Path('/var/lib/uif-stokowski/native-core-workspaces/uif'),W,P,
                'maldous/uif','a'*40,(),frozenset({'author'})),model_roster=QualifiedModelRoster(clock=self.clock))
    def build(self,pin=None):
        # The ordinary offline suite need not install the optional live socket
        # dependency. The runtime-qualified run uses its real constructor.
        try:
            import websockets.asyncio.client
            transport=nullcontext()
        except ImportError:
            def initialize(stock,*,auth_scope_id,route,socket_path,included_only):
                self.assertTrue(included_only)
                stock.auth_scope_id=auth_scope_id;stock.route=route;stock.socket_path=socket_path
                stock._cooldown_until=None;stock._busy=False;stock._dispatch_reservation=None
            transport=patch.object(StockCodexBinding,'__init__',initialize)
        with transport,patch.object(recipe,'protected_record',side_effect=[self.metadata,self.policy]):
            return recipe.build_stock_author_models_v2(composition=self.composition,
                metadata_path=Path('/synthetic-metadata'),model_policy_path=Path('/synthetic-policy'),
                model_policy_sha256=pin or digest(self.policy),owner_pid=lambda:20,
                bind_enrolled_policy=self.bind_policy,read_control_decision=Mock(),observe_workspace=Mock())
    async def test_actual_recipe_binds_two_ports_with_one_account_and_thread_policy(self):
        models=self.build()
        self.assertEqual({r.model for r in models.routes},{'model-a','model-b'})
        self.assertEqual(self.bind_policy.call_count,2)
        tools=[call.args[2] for call in self.bind_policy.call_args_list]
        self.assertIs(tools[0],tools[1])
        site=models.sender_ports.prepare_release(self.base,Mock())
        ports=[models.port_for_route(route) for route in models.routes]
        self.assertEqual({p.stock.auth_scope_id for p in ports},{'existing-auth-scope'})
        self.assertEqual({p.stock.socket_path for p in ports},{self.metadata['socket']})
        self.assertEqual({p.stock.route.user_id for p in ports},{'existing-user'})
        catalogue=StockAuthorModelCatalogue(models.routes[0],frozenset({'model-a','model-b','unqualified'}),True,100.,130.,20)
        with patch('uif.stokowski_foo_stock_author_models.read_private_stock_author_catalogue',
                   new=AsyncMock(return_value=catalogue)):
            self.assertEqual(await site.discovery.diagnostics[-1].read(),{'qualified_models':2})
        self.assertEqual({row.route.model for _,row in self.base.model_roster._current().values()},{'model-a','model-b'})
        for port in ports:
            self.assertIs(port.thread_tool_policy,tools[0])
    async def test_policy_or_account_mismatch_never_builds_senders(self):
        with self.assertRaises(Exception):self.build('0'*64)
        self.bind_policy.assert_not_called()
        self.metadata['account_sha256']='0'*64
        with self.assertRaises(Exception):self.build()
        self.bind_policy.assert_not_called()

    async def test_model_price_or_fallback_qualification_is_never_inferred_from_visibility(self):
        for field in ('included_only','fallback_disabled'):
            self.policy['model_qualifications']['model-b'][field]=False
            with self.assertRaises(Exception):self.build()
            self.bind_policy.assert_not_called()
            self.policy['model_qualifications']['model-b'][field]=True

    async def test_unrelated_model_policy_addition_preserves_old_route_after_reconstruction(self):
        first=self.build();first.sender_ports.prepare_release(self.base,Mock())
        route=next(route for route in first.routes if route.model=='model-b')
        self.policy['model_qualifications']['model-c']=dict(
            capabilities=['author-general-coding'],included_only=True,fallback_disabled=True)
        second=self.build()
        cold_base=replace(self.base,model_roster=QualifiedModelRoster(clock=self.clock))
        second.sender_ports.prepare_release(cold_base,Mock())
        current=next(row for row in second.routes if row.model=='model-b')
        self.assertEqual(current,route)
        self.assertIsNotNone(second.port_for_route(route))
        admission=SimpleNamespace(assignment=SimpleNamespace(scope=SimpleNamespace(
            key=SimpleNamespace(workspace_id=W,project_id=P))))
        receipt=dict(route_id=route.route_id,client=route.client,model=route.model,role='author')
        self.assertEqual(second.sender_ports.read_terminal_route(admission,receipt),route)
