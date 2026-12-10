from dataclasses import replace
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import PoolRequest, ProviderRoute, RouteAvailability, select_route
from uif.quota_handoff import LinearKey
from uif.stokowski_dynamic_roster import QualifiedModelRoster
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_mounted_assessment_feed import mount_assessment_feeds
from uif.stokowski_native_provider_runner import NativeStage
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_provider_observer import OwnerProviderRequest


class FeedTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.time = 10
        self.key = LinearKey(*(f"00000000-0000-4000-8000-{i:012}" for i in range(1, 4)))
        self.stage = NativeStage(self.key.issue_id, "UIF-1", "assess", "assess", 1, 0, "a"*64,
                                 "plan", Path("/tmp/test/UIF-1"))
        self.worker = ProviderRoute("worker", "cloudflare", "workers-ai", "@cf/model1",
            *("a"*64,)*4, self.key.workspace_id, self.key.project_id, "owner/repo", frozenset({"assess"}))
        self.worker2 = replace(self.worker, route_id="worker2", model="@cf/model2")
        self.openai = replace(self.worker, route_id="response", provider="openai-responses-capped",
                              client="responses", model="qualified-openai")
        self.codex = replace(self.worker, route_id="static", provider="codex", client="codex", model="included")
        self.routes = (self.worker, self.worker2, self.openai)
        self.status = {
            route: {"at": 5, "until": 30, "model": route.model,
                    "credential_epoch": route.credential_epoch_sha256, "usable": True}
            for route in self.routes
        }
        for route in (self.worker, self.worker2):
            self.status[route]["policy"] = "uif.workers-free-cutoff.local-7500/1"
        self.status[self.openai].update(daily_limit_microusd=1_000_000, remaining_microusd=9000)
        self.reads = {route: AsyncMock(side_effect=lambda route=route: self.status[route])
                      for route in self.routes}
        self.reserve = AsyncMock(return_value=None)
        def adapter(route):
            def project(status, request):
                return RouteAvailability(route, request, "available", status["at"], status["until"],
                                         "e"*64, True, True, True)
            return Adapter(route, self.reads.get(route, AsyncMock()), project)
        self.clock = lambda: self.time
        self.roster = QualifiedModelRoster(clock=self.clock)
        self.discover = NormalProviderDiscovery(tuple(adapter(route) for route in (*self.routes, self.codex)),
                                                clock=self.clock, interval=30, timeout=10)
        owner = OrdinaryRouteOwner(Path("/tmp/test"), self.key.workspace_id, self.key.project_id,
                                    "owner/repo", "a"*40, (*self.routes, self.codex))
        self.release = MixedRoutingRelease(self.discover, owner, tuple((route, self.reserve) for route in self.routes))

    def mount(self):
        return mount_assessment_feeds(self.release, roster=self.roster, mounted_routes=self.routes)

    def observe(self):
        async def owner(stage, routes):
            request = PoolRequest(self.key, "owner/repo", "b"*64, stage.scope_sha256,
                                  "operation", "ordinary-software", "assess", "new",
                                  tuple(route.route_id for route in routes))
            return OwnerProviderRequest(stage, request, routes, False, False)
        return self.roster.bind_observer(owner)

    async def test_existing_owner_status_feeds_and_sender_are_reused(self):
        mounted = self.mount()
        self.assertEqual(tuple(item.route for item in mounted.discovery.adapters), (self.codex,))
        self.assertEqual(mounted.observe_owner.routes, (self.codex,))
        self.assertFalse(mounted.hosted)
        readers = mounted.discovery.diagnostics
        for reader in readers:
            self.time += 1
            result = await reader.read()
            redacted = reader.describe(result, now=self.time)
            self.assertTrue(redacted["qualified"])
            self.assertNotIn("credential_epoch", redacted)
        snapshot = await self.observe()(self.stage)
        self.assertEqual(set(snapshot.routes), set(self.routes))
        choice = select_route(snapshot.request, routes=(self.worker,), observations=snapshot.observations,
                              now=self.time, owner_paused=False, pending_original=False,
                              registered_clients=snapshot.registered_clients)
        await self.roster.reserve(self.stage, choice)
        self.reserve.assert_awaited_once()
        for read in self.reads.values():
            read.assert_awaited_once()

    async def test_unusable_credential_epoch_or_unapproved_budget_never_qualifies(self):
        readers = self.mount().discovery.diagnostics
        self.status[self.worker]["credential_epoch"] = "9"*64
        self.status[self.worker2]["usable"] = False
        self.status[self.openai]["daily_limit_microusd"] = 2_000_000
        for reader in readers:
            result = await reader.read()
            self.assertFalse(reader.describe(result, now=self.time)["qualified"])
        self.assertFalse((await self.observe()(self.stage)).routes)
        self.reserve.assert_not_called()

    async def test_one_model_expiry_does_not_hold_fresh_sibling(self):
        readers = self.mount().discovery.diagnostics
        self.status[self.worker]["until"] = 15
        for reader in readers:
            self.time += 1
            await reader.read()
        self.time = 15
        self.assertEqual(set((await self.observe()(self.stage)).routes), {self.worker2, self.openai})

    def test_unmounted_or_wrong_role_is_rejected(self):
        for route in (self.codex, replace(self.worker, roles=frozenset({"author"}))):
            with self.assertRaises(ValueError):
                mount_assessment_feeds(self.release, roster=self.roster, mounted_routes=(route,))


