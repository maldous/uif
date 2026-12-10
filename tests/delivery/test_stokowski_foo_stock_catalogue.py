from dataclasses import replace
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment
from uif.stokowski_foo_stock_catalogue import (
    _read_pages, bind_catalogued_stock_owner, mount_current_stock_assess_catalogue, read_enrolled_stock_catalogue,
)
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_foo_stock_model_feed import FooStockModelObservation, FooStockModelOwner
from uif.stokowski_native_stock_assessment import StockNativeAssessmentPort
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


_MOD = "uif.stokowski_foo_stock_catalogue"


def page(*data, after=None):
    return {"data": list(data), "nextCursor": after}


def model(name, *, target=None, hidden=False):
    return {"id": name, "model": target or name, "hidden": hidden}


class CatalogueReadTest(IsolatedAsyncioTestCase):
    def fixture(self, name="model-a"):
        roles = frozenset({"assess"})
        owner = OrdinaryRouteOwner(Path("/native"), "workspace", "project", "maldous/uif", "a" * 40, ())
        enr = ProviderEnrollment("codex", "codex", "b" * 64, "c" * 64, "d" * 64,
                                 "workspace", "project", "maldous/uif", roles)
        route = ProviderRoute(name, "codex", "codex", name, "b" * 64, "c" * 64, "d" * 64,
                              "e" * 64, "workspace", "project", "maldous/uif", roles)
        stock = object.__new__(StockCodexBinding)
        stock.route = StockCodexRoute(name, "user", "pro")
        stock.auth_scope_id, stock.socket_path = "scope", "/run/example.sock"
        stock._connection_error = ConnectionError
        connection = AsyncMock()
        stock._connect = Mock(return_value=AsyncMock())
        stock._connect.return_value.__aenter__.return_value = connection
        return enr, StockNativeAssessmentPort(route, stock, owner, Mock(), lambda: "d" * 64,
                                              Mock(), "codex", 60, binary_matches=Mock(return_value=True))

    async def test_complete_pages_exclude_hidden_and_alias(self):
        rpc = AsyncMock()
        rpc.request.side_effect = [page(model("a"), model("alias", target="b"), after="p2"),
                                   page(model("b"), model("hidden", hidden=True))]
        self.assertEqual(await _read_pages(rpc), frozenset({"a", "b"}))
        self.assertEqual(rpc.request.call_args.args,
                         ("model/list", {"includeHidden": False, "limit": 32, "cursor": "p2"}))

    async def test_repeated_cursor_and_model_reject_snapshot(self):
        for pages in ([page(model("a"), after="same"), page(model("b"), after="same")],
                      [page(model("a"), after="next"), page(model("a"))]):
            rpc = AsyncMock()
            rpc.request.side_effect = pages
            with self.assertRaises(ValueError):
                await _read_pages(rpc)

    async def test_catalogue_checks_current_account_on_both_sides_without_calls_to_models(self):
        _, peer = self.fixture()
        rpc = AsyncMock()
        rpc.request.side_effect = [{}, page(model("model-a"))]
        with (patch(_MOD+"._StockRPC", return_value=rpc),
              patch(_MOD+"._catalogue_peer", side_effect=[20, 20]),
              patch(_MOD+"._binary_matches", return_value=True),
              patch(_MOD+"._account", new_callable=AsyncMock) as checks):
            self.assertEqual(await read_enrolled_stock_catalogue(peer), frozenset({"model-a"}))
            self.assertEqual(checks.await_count, 2)
            self.assertTrue(all(x.kwargs == {"allowance": False} for x in checks.await_args_list))
        self.assertEqual([x.args[0] for x in rpc.request.call_args_list], ["initialize", "model/list"])

    async def test_missing_catalogue_never_renews_existing_owner_models(self):
        enr, peer = self.fixture()
        read = AsyncMock(return_value=())
        owner = bind_catalogued_stock_owner(FooStockModelOwner(enr, read), enrolled_peer=peer)
        with patch(_MOD+".read_enrolled_stock_catalogue", new=AsyncMock(return_value=None)):
            self.assertIsNone(await owner.read_qualified())
        read.assert_not_awaited()

    async def test_catalogue_never_adds_unenrolled_route_and_removes_missing_models(self):
        enr, peer = self.fixture()
        _, second = self.fixture("model-b")
        def row(port):
            return FooStockModelObservation(port, Adapter(port.route, Mock(), Mock()), {}, 20)
        existing = row(second)
        owner = bind_catalogued_stock_owner(FooStockModelOwner(enr, AsyncMock(return_value=(row(peer), existing))),
                                           enrolled_peer=peer)
        with patch(_MOD+".read_enrolled_stock_catalogue", new=AsyncMock(return_value=frozenset({"model-b", "model-c"}))):
            self.assertEqual(await owner.read_qualified(), (existing,))
        with patch(_MOD+".read_enrolled_stock_catalogue", new=AsyncMock(return_value=frozenset())):
            self.assertEqual(await owner.read_qualified(), ())

    async def test_current_live_mount_is_metadata_only_and_preserves_sender(self):
        _, peer = self.fixture()
        base = MixedRoutingRelease(NormalProviderDiscovery((), clock=lambda: 100, interval=10, timeout=5),
                                   peer.owner, stock_assessment=peer)
        active = mount_current_stock_assess_catalogue(base)
        self.assertIs(active.stock_assessment, peer)
        self.assertEqual(active.discovery.adapters, base.discovery.adapters)
        self.assertIs(mount_current_stock_assess_catalogue(active), active)
        with patch(_MOD+".read_enrolled_stock_catalogue", new=AsyncMock(return_value=frozenset({"model-a", "model-b"}))):
            self.assertEqual(await active.discovery.diagnostics[-1].read(), {
                "visible_models": 2, "enrolled_model": "model-a", "enrolled_model_visible": True,
                "additional_models_enrolled": False,
            })


class IncludedAccountCatalogueTest(IsolatedAsyncioTestCase):
    fixture = CatalogueReadTest.fixture
    async def test_explicit_quota_hold_withdraws_all_assess_models_without_reading_old_rows(self):
        from uif.stokowski_foo_stock_catalogue import StockModelCatalogue
        enr,peer=self.fixture()
        read=AsyncMock(return_value=())
        owner=bind_catalogued_stock_owner(FooStockModelOwner(enr,read),enrolled_peer=peer,
                                         require_included_allowance=True)
        snapshot=StockModelCatalogue(peer.route,frozenset({'model-a','model-b'}),False,100,130,20)
        with patch(_MOD+'.read_enrolled_stock_model_catalogue',new=AsyncMock(return_value=snapshot)):
            self.assertEqual(await owner.read_qualified(),())
        read.assert_not_awaited()
    async def test_unknown_account_quota_never_renews_assess_owner_rows(self):
        enr,peer=self.fixture();read=AsyncMock(return_value=())
        owner=bind_catalogued_stock_owner(FooStockModelOwner(enr,read),enrolled_peer=peer,
                                         require_included_allowance=True)
        with patch(_MOD+'.read_enrolled_stock_model_catalogue',new=AsyncMock(return_value=None)):
            self.assertIsNone(await owner.read_qualified())
        read.assert_not_awaited()
