from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
from uif.provider_discovery import NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
from uif.stokowski_foo_assessment_site import commission_foo_assessment
from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


class FooAssessmentSiteTests(TestCase):
    def setUp(self):
        self.route = ProviderRoute(
            "stock-assess", "codex", "codex", "fixture-stock", *("a" * 64,) * 4,
            "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002",
            "maldous/uif", frozenset({"assess"}),
        )
        self.hosted = replace(self.route, route_id="free-assess", client="opencode",
                              provider="openrouter", model="fixture/dated:free")
        owner = OrdinaryRouteOwner(
            Path("/var/lib/uif-stokowski/native-core-workspaces/uif"),
            self.route.workspace_id, self.route.project_id, self.route.repository, "b" * 40,
            (), frozenset({"assess", "author", "publish"}),
        )
        discovery = NormalProviderDiscovery((), clock=lambda: 50, interval=10, timeout=2)
        self.base = MixedRoutingRelease(discovery, owner)
        stock = object.__new__(StockCodexBinding)
        stock.route = StockCodexRoute(self.route.model, "fixture", "pro")
        stock.socket_path = "/run/uif-stokowski-stock-codex/app.sock"
        self.inputs = dict(
            stock_route=self.route, stock=stock, hosted_routes=(self.hosted,),
            catalogue=OpenRouterCatalogueReader(clock=discovery.clock, planner=ProviderCatalogueRefresh("openrouter", 90)),
            credential_epoch=lambda: None, assert_isolated=AsyncMock(return_value=False),
            limit_id="codex", max_turn_seconds=60,
        )

    def test_installs_both_protected_readers_and_preserves_other_native_roles(self):
        candidate = commission_foo_assessment(self.base, **self.inputs)
        with (
            patch("uif.stokowski_mixed_routing.install_provider_roster") as install,
            patch("uif.stokowski_mixed_routing.install_prepared_author"),
        ):
            bind_mixed_routing(candidate)(object(), object())
        discovery = install.call_args.args[2]
        self.assertEqual([a.route for a in discovery.adapters], [self.route, self.hosted])
        self.assertEqual([a.route_id for a in discovery.diagnostics], ["ordinary-openrouter-catalogue"])
        self.assertEqual(candidate.observe_owner.native_roles, {"author", "publish"})
        self.assertIs(candidate.stock_assessment.owner, candidate.observe_owner)
        self.assertIn("assess", self.base.observe_owner.native_roles)

    def test_rejects_route_substitutions(self):
        for hosted in (
            replace(self.hosted, repository="other/repo"), replace(self.hosted, route_id=self.route.route_id),
            replace(self.hosted, model="openrouter/auto"), replace(self.hosted, roles=frozenset({"review"})),
        ):
            with self.subTest(route=hosted), self.assertRaises(ValueError):
                commission_foo_assessment(self.base, **(self.inputs | {"hosted_routes": (hosted,)}))
        self.inputs["stock"].socket_path = "/run/another.sock"
        with self.assertRaises(ValueError):
            commission_foo_assessment(self.base, **self.inputs)
