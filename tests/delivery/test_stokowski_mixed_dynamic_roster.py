from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.provider_discovery import NormalProviderDiscovery
from uif.provider_pool import ProviderRoute, RouteAvailability, select_route
from uif.stokowski_dynamic_roster import (
    EnrolledModelSource, ProviderEnrollment, QualifiedModel, QualifiedModelRoster,
)
from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from uif.stokowski_native_provider_runner import NativeRunner, NativeStage, provider_pool_reserver
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


class MixedDynamicTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path("/var/lib/uif/test-workspaces")
        self.workspace, self.project, self.issue = tuple(
            f"00000000-0000-4000-8000-{n:012}" for n in range(1, 4))
        self.stage = NativeStage(self.issue, "UIF-1", "assess", "assess", 1, 0, "c"*64,
                                 "plan", self.root / "UIF-1")
        self.owner = OrdinaryRouteOwner(self.root, self.workspace, self.project,
                                        "owner/repo", "a"*40, ())
        self.discovery = NormalProviderDiscovery((), clock=lambda: 10, interval=15, timeout=5)
        self.roster = QualifiedModelRoster(clock=self.discovery.clock)
        base = ProviderEnrollment("groq", "opencode", "a"*64, "a"*64, "a"*64,
                                  self.workspace, self.project, "owner/repo", frozenset({"assess"}))
        self.reserve = AsyncMock(return_value=None)
        self.accept = self.roster.bind_source(EnrolledModelSource(
            base,
            lambda route, request: RouteAvailability(route, request, "available", 5, 25,
                                                     "a"*64, True, True, True),
            None, self.reserve,
        ))
        self.route = ProviderRoute("fresh", "groq", "opencode", "new-model", *("a"*64,)*4,
                                   self.workspace, self.project, "owner/repo", frozenset({"assess"}))
        self.admit = AsyncMock(side_effect=lambda _, stage, routes: routes)
        self.release = MixedRoutingRelease(self.discovery, self.owner,
            model_roster=self.roster, authorize_dynamic_routes=self.admit)
        self.pub = SimpleNamespace(_open_scoped_directory=Mock(side_effect=FileNotFoundError))

    async def test_mixed_runtime_passes_fresh_route_through_existing_owner_and_selector(self):
        with patch("uif.stokowski_dynamic_roster.install_provider_roster") as dynamic, patch(
            "uif.stokowski_mixed_routing.install_provider_roster"
        ) as fixed:
            bind_mixed_routing(self.release)(object(), self.pub)
        dynamic.assert_called_once()
        fixed.assert_not_called()
        _, _, _, observer, reserve, configured = dynamic.call_args.args
        self.assertIsNone(await observer(self.stage))  # No dynamic-owned legacy fallback.
        self.accept((QualifiedModel(self.route, self.route),), observed_at=5, expires_at=25)
        snapshot = await observer(self.stage)
        self.assertEqual(snapshot.routes, (self.route,))
        check = select_route(snapshot.request, routes=snapshot.routes,
                             observations=snapshot.observations, now=snapshot.now,
                             owner_paused=False, pending_original=False,
                             registered_clients=snapshot.registered_clients)
        self.assertEqual(check.route, self.route)
        await provider_pool_reserver(observer, reserve, configured, pooled_lifecycle_roles=("assess",))(
            self.stage)
        self.reserve.assert_awaited_once()
        self.admit.side_effect = None
        self.admit.return_value = (replace(self.route, account_sha256="f"*64),)
        self.assertIsNone(await observer(self.stage))  # Mounted owner cannot expand the qualified set.
        self.assertIs(await observer(replace(self.stage, role="publish")), NativeRunner.CONFIGURED)

    def test_dynamic_option_must_be_paired_and_default_install_stays_fixed(self):
        with self.assertRaises(ValueError):
            bind_mixed_routing(replace(self.release, authorize_dynamic_routes=None))
        with patch("uif.stokowski_mixed_routing.install_provider_roster") as fixed:
            bind_mixed_routing(MixedRoutingRelease(self.discovery, self.owner))(object(), self.pub)
        fixed.assert_called_once()