class DynamicOwnerTests(IsolatedAsyncioTestCase):
    setUp = FeedTests.setUp
    observe = FeedTests.observe

    async def test_new_and_removed_models_follow_authenticated_owner_set(self):
        from uif.stokowski_mounted_assessment_feed import (
            QualifiedAssessmentOwnerRow, _enrollment, mount_dynamic_assessment_owner,
        )
        self.release = replace(self.release, observe_owner=replace(
            self.release.observe_owner, routes=(self.codex,)), hosted=(), discovery=NormalProviderDiscovery(
            (self.discover.adapters[-1],), clock=self.clock, interval=30, timeout=10))
        original = QualifiedAssessmentOwnerRow(self.discover.adapters[0], self.status[self.worker], self.reserve)
        second_sender = AsyncMock(return_value=None)
        second = QualifiedAssessmentOwnerRow(self.discover.adapters[1], self.status[self.worker2], second_sender)
        owner = AsyncMock(side_effect=[(original,), (original, second), (second,), ()])
        mounted = mount_dynamic_assessment_owner(self.release, roster=self.roster,
                                                enrollment=_enrollment(self.worker), read_qualified=owner)
        reader = mounted.discovery.diagnostics[-1]
        for expected in ((self.worker,), (self.worker, self.worker2), (self.worker2,), ()):
            self.time += 1
            await reader.read()
            self.assertEqual(set((await self.observe()(self.stage)).routes), set(expected))
            if expected == (self.worker2,):
                snapshot = await self.observe()(self.stage)
                choice = select_route(snapshot.request, routes=snapshot.routes,
                                      observations=snapshot.observations, now=self.time,
                                      owner_paused=False, pending_original=False,
                                      registered_clients=snapshot.registered_clients)
                await self.roster.reserve(self.stage, choice)
        self.reserve.assert_not_called()
        second_sender.assert_awaited_once()
        for read in self.reads.values():
            read.assert_not_awaited()

    async def test_wrong_epoch_or_budget_cannot_extend_current_responses(self):
        from uif.stokowski_mounted_assessment_feed import (
            QualifiedAssessmentOwnerRow, _enrollment, mount_dynamic_assessment_owner,
        )
        adapter = self.discover.adapters[2]
        original = QualifiedAssessmentOwnerRow(adapter, self.status[self.openai], self.reserve)
        wrong_epoch = replace(original, status={**original.status, "credential_epoch": "z" * 64})
        wrong_budget = replace(original, status={**original.status, "daily_limit_microusd": 2_000_000})
        owner = AsyncMock(side_effect=[(original,), (wrong_epoch,), (wrong_budget,)])
        mounted = mount_dynamic_assessment_owner(self.release, roster=self.roster,
                                                enrollment=_enrollment(self.openai), read_qualified=owner)
        reader = mounted.discovery.diagnostics[-1]
        self.assertEqual(await reader.read(), {"qualified_models": 1})
        self.time += 1
        self.assertIsNone(await reader.read())
        self.time += 1
        self.assertIsNone(await reader.read())
        self.time = 30
        self.assertFalse((await self.observe()(self.stage)).routes)
        self.reserve.assert_not_called()
