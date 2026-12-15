from dataclasses import replace
import asyncio
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment, QualifiedModelRoster
from uif.stokowski_foo_stock_model_feed import (
    FooStockModelObservation, FooStockModelOwner, stock_assess_model_feed, stock_author_model_roster_ports,
)
from uif.stokowski_provider_observer import OwnerProviderRequest
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_native_provider_runner import NativeStage, ReservedSender
from uif.stokowski_native_stock_assessment import StockNativeAssessmentPort
from uif.stokowski_native_stock_author import StockNativeAuthorPort
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

W = "a0f493a0-b39f-4eaf-a9b4-ed11debdf98c"
P = "afb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
I = "aadab0c6-a2a9-4c58-82b6-229e9b6e093f"


class FooStockModelFeedTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 100.0
        self.clock = lambda: self.now
        self.roster = QualifiedModelRoster(clock=self.clock)
        self.native = OrdinaryRouteOwner(Path("/native"), W, P, "maldous/uif", "a" * 40, ())
        self.release = MixedRoutingRelease(
            NormalProviderDiscovery((), clock=self.clock, interval=10, timeout=5),
            self.native, model_roster=self.roster,
        )
        self.read = AsyncMock()

    def model(self, name, role):
        route = ProviderRoute(name, "codex", "codex", name, "b" * 64, "c" * 64, "d" * 64,
                              "e" * 64, W, P, "maldous/uif", frozenset({role}))
        stock = object.__new__(StockCodexBinding)
        stock.route = StockCodexRoute(name, "user", "pro")
        if role == "assess":
            port = StockNativeAssessmentPort(route, stock, self.native, Mock(), Mock(), Mock(), "codex", 60)
        else:
            port = StockNativeAuthorPort(route, stock, Mock(), Mock(), Mock(), Mock(), "codex", 60)
        adapter = Adapter(route, AsyncMock(), lambda evidence, req: self.available(evidence, req),
                          lambda *_: frozenset({"test-capability"}))
        return FooStockModelObservation(port, adapter, route, 120)

    def available(self, route, req):
        return RouteAvailability(route, req, "available", 100, 120, "f" * 64, True, True, True)

    def request(self, role, route):
        return PoolRequest(LinearKey(W, P, I), "maldous/uif", "a" * 64, "a" * 64,
                           "a" * 32, "ordinary-software", role, "new", (route.route_id,))

    def owner(self, role, read_terminal_route=None):
        return FooStockModelOwner(
            ProviderEnrollment("codex", "codex", "b" * 64, "c" * 64, "d" * 64, W, P, "maldous/uif",
                               frozenset({role})),
            self.read, read_terminal_route,
        )

    async def test_assess_model_refresh_and_withdrawal_preserve_existing_assessor(self):
        old = self.model("old-model", "assess")
        base = replace(self.release, stock_assessment=old.port,
                       observe_owner=replace(self.native, routes=(old.port.route,)))
        site = stock_assess_model_feed(base, owner=self.owner("assess"))
        self.assertIs(site.stock_assessment, old.port)
        self.read.assert_not_called()
        a, b = self.model("model-a", "assess"), self.model("model-b", "assess")
        read = site.discovery.diagnostics[-1].read
        self.read.return_value = (a, b)
        self.assertEqual(await read(), {"qualified_models": 2})
        self.assertEqual(set(self.roster._current()), {"model-a", "model-b"})
        self.read.return_value = None
        self.now += 1
        self.assertIsNone(await read())
        self.assertEqual(set(self.roster._current()), {"model-a", "model-b"})
        self.read.return_value = ()
        self.now += 1
        self.assertEqual(await read(), {"qualified_models": 0})
        self.assertEqual(self.roster._current(), {})

    async def test_reject_foreign_or_wrong_role_entire_snapshot(self):
        site = stock_assess_model_feed(self.release, owner=self.owner("assess"))
        a = self.model("model-a", "assess")
        foreign = replace(a.port.route, account_sha256="a" * 64)
        bad = replace(a, port=replace(a.port, route=foreign), adapter=replace(a.adapter, route=foreign))
        for rows in ((a, self.model("model-b", "author")), (a, bad), (a, a)):
            self.read.return_value = rows
            self.assertIsNone(await site.discovery.diagnostics[-1].read())
            self.assertEqual(self.roster._current(), {})

    async def test_author_chooses_exact_port_and_reserves_no_live_send(self):
        terminal = Mock()
        ports = stock_author_model_roster_ports(self.owner("author", terminal))
        self.assertIs(ports.read_terminal_route, terminal)
        site = ports.prepare_release(self.release, None)
        a, b = self.model("model-a", "author"), self.model("model-b", "author")
        self.read.return_value = (a, b)
        await site.discovery.diagnostics[-1].read()
        route = b.port.route
        request = self.request("author", route)
        choice = PoolSelection(route, self.available(route, request), None)
        stage = NativeStage(I, "UIF-42", "investigate", "author", 1, 0,
                            request.scope_sha256, "workspace-write", Path("/native/UIF-42"))
        invoke = AsyncMock()
        inner = ReservedSender(stage, route.route_id, route.client, route.model, request.operation_id, invoke)
        with patch("uif.stokowski_foo_stock_model_feed.reserve_stock_native_author",
                   new=AsyncMock(return_value=inner)) as reserve:
            selected = await self.roster.reserve(stage, choice)
            self.assertIsNotNone(selected)
            self.assertIs(selected.selected_route, route)
            reserve.assert_awaited_once_with(stage, choice, b.port)
            invoke.assert_not_called()

    async def test_absent_author_snapshot_joins_registered_refresh_then_reserves_once(self):
        terminal = Mock()
        site = stock_author_model_roster_ports(self.owner("author", terminal)).prepare_release(self.release, None)
        row = self.model("model-a", "author")
        entered, release = asyncio.Event(), asyncio.Event()

        async def read():
            entered.set()
            await release.wait()
            return (row,)

        self.read.side_effect = read
        stage = NativeStage(I, "UIF-42", "investigate", "author", 1, 0,
                            "a" * 64, "workspace-write", Path("/native/UIF-42"))

        async def owner(observed_stage, routes):
            self.assertEqual(observed_stage, stage)
            self.assertEqual(routes, (row.port.route,))
            request = self.request("author", row.port.route)
            return OwnerProviderRequest(stage, request, routes, False, False,
                                        frozenset({"test-capability"}))

        observe = self.roster.bind_observer(owner, installed_discovery=site.discovery)
        invoke = AsyncMock()
        inner = ReservedSender(stage, row.port.route.route_id, row.port.route.client,
                               row.port.route.model, self.request("author", row.port.route).operation_id,
                               invoke)
        with patch("uif.stokowski_foo_stock_model_feed.reserve_stock_native_author",
                   new=AsyncMock(return_value=inner)) as reserve:
            async def start():
                await entered.wait()
                snapshot_task = asyncio.create_task(observe(stage))
                await asyncio.sleep(0)
                self.assertFalse(snapshot_task.done())
                release.set()
                snapshot = await snapshot_task
                choice = __import__("uif.provider_pool", fromlist=["select_route"]).select_route(
                    snapshot.request, routes=snapshot.routes, observations=snapshot.observations,
                    now=snapshot.now, owner_paused=snapshot.owner_paused,
                    pending_original=snapshot.pending_original,
                    registered_clients=snapshot.registered_clients,
                )
                self.assertEqual(choice.route, row.port.route)
                selected = await self.roster.reserve(stage, choice)
                self.assertIs(selected.selected_route, row.port.route)
                reserve.assert_awaited_once_with(stage, choice, row.port)
                return None

            await site.discovery.run(start)

    async def test_expired_model_and_generation_bound_readback(self):
        site = stock_assess_model_feed(self.release, owner=self.owner("assess"))
        self.read.return_value = (self.model("model-a", "assess"),)
        await site.discovery.diagnostics[-1].read()
        self.now = 120.0
        self.assertEqual(self.roster._current(), {})
