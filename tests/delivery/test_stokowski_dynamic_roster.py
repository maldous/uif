from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

from uif.native_model_adapter import Unavailable
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import PoolRequest, ProviderRoute, RouteAvailability, select_route
from uif.quota_handoff import LinearKey
from uif.stokowski_dynamic_roster import EnrolledModelSource, ProviderEnrollment, QualifiedModel, QualifiedModelRoster
from uif.stokowski_native_provider_runner import NativeStage, ReservedSender, provider_pool_reserver
from uif.stokowski_provider_observer import OwnerProviderRequest


class DynamicRosterTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.time = 110
        self.key = LinearKey(*(f"00000000-0000-4000-8000-{i:012}" for i in range(1, 4)))
        self.stage = NativeStage(self.key.issue_id, "UIF-fixture", "investigate", "author",
                                 1, 0, "a" * 64, "workspace-write", Path("/unused"))
        self.route = ProviderRoute("model-1", "groq", "opencode", "generation-1",
                                   "1"*64, "2"*64, "3"*64, "4"*64, self.key.workspace_id,
                                   self.key.project_id, "maldous/uif", frozenset({"author"}))
        self.roster = QualifiedModelRoster(clock=lambda: self.time)
        self.accept, self.sender = self.bind(self.route)
        self.owner = AsyncMock(side_effect=self.owner_request)
        self.observe = self.roster.bind_observer(self.owner)

    def bind(self, route, join_refresh=None):
        enrolled = ProviderEnrollment(route.provider, route.client, route.client_build_sha256,
                                       route.account_sha256, route.credential_epoch_sha256,
                                       route.workspace_id, route.project_id, route.repository, route.roles)
        def project(evidence, request):
            current, paid, receipt, _ = evidence
            return RouteAvailability(current, request, "available", 105, 125,
                                     receipt, not paid, not paid, True)

        async def send(stage, choice, review):
            route = choice.route
            return ReservedSender(stage, route.route_id, route.client, route.model,
                                  choice.observation.request.operation_id, None)
        sender = AsyncMock(side_effect=send)
        return self.roster.bind_source(EnrolledModelSource(
            enrolled, project, lambda evidence, _: evidence[3], sender, join_refresh)), sender

    @staticmethod
    def row(route, *, paid=False, receipt="b"*64, capabilities=frozenset({"tools"})):
        return QualifiedModel(route, (route, paid, receipt, capabilities))

    def owner_request(self, stage, routes, *, paused=False, pending=False, original=None):
        request = PoolRequest(self.key, "maldous/uif", "c"*64, stage.scope_sha256,
                              "operation", "ordinary-software", stage.role,
                              "new" if original is None else "continuation",
                              tuple(route.route_id for route in routes) if original is None
                              else (original.route_id,), original_route=original)
        return OwnerProviderRequest(stage, request, routes, paused, pending, frozenset({"tools"}))

    @staticmethod
    def select(snapshot):
        return select_route(snapshot.request, routes=snapshot.routes,
                            observations=snapshot.observations, now=snapshot.now,
                            owner_paused=snapshot.owner_paused,
                            pending_original=snapshot.pending_original,
                            registered_clients=snapshot.registered_clients)

    async def test_exact_prepared_reserver_reaches_native_install_with_rollback(self):
        response = replace(self.route, provider="openai-responses", client="responses")
        self.bind(response)
        enrolled = self.roster.enrolled_sources()[-1].enrollment
        quote = AsyncMock()
        with self.assertRaises(RuntimeError), self.roster.prepare_enrollment():
            self.roster.bind_prepared_author_reserver(enrolled, quote)
            raise RuntimeError("installation aborted")
        self.assertIsNone(self.roster._prepared_author)
        self.roster.bind_prepared_author_reserver(enrolled, quote)
        source = NormalProviderDiscovery((), clock=self.roster.clock, interval=10, timeout=2)
        with patch("uif.stokowski_dynamic_roster.install_provider_roster") as native:
            self.roster.install(object(), object(), source, self.owner, self.sender, self.sender)
        selected = native.call_args.kwargs["reserve_prepared_author"]
        quote.assert_not_awaited()
        quote.return_value = ReservedSender(self.stage, self.route.route_id, self.route.client,
                                           self.route.model, "operation", None, selected_route=self.route)
        with self.assertRaisesRegex(Unavailable, "differs from its exact enrollment"):
            await selected(self.stage, "final prompt", None, None)
        quote.return_value = NotImplemented
        self.assertIs(await selected(self.stage, "final prompt", None, None), NotImplemented)

    async def test_prepared_quote_proves_capability_separately_from_funding(self):
        responses = replace(self.route, route_id="responses", provider="openai-responses", client="responses")
        accept, _ = self.bind(responses)
        accept((self.row(responses),), observed_at=105, expires_at=125)
        snapshot = await self.observe(self.stage)
        self.assertEqual(snapshot.prequote_capable, frozenset({responses}))
        self.assertEqual(snapshot.observations, ())
        self.owner.side_effect = lambda stage, routes: replace(
            self.owner_request(stage, routes), required_capabilities=frozenset({"general-work"}))
        snapshot = await self.observe(self.stage)
        self.assertIn(responses, snapshot.routes)
        self.assertNotIn(responses, snapshot.prequote_capable)

    async def test_prepared_fallback_uses_original_filtered_snapshot_and_current_source(self):
        response = replace(self.route, route_id="responses", provider="openai-responses", client="responses")
        self.bind(response)
        self.roster.bind_prepared_author_reserver(
            self.roster.enrolled_sources()[-1].enrollment, AsyncMock(),
        )
        self.accept((self.row(self.route),), observed_at=105, expires_at=125)
        snapshot = await self.observe(self.stage)
        self.sender.side_effect = None
        self.sender.return_value = ReservedSender(
            self.stage, self.route.route_id, self.route.client, self.route.model,
            snapshot.request.operation_id, AsyncMock(),
        )
        source = NormalProviderDiscovery((), clock=self.roster.clock, interval=10, timeout=2)
        with patch("uif.stokowski_dynamic_roster.install_provider_roster") as native:
            self.roster.install(object(), object(), source, self.owner, self.sender, self.sender)
        fallback = native.call_args.kwargs["reserve_prepared_fallback"]
        selected = await fallback(self.stage, snapshot)
        self.assertEqual(selected.selected_route, self.route)
        self.assertEqual(selected.invocation, snapshot.request.operation_id)
        self.owner.assert_awaited_once()
        self.sender.assert_awaited_once()
        # Availability/funding is unchanged, but the model lost the tools
        # needed by this prepared operation before the fallback reservation.
        self.accept((self.row(self.route, capabilities=frozenset()),),
                    observed_at=107, expires_at=125)
        self.assertIsNone(await fallback(self.stage, snapshot))
        self.sender.assert_awaited_once()
        self.accept((), observed_at=108, expires_at=125)
        self.assertIsNone(await fallback(self.stage, snapshot))
        self.sender.assert_awaited_once()

    async def test_installed_runtime_rechecks_capability_on_equal_dynamic_availability(self):
        source = NormalProviderDiscovery((), clock=self.roster.clock, interval=10, timeout=2)
        with patch("uif.stokowski_dynamic_roster.install_provider_roster") as native:
            self.roster.install(object(), object(), source, self.owner, self.sender, self.sender)
        _, _, _, observe, reserve, _ = native.call_args.args
        for role in ("author", "assess"):
            with self.subTest(role=role):
                # Same funding, model, and route on both reads; only
                # re-projecting capabilities disqualifies the refreshed row.
                route = replace(self.route, route_id=role, roles=frozenset({role}))
                stage = replace(self.stage, role=role)
                accept, sender = self.accept, self.sender
                if role == "assess":
                    accept, sender = self.bind(route)
                accept((self.row(route),), observed_at=105, expires_at=125)
                snapshot = await observe(stage)
                choice = self.select(snapshot)
                self.assertEqual(choice.route, route)
                self.assertEqual(snapshot.required_capabilities, frozenset({"tools"}))
                accept((self.row(route, capabilities=frozenset()),), observed_at=106, expires_at=125)
                self.assertIsNone(await reserve(stage, choice))
                sender.assert_not_called()
                accept((self.row(route),), observed_at=107, expires_at=125)
                self.assertIsNotNone(await reserve(stage, choice))
                sender.assert_awaited_once()

    async def test_new_qualified_model_replaces_old_without_rebuild(self):
        self.accept((self.row(self.route),), observed_at=105, expires_at=125)
        stale_choice = self.select(await self.observe(self.stage))
        self.assertEqual(stale_choice.route, self.route)
        fresh = replace(self.route, route_id="model-2", model="generation-2")
        self.accept((self.row(fresh),), observed_at=108, expires_at=125)
        self.assertIsNone(await self.roster.reserve(self.stage, stale_choice))
        dispatch = provider_pool_reserver(self.observe, self.roster.reserve, AsyncMock())
        selected = await dispatch(self.stage)
        self.assertEqual(selected.selected_route, fresh)
        self.sender.assert_awaited_once()

    async def test_disappeared_original_cannot_switch_to_new_model(self):
        self.accept((self.row(self.route),), observed_at=105, expires_at=125)
        self.owner.side_effect = lambda stage, routes: self.owner_request(stage, routes, original=self.route)
        fresh = replace(self.route, route_id="model-2", model="generation-2")
        self.accept((self.row(fresh),), observed_at=108, expires_at=125)
        self.assertIsNone(self.select(await self.observe(self.stage)).route)
        self.sender.assert_not_called()

    async def test_sources_withdraw_independently_and_expire(self):
        independent = replace(self.route, route_id="codex-author", provider="codex", client="codex")
        accept, _ = self.bind(independent)
        accept((self.row(independent),), observed_at=105, expires_at=120)
        self.accept((self.row(self.route),), observed_at=105, expires_at=115)
        self.assertEqual(set((await self.observe(self.stage)).routes), {self.route, independent})
        self.accept((), observed_at=108, expires_at=115)
        self.assertEqual((await self.observe(self.stage)).routes, (independent,))
        self.time = 120
        self.assertEqual((await self.observe(self.stage)).routes, ())

    async def test_current_empty_author_snapshot_never_joins_a_reader(self):
        route = replace(self.route, route_id="empty-author", provider="empty-provider",
                        client="empty-client")
        joined = AsyncMock(return_value=True)
        accept, _ = self.bind(route, join_refresh=joined)
        accept((), observed_at=105, expires_at=125)
        await self.observe(self.stage)
        joined.assert_not_awaited()

    async def test_raw_unbound_paid_and_foreign_rows_cannot_reserve(self):
        for row in (self.route, self.row(replace(self.route, credential_epoch_sha256="5"*64)),
                    self.row(replace(self.route, roles=frozenset({"review"})))):
            with self.assertRaises(ValueError):
                self.accept((row,), observed_at=105, expires_at=125)
        self.accept((self.row(self.route, paid=True),), observed_at=105, expires_at=125)
        self.assertIsNone(self.select(await self.observe(self.stage)).route)
        self.sender.assert_not_called()

    async def test_pending_and_paused_owner_cannot_dispatch(self):
        self.accept((self.row(self.route),), observed_at=105, expires_at=125)
        for kwargs in ({"paused": True}, {"pending": True}):
            self.owner.side_effect = lambda stage, routes: self.owner_request(stage, routes, **kwargs)
            self.assertIsNone(self.select(await self.observe(self.stage)).route)
        self.sender.assert_not_called()

    async def test_bad_update_is_atomic_and_new_observation_invalidates_stale_selection(self):
        self.accept((self.row(self.route),), observed_at=105, expires_at=125)
        stale = self.select(await self.observe(self.stage))
        self.assertEqual(stale.route, self.route)
        with self.assertRaises(ValueError):
            self.accept((self.row(self.route), self.row(self.route)), observed_at=108, expires_at=125)
        self.assertEqual(self.select(await self.observe(self.stage)), stale)
        self.accept((self.row(self.route, receipt="d"*64),), observed_at=108, expires_at=125)
        self.assertIsNone(await self.roster.reserve(self.stage, stale))
        self.sender.assert_not_called()

    async def test_owner_sender_override_does_not_bypass_funding_or_fall_back(self):
        self.accept((self.row(self.route),), observed_at=105, expires_at=125)
        choice = self.select(await self.observe(self.stage))
        confirmed_owner = AsyncMock(return_value=None)
        resolver = lambda stage, route: confirmed_owner
        self.assertIsNone(await self.roster.reserve(self.stage, choice, resolve_sender=resolver))
        confirmed_owner.assert_awaited_once_with(self.stage, choice, None)
        self.sender.assert_not_called()
        self.accept((self.row(self.route, paid=True),), observed_at=108, expires_at=125)
        self.assertIsNone(await self.roster.reserve(self.stage, choice, resolve_sender=resolver))
        confirmed_owner.assert_awaited_once()
        self.sender.assert_not_called()

    async def test_runtime_install_preserves_fixed_identity_and_native_entrypoint(self):
        static = replace(self.route, route_id="stable", model="fixed")
        # A dynamic source may never replace a route already installed at startup.
        impostor = replace(static, model="different-model")
        fresh = replace(self.route, route_id="fresh", model="new-generation")
        self.accept((self.row(impostor), self.row(fresh)), observed_at=105, expires_at=125)
        evidence = object()
        adapter = Adapter(static, AsyncMock(return_value=evidence), lambda ev, request:
                          RouteAvailability(static, request, "available", 105, 125,
                                            "b"*64, True, True, True), lambda *_: frozenset({"tools"}))
        discovery = NormalProviderDiscovery((adapter,), clock=self.roster.clock, interval=20, timeout=10)
        fixed_sender = AsyncMock()
        with patch("uif.stokowski_dynamic_roster.install_provider_roster") as install:
            self.roster.install(object(), object(), discovery, self.owner, fixed_sender, AsyncMock())
        _, _, installed, observe, reserve, _ = install.call_args.args
        self.assertIs(installed, discovery)

        async def run():
            import asyncio
            while discovery.observed("stable") is None:
                await asyncio.sleep(0)
            snapshot = await observe(self.stage)
            self.assertEqual(set(snapshot.routes), {static, fresh})
            authority = snapshot.request
            for route, sender in ((static, fixed_sender), (fresh, self.sender)):
                choice = select_route(authority, routes=(route,), observations=snapshot.observations,
                                      now=self.time, owner_paused=False, pending_original=False,
                                      registered_clients={"groq": "opencode"})
                self.assertEqual(choice.route, route)
                await reserve(self.stage, choice)
                sender.assert_awaited_once()

            fixed_choice = select_route(authority, routes=(static,), observations=snapshot.observations,
                                        now=self.time, owner_paused=False, pending_original=False,
                                        registered_clients={"groq": "opencode"})
            # Live implementations may atomically replace .adapters on a
            # qualified catalogue event. A removed fixed reservation isn't
            # rerouted, and new catalogue adapters are visible immediately.
            new_route = replace(static, route_id="new-fixed", model="new-fixed-generation")
            new_adapter = replace(adapter, route=new_route, project=lambda ev, request:
                                  RouteAvailability(new_route, request, "available", 105, 125,
                                                    "b"*64, True, True, True))
            discovery.adapters = (new_adapter,)
            self.assertIsNone(await reserve(self.stage, fixed_choice))
            self.assertEqual(set((await observe(self.stage)).routes), {new_route, fresh})
            fixed_sender.assert_awaited_once()

        await discovery.run(run)
