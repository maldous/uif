import asyncio
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, Mock

from uif.native_model_adapter import Unavailable, UnconfirmedTurn
from uif.provider_discovery import Adapter, MetadataAdapter, NormalProviderDiscovery, ProviderReadCooldown
from uif.provider_pool import PoolRequest, ProviderRoute, RouteAvailability, select_route
from uif.quota_handoff import LinearKey
from uif.stokowski_native_provider_runner import NativeStage, ReservedSender, provider_pool_reserver
from uif.stokowski_provider_observer import OwnerProviderRequest, bind_provider_observer


class NativeProviderObserverTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.key = LinearKey(*(f"00000000-0000-4000-8000-{i:012}" for i in range(1, 4)))
        self.stage = NativeStage(self.key.issue_id, "UIF-fixture", "investigate", "author",
                                 1, 0, "a" * 64, "workspace-write", Path("/unused"))
        self.time = 110
        self.route = ProviderRoute(
            "first", "openrouter", "opencode", "future/model-one:free", "1" * 64,
            "2" * 64, "3" * 64, "4" * 64, self.key.workspace_id,
            self.key.project_id, "maldous/uif", frozenset({"author"}),
        )

    def request(self, *routes, **kwargs):
        request = PoolRequest(self.key, "maldous/uif", "b" * 64, self.stage.scope_sha256,
                              "operation", "ordinary-software", "author", "new",
                              tuple(route.route_id for route in routes))
        return OwnerProviderRequest(self.stage, request, routes, False, False, **kwargs)

    def adapter(self, route, evidence=None, *, classification="available", failure=None,
                capabilities=None):
        if evidence is None:
            evidence = object()

        def project(value, request):
            if failure is not None:
                raise failure
            return RouteAvailability(route, request, classification, 105, 115,
                                     "c" * 64, True, True, True)

        return Adapter(route, AsyncMock(return_value=evidence), Mock(side_effect=project), capabilities)

    def discovery(self, *adapters, diagnostics=()):
        return NormalProviderDiscovery(adapters, clock=lambda: self.time,
                                       interval=20, timeout=8, diagnostics=diagnostics)

    async def exercise(self, discovery, action):
        async def wait_until_observed():
            while any(status == "not-observed" for _, status in discovery.status()):
                await asyncio.sleep(0)
        async def start():
            await asyncio.wait_for(wait_until_observed(), timeout=1)
            return await action()
        return await discovery.run(start)

    @staticmethod
    def selected(snapshot):
        return select_route(snapshot.request, routes=snapshot.routes,
                            observations=snapshot.observations, now=snapshot.now,
                            owner_paused=snapshot.owner_paused,
                            pending_original=snapshot.pending_original,
                            registered_clients=snapshot.registered_clients)

    async def test_reader_throttle_does_not_hold_same_client_or_same_provider_sibling(self):
        limited = self.adapter(self.route)
        limited.read.side_effect = ProviderReadCooldown(120)
        other_model = replace(self.route, route_id="healthy", model="future/model-two:free",
                              account_sha256="7" * 64)
        healthy = self.adapter(other_model)
        groq = replace(self.route, route_id="independent", provider="groq", model="future-groq")
        other = self.adapter(groq)
        discovery = self.discovery(limited, healthy, other)
        owner = AsyncMock(return_value=self.request(self.route, other_model, groq))
        observe = bind_provider_observer(discovery, owner)

        async def action():
            snapshot = await observe(self.stage)
            self.assertEqual(snapshot.registered_clients, {"openrouter": "opencode", "groq": "opencode"})
            self.assertEqual(self.selected(snapshot).route, other_model)
            limited.project.assert_not_called()
            healthy.project.assert_called_once_with(healthy.read.return_value, snapshot.request)
            other.project.assert_called_once_with(other.read.return_value, snapshot.request)
            self.assertEqual(dict(discovery.status())["first"], "reader-throttled")
            reserve_route = AsyncMock(return_value=ReservedSender(
                self.stage, other_model.route_id, other_model.client, other_model.model, "x", None))
            reserve = provider_pool_reserver(observe, reserve_route, AsyncMock())
            chosen = await reserve(self.stage)
            self.assertEqual(chosen.selected_route, other_model)

        await self.exercise(discovery, action)
        limited.read.assert_awaited_once()
        healthy.read.assert_awaited_once()
        other.read.assert_awaited_once()

    async def test_native_stage_capabilities_cannot_be_omitted_by_owner_projection(self):
        self.stage = replace(self.stage, required_capabilities=frozenset({"structured-report"}))
        capable = self.adapter(self.route, capabilities=lambda evidence, request: frozenset())
        discovery = self.discovery(capable)
        owner = AsyncMock(return_value=self.request(self.route))
        observe = bind_provider_observer(discovery, owner)

        async def action():
            snapshot = await observe(self.stage)
            self.assertEqual(snapshot.required_capabilities, self.stage.required_capabilities)
            self.assertIsNone(self.selected(snapshot).route)

        await self.exercise(discovery, action)

    async def test_enrollment_is_exact_and_changes_without_static_model_list(self):
        current = self.adapter(self.route)
        additional = replace(self.route, route_id="updated", model="future/new-version:free")
        update = self.adapter(additional)
        diagnostics = (MetadataAdapter("catalogue-only", None, Mock()),)
        discovery = self.discovery(current, update, diagnostics=diagnostics)
        request = self.request(self.route, additional)
        owner = AsyncMock()
        owner.side_effect = (replace(request, enrolled_routes=(self.route,)),
                             replace(request, enrolled_routes=(additional,)))
        observe = bind_provider_observer(discovery, owner)

        async def action():
            self.assertEqual(self.selected(await observe(self.stage)).route, self.route)
            self.assertEqual(self.selected(await observe(self.stage)).route, additional)
            self.assertEqual(owner.await_count, 2)
            current.project.assert_called_once()
            update.project.assert_called_once()
            diagnostics[0].describe.assert_not_called()

        await self.exercise(discovery, action)

    async def test_pause_unknown_original_and_changed_scope_do_not_project(self):
        adapter = self.adapter(self.route)
        discovery = self.discovery(adapter)
        request = self.request(self.route)
        owner = AsyncMock(return_value=replace(request, owner_paused=None))
        observe = bind_provider_observer(discovery, owner)

        async def action():
            self.assertEqual(self.selected(await observe(self.stage)).hold, "owner-paused-or-unknown")
            owner.return_value = replace(request, pending_original=None)
            route_reservation = AsyncMock()
            reserve = provider_pool_reserver(observe, route_reservation, AsyncMock())
            with self.assertRaises(UnconfirmedTurn):
                await reserve(self.stage)
            route_reservation.assert_not_awaited()
            owner.return_value = replace(request, request=replace(request.request, scope_sha256="f" * 64))
            with self.assertRaises(Unavailable):
                await observe(self.stage)
            adapter.project.assert_not_called()

        await self.exercise(discovery, action)

    async def test_failed_projection_conflicting_sender_and_stale_evidence_do_not_grant(self):
        first = self.adapter(self.route, failure=ValueError("bad receipt"))
        conflicting = replace(self.route, route_id="conflicting", client="another-client")
        conflict = self.adapter(conflicting)
        off_scope = replace(self.route, route_id="off-scope", repository="maldous/offmenu")
        off = self.adapter(off_scope)
        sibling = replace(self.route, route_id="working", provider="groq", model="future-groq")
        healthy = self.adapter(sibling)
        discovery = self.discovery(first, conflict, off, healthy)
        owner = AsyncMock(return_value=self.request(self.route, conflicting, off_scope, sibling))
        observe = bind_provider_observer(discovery, owner)

        async def action():
            self.assertEqual(self.selected(await observe(self.stage)).route, sibling)
            first.project.assert_not_called()
            conflict.project.assert_not_called()
            off.project.assert_not_called()
            owner.return_value = self.request(self.route, sibling)
            self.assertEqual(self.selected(await observe(self.stage)).route, sibling)
            first.project.assert_called_once()
            self.time = 115
            result = self.selected(await observe(self.stage))
            self.assertIsNone(result.route)
            self.assertIn(("working", "evidence-stale"), result.rejected)

        await self.exercise(discovery, action)

    async def test_capabilities_bind_same_evidence(self):
        proof = Mock(return_value=frozenset())
        adapter = self.adapter(self.route, capabilities=proof)
        discovery = self.discovery(adapter)
        owner = AsyncMock(return_value=self.request(self.route, required_capabilities=frozenset({"tools"})))
        observe = bind_provider_observer(discovery, owner)

        async def action():
            first = await observe(self.stage)
            self.assertEqual(first.observations, ())
            proof.assert_called_once_with(adapter.read.return_value, first.request)
            proof.return_value = frozenset({"tools"})
            self.assertEqual(self.selected(await observe(self.stage)).route, self.route)

        await self.exercise(discovery, action)

    async def test_retry_does_not_project_a_retargeted_original(self):
        replacement = replace(self.route, model="future/retargeted:free")
        adapter = self.adapter(replacement)
        discovery = self.discovery(adapter)
        state = self.request(replacement)
        binding = replace(state.request, intent="retry", original_route=self.route)
        observe = bind_provider_observer(
            discovery, AsyncMock(return_value=replace(state, request=binding)),
        )

        async def action():
            result = self.selected(await observe(self.stage))
            self.assertIsNone(result.route)
            self.assertIn(("first", "original-route-drift"), result.rejected)
            adapter.project.assert_not_called()

        await self.exercise(discovery, action)

    async def test_same_author_account_is_not_projected_for_independent_review(self):
        source_account = replace(self.route, roles=frozenset({"review"}))
        independent = replace(source_account, route_id="independent-review", account_sha256="9" * 64)
        first = self.adapter(source_account)
        second = self.adapter(independent)
        discovery = self.discovery(first, second)
        stage = replace(self.stage, stage="independent-review", role="review", permission_mode="plan")
        state = self.request(source_account, independent)
        binding = replace(state.request, role="review", author_account_sha256=source_account.account_sha256)
        observe = bind_provider_observer(
            discovery, AsyncMock(return_value=replace(state, stage=stage, request=binding)),
        )

        async def action():
            result = self.selected(await observe(stage))
            self.assertEqual(result.route, independent)
            self.assertIn(("first", "independent-review-required"), result.rejected)
            first.project.assert_not_called()
            second.project.assert_called_once()

        await self.exercise(discovery, action)

    async def test_same_scope_old_run_attempt_or_workspace_cannot_reserve(self):
        adapter = self.adapter(self.route)
        discovery = self.discovery(adapter)
        state = self.request(self.route)
        owner = AsyncMock(return_value=state)
        observe = bind_provider_observer(discovery, owner)
        reserve_route = AsyncMock()
        reserve = provider_pool_reserver(observe, reserve_route, AsyncMock())

        async def action():
            for next_stage in (
                replace(self.stage, run=self.stage.run + 1),
                replace(self.stage, attempt=self.stage.attempt + 1),
                replace(self.stage, workspace=Path("/other")),
            ):
                with self.subTest(stage=next_stage):
                    with self.assertRaisesRegex(Unavailable, "native run and attempt"):
                        await reserve(next_stage)
            adapter.project.assert_not_called()
            reserve_route.assert_not_awaited()

        await self.exercise(discovery, action)

    async def test_stopped_discovery_never_projects_cached_evidence(self):
        adapter = self.adapter(self.route)
        discovery = self.discovery(adapter)
        observe = bind_provider_observer(discovery, AsyncMock(return_value=self.request(self.route)))
        snapshot = await observe(self.stage)
        self.assertEqual(snapshot.observations, ())
        adapter.project.assert_not_called()
        adapter.read.assert_not_awaited()
