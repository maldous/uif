from dataclasses import replace
from types import SimpleNamespace as Row
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif import stokowski_foo_openrouter_author_site as site
from uif.provider_discovery import NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment, QualifiedModelRoster
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer


class OpenRouterAuthorSiteTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 100
        clock = lambda: self.now
        self.roster = QualifiedModelRoster(clock=clock)
        self.enrollment = ProviderEnrollment(
            "openrouter", "opencode", "a"*64, "b"*64, site.KEY_SHA256,
            "ws", "project", "maldous/uif", frozenset({"author"}))
        self.base = MixedRoutingRelease(
            NormalProviderDiscovery((), clock=clock, interval=30, timeout=5),
            Row(workspace_id="ws", project_id="project", repository="maldous/uif"),
            model_roster=self.roster)
        self.read_owner = AsyncMock()
        self.resolve_owner = AsyncMock()
        self.sender = site.FooOpenRouterAuthorSender(
            self.enrollment, self.read_owner, self.resolve_owner, Mock())

    def row(self, model, upstream, *, role="author"):
        route = ProviderRoute(upstream, "openrouter", "opencode", model, "a"*64, "b"*64,
                              site.KEY_SHA256, "c"*64, "ws", "project", "maldous/uif",
                              frozenset({role}))
        offer = ExactOpenRouterOffer(model, model.removesuffix(":free"), upstream, upstream,
                                     "endpoint", role, "d"*64, 99, 160)
        status = dict(model=model, canonical=offer.canonical, upstream=upstream,
                      provider_slug=upstream, endpoint_id="endpoint", role=role, catalogue_sha256="d"*64,
                      route_sha256="c"*64, account_sha256="b"*64, credential_epoch_sha256=site.KEY_SHA256,
                      zero_cap=True, same_key=True, remaining=1, observed_at=99, expires_at=160)
        return route, offer, status

    async def test_all_exact_qualified_models_retained_and_withdrawn_through_one_feed(self):
        mounted = site.mount_foo_openrouter_author(self.base, self.sender, read_catalogue=lambda: {})
        self.assertIs(mounted.model_roster, self.roster)
        self.assertIs(mounted.authorize_dynamic_routes, self.base.authorize_dynamic_routes)
        self.assertIsNone(self.base.ordinary_author_resolver)
        first = self.row("example/model-a:free", "upstream-a")
        second = self.row("example/model-b:free", "upstream-b")
        unknown = self.row("example/not-seen:free", "upstream-c")
        unsafe = self.row("example/paid:free", "upstream-d")
        unsafe[2]["zero_cap"] = False
        self.read_owner.return_value = (first, second, unknown, unsafe)
        reader = mounted.discovery.diagnostics[-1].read
        with patch.object(site, "exact_openrouter_offers", return_value=(first[1], second[1], unsafe[1])):
            self.assertEqual(await reader(), {"qualified_models": 2})
        routes = self.roster._current()
        self.assertEqual(set(routes), {"upstream-a", "upstream-b"})
        source, current = routes["upstream-a"]
        self.assertIsNone(source.project(current.evidence, Row(role="assess")))
        self.assertEqual(source.project(current.evidence, Row(role="author")).openrouter_offer, first[1])
        self.resolve_owner.assert_not_awaited()
        await mounted.ordinary_author_resolver(object(), first[0], first[1])
        self.resolve_owner.assert_awaited_once()
        self.now += 1
        with patch.object(site, "exact_openrouter_offers", return_value=()):
            self.assertEqual(await reader(), {"qualified_models": 0})
        self.assertEqual(self.roster._current(), {})

    async def test_cannot_reuse_assess_owner_or_misbound_evidence(self):
        assess = replace(self.sender, enrollment=replace(self.enrollment, roles=frozenset({"assess"})))
        with self.assertRaises(ValueError):
            site.mount_foo_openrouter_author(self.base, assess, read_catalogue=lambda: {})
        route, offer, status = self.row("example/model-a:free", "upstream-a")
        for forged in ({"same_key": False}, {"account_sha256": "9"*64}, {"route_sha256": "9"*64},
                       {"catalogue_sha256": "9"*64}, {"expires_at": 195}, {"remaining": 0}):
            self.assertFalse(site._valid_evidence(self.enrollment, route, offer, dict(status, **forged), 100))

    def test_combined_site_starts_neither_owner_and_keeps_one_terminal_dispatch(self):
        from unittest.mock import sentinel
        selected = self.row("example/model-a:free", "upstream-a")[0]
        self.sender.resolve_terminal_route.return_value = selected
        stock_prepare, stock_resolve = Mock(return_value=sentinel.stock_base), Mock(return_value=sentinel.stock_route)
        stock_args = (stock_prepare, stock_resolve)
        with patch.object(site, "build_enrolled_foo_author_ports") as native, \
             patch.object(site, "stock_author_release_ports", return_value=stock_args), \
             patch.object(site, "mount_foo_openrouter_author") as mount:
            self.assertIs(site.build_enrolled_foo_openrouter_author_ports(
                composition=object(), installation_sha256="a"*64, release_sha256="b"*64,
                read_control_decision=Mock(), observe_workspace=Mock(), sender=self.sender, stock_sender=object(),
            ), native.return_value)
            kwargs = native.call_args.kwargs
            self.assertIs(kwargs["resolve_terminal_route"](object(), {"client": "opencode"}), selected)
            self.assertIs(kwargs["resolve_terminal_route"](object(), {"client": "codex"}), sentinel.stock_route)
            self.assertIsNone(kwargs["resolve_terminal_route"](object(), {"client": "other"}))
            stock_prepare.assert_not_called()
            mount.assert_not_called()

    def test_shared_author_ports_use_existing_catalogue_and_exact_owner(self):
        from uif.stokowski_foo_author_roster_site import FooAuthorSenderPorts

        selected = self.row("example/model-a:free", "upstream-a")[0]
        snapshot = Mock(return_value={"existing": "snapshot"})
        base = replace(self.base, openrouter_catalogue=Row(_snapshot=snapshot))
        ports = site.openrouter_author_roster_ports(self.sender)
        self.assertIs(type(ports), FooAuthorSenderPorts)
        self.assertIs(ports.enrollment, self.enrollment)
        self.read_owner.assert_not_awaited()
        with patch.object(site, "mount_foo_openrouter_author") as mount:
            self.assertIs(ports.prepare_release(base, object()), mount.return_value)
            self.assertEqual(mount.call_args.kwargs["read_catalogue"](), {"existing": "snapshot"})
            snapshot.assert_called_once_with(self.now)
        self.sender.resolve_terminal_route.return_value = selected
        self.assertIs(ports.read_terminal_route(object(), {}), selected)
        self.sender.resolve_terminal_route.return_value = replace(selected, account_sha256="f"*64)
        self.assertIsNone(ports.read_terminal_route(object(), {}))
        self.read_owner.assert_not_awaited()
        self.resolve_owner.assert_not_awaited()
