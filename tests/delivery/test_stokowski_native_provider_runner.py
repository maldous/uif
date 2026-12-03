import asyncio
from copy import deepcopy
from dataclasses import dataclass, replace
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from uif.native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from uif.provider_pool import PoolRequest, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_native_provider_runner import (
    NativeStage, ProviderSnapshot, ReservedSender, install_provider_runner, provider_pool_reserver,
)


@dataclass
class Config:
    model: str = "configured"
    fallback_model: str | None = "old-fallback"
    permission_mode: str = "plan"


class ProviderRunnerTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.path = Path("/tmp/provider-fixture")
        self.hooks = SimpleNamespace(before_run=None, after_run=None)
        self.scope = "a" * 64
        self.reserve = AsyncMock()
        self.stock = AsyncMock(side_effect=self.stock_result)
        self.module = self.make_core()
        install_provider_runner(self.module, SimpleNamespace(scope=lambda issue: issue.scope),
                                self.reserve)

    async def stock_result(self, engine, cfg, hooks, prompt, workspace, issue, attempt,
                           on_event, on_pid, env):
        attempt.status = "succeeded"
        attempt.session_id = "stock-session"
        attempt.result_text = "stock result"
        return attempt

    def make_core(self):
        fixture = self

        class Core:
            def __init__(self, issue, attempt):
                self.running = {issue.id: attempt}
                self._tasks = {issue.id: asyncio.current_task()}
                self.claimed = {issue.id}
                self._slot_held = {issue.id}
                self._pending_gates = {}
                self._issue_state_runs = {issue.id: 3}
                self.pool = None
                self.records = []
                self.current = issue

            async def _publication_current_issue(self, _issue):
                return self.current

            def _save_settlement(self, _issue, record):
                self.records.append(deepcopy(record))

            def _new_settlement(self, issue, attempt, event=None):
                record = {"phase": "transition", "event": event}
                attempt.settlement_record = record
                self._save_settlement(issue, record)
                return record

            async def _run_worker(self, issue, attempt):
                result = await fixture.module.run_turn(
                    "codex", Config(), fixture.hooks, "native prompt", fixture.path, issue, attempt,
                )
                if result.status == "succeeded":
                    self._new_settlement(issue, attempt)
                return result

        return SimpleNamespace(Orchestrator=Core, run_turn=self.stock)

    def case(self, issue_id="issue", state="investigate"):
        issue = SimpleNamespace(id=issue_id, identifier="FIX-1", state="In Progress",
                                scope=self.scope)
        attempt = SimpleNamespace(
            state_name=state, attempt=0, workspace_path=str(self.path), model=None,
            started_at=None, last_event_at=None, turn_count=0, status="pending",
            session_id=None, result_text="",
        )
        return issue, attempt, self.module.Orchestrator(issue, attempt)

    def sender(self, stage, invoke, *, client="opencode", model="backend/model"):
        return ReservedSender(stage, f"{client}-route", client, model,
                              f"{stage.issue_id}-{stage.stage}-operation", invoke)

    async def test_different_healthy_senders_share_the_native_entry(self):
        leases = []

        async def choose(stage):
            leases.append(stage)
            if stage.issue_id == "first":
                return self.sender(stage, None, client="codex", model="included")

            async def external(call):
                self.assertEqual(call.prompt, "native prompt")
                self.assertEqual(call.stage.role, "author")
                self.assertEqual(call.turn.model, "backend/model")
                return ModelResult(call.turn, "external-session", "external result")

            return self.sender(stage, external)

        self.reserve.side_effect = choose

        async def worker(identifier):
            issue, attempt, runner = self.case(identifier)
            self.assertIs(await runner._run_worker(issue, attempt), attempt)
            return runner.records, attempt

        first, second = await asyncio.gather(worker("first"), worker("second"))
        self.assertEqual([leased.role for leased in leases], ["author", "author"])
        self.assertEqual(first[1].session_id, "stock-session")
        self.assertEqual(second[1].session_id, "external-session")
        self.assertEqual(second[0][-1]["provider_receipt"]["model"], "backend/model")
        self.assertEqual(second[0][-1]["provider_receipt"]["session_id"], "external-session")
        self.assertNotIn("selected_route", second[0][-1]["provider_receipt"])
        self.assertNotIn("provider_intent", second[0][-1])
        self.assertEqual(self.stock.await_args.args[1], replace(Config(), model="included",
                                                                fallback_model=None))

    async def test_all_native_roles_pass_the_actual_role(self):
        async def complete(call):
            return ModelResult(call.turn, "non-codex", "result")

        async def choose(stage):
            return self.sender(stage, complete)

        self.reserve.side_effect = choose
        for state, role in (("assess", "assess"), ("investigate", "author"),
                            ("independent-review", "review"), ("publish", "publish")):
            issue, attempt, runner = self.case(state=state)
            await runner._run_worker(issue, attempt)
            self.assertEqual(runner.records[-1]["provider_receipt"]["role"], role)
        self.stock.assert_not_awaited()

    async def test_lost_result_preserves_original_without_fallback(self):
        issue, attempt, runner = self.case()
        send = AsyncMock(side_effect=TimeoutError())

        async def choose(stage):
            return self.sender(stage, send)

        self.reserve.side_effect = choose
        with self.assertRaises(UnconfirmedTurn):
            await runner._run_worker(issue, attempt)
        self.assertEqual(runner.records[-1]["phase"], "report-unknown")
        self.assertEqual(runner.records[-1]["provider_intent"]["invocation"],
                         "issue-investigate-operation")
        self.assertNotIn("provider_receipt", runner.records[-1])
        send.assert_awaited_once()
        self.stock.assert_not_awaited()

    async def test_pool_retains_exact_original_route_on_success_and_unknown_result(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        issue_id = "00000000-0000-0000-0000-000000000003"
        pin = self.scope
        route = ProviderRoute("author-route", "opencode-zen", "opencode", "exact-free",
                              "b" * 64, "c" * 64, "d" * 64, "e" * 64,
                              workspace, project, "owner/repo", frozenset({"author", "assess"}))
        request = PoolRequest(LinearKey(workspace, project, issue_id), "owner/repo",
                              pin, pin, "operation", "ordinary-software", "author", "new",
                              (route.route_id,))
        observation = RouteAvailability(route, request, "available", 1, 3, pin, True, True, True)
        snapshot = ProviderSnapshot(request, (route,), (observation,),
                                    {route.provider: route.client}, 2, False, False)
        expected_route = {
            "route_id": "author-route", "provider": "opencode-zen", "client": "opencode",
            "model": "exact-free", "client_build_sha256": "b" * 64, "account_sha256": "c" * 64,
            "credential_epoch_sha256": "d" * 64, "adapter_route_sha256": "e" * 64,
            "workspace_id": workspace, "project_id": project, "repository": "owner/repo",
            "roles": ["assess", "author"],
        }

        for outcome in ("success", "unknown", "mismatched-account"):
            with self.subTest(outcome=outcome):
                issue, attempt, runner = self.case(issue_id)
                send = AsyncMock()

                async def complete(call):
                    self.assertEqual(runner.records[-1]["provider_intent"]["selected_route"],
                                     expected_route)
                    if outcome == "unknown":
                        raise TimeoutError
                    return ModelResult(call.turn, "session", "confirmed")

                async def reserve_route(stage, _choice):
                    supplied = (replace(route, account_sha256="f" * 64)
                                if outcome == "mismatched-account" else None)
                    return ReservedSender(stage, route.route_id, route.client, route.model,
                                          "exact-original", send, supplied)

                send.side_effect = complete
                self.reserve.side_effect = provider_pool_reserver(
                    AsyncMock(return_value=snapshot), reserve_route, AsyncMock(),
                )

                if outcome == "mismatched-account":
                    with self.assertRaisesRegex(Unavailable, "differs from selected exact route"):
                        await runner._run_worker(issue, attempt)
                    send.assert_not_awaited()
                    self.assertEqual(runner.records, [])
                    continue
                if outcome == "unknown":
                    with self.assertRaises(UnconfirmedTurn):
                        await runner._run_worker(issue, attempt)
                else:
                    await runner._run_worker(issue, attempt)

                send.assert_awaited_once()
                record = json.loads(json.dumps(runner.records[-1]))
                intent = record["provider_intent"]
                self.assertEqual(intent["invocation"], "exact-original")
                self.assertEqual(intent["selected_route"], expected_route)
                if outcome == "unknown":
                    self.assertEqual(record["phase"], "report-unknown")
                    self.assertNotIn("provider_receipt", record)
                else:
                    self.assertEqual(record["provider_receipt"], {**intent, "session_id": "session"})
        self.stock.assert_not_awaited()

    async def test_proved_pre_send_unavailability_retires_intent(self):
        issue, attempt, runner = self.case()
        send = AsyncMock(side_effect=Unavailable("transport refused before dispatch"))

        async def choose(stage):
            return self.sender(stage, send)

        self.reserve.side_effect = choose
        self.assertIs(await runner._run_worker(issue, attempt), attempt)
        self.assertEqual(runner.records[-1]["phase"], "complete")
        self.assertEqual(runner.records[-1]["provider_outcome"], "not-invoked")
        self.assertEqual(attempt.status, "failed")
        self.stock.assert_not_awaited()

    async def test_wrong_reservation_and_changed_owner_never_send(self):
        issue, attempt, runner = self.case()
        send = AsyncMock()

        async def wrong(stage):
            return self.sender(replace(stage, issue_id="another"), send)

        self.reserve.side_effect = wrong
        with self.assertRaises(Unavailable):
            await runner._run_worker(issue, attempt)

        async def moved(stage):
            runner.current = SimpleNamespace(**{**vars(issue), "state": "Done"})
            return self.sender(stage, send)

        self.reserve.side_effect = moved
        with self.assertRaises(Unavailable):
            await runner._run_worker(issue, attempt)
        self.assertEqual(runner.records, [])
        send.assert_not_awaited()
        self.stock.assert_not_awaited()

    async def test_shared_reserver_distributes_confirmed_routes_and_requires_reservation(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        pin = self.scope
        routes = (
            ProviderRoute("stock", "codex", "codex", "included", pin, pin, pin, pin,
                          workspace, project, "owner/repo", frozenset({"author"})),
            ProviderRoute("other", "opencode-zen", "opencode", "exact-free", pin,
                          "b" * 64, pin, pin, workspace, project, "owner/repo", frozenset({"author"})),
        )

        async def observe(stage):
            stage_project = (project if stage.issue_identifier == "FIX-1"
                             else "00000000-0000-0000-0000-000000000005")
            stage_routes = tuple(replace(route, project_id=stage_project) for route in routes)
            request = PoolRequest(LinearKey(workspace, stage_project, stage.issue_id), "owner/repo",
                                  pin, stage.scope_sha256, "operation", "ordinary-software",
                                  stage.role, "new", tuple(route.route_id for route in stage_routes))
            observations = tuple(RouteAvailability(route, request, "available", 1, 3, pin,
                                                    True, True, True) for route in stage_routes)
            return ProviderSnapshot(request, stage_routes, observations, {r.provider: r.client for r in routes},
                                    2, False, False)

        async def make_reservation(stage, choice):
            route = choice.route
            return ReservedSender(stage, route.route_id, route.client, route.model,
                                  "reserved-operation", AsyncMock())

        reserve_route = AsyncMock(side_effect=make_reservation)
        reserve_other_role = AsyncMock(return_value=None)
        reserve = provider_pool_reserver(observe, reserve_route, reserve_other_role)
        stage = NativeStage("00000000-0000-0000-0000-000000000003", "FIX-1", "investigate",
                            "author", 1, 0, pin, "plan", self.path)
        second_project = replace(stage, issue_id="00000000-0000-0000-0000-000000000004",
                                 issue_identifier="FIX-2")
        ordered = (stage, second_project) * 4
        self.assertEqual([(await reserve(turn)).route_id for turn in ordered],
                         ["stock", "stock", "other", "other"] * 2)
        reserve_route.side_effect = None
        reserve_route.return_value = None
        self.assertIsNone(await reserve(stage))
        publish = replace(stage, role="publish", stage="publish")
        self.assertIsNone(await reserve(publish))
        reserve_other_role.assert_awaited_once_with(publish)

    async def test_pooled_lifecycle_roles_never_fall_back_to_the_legacy_sender(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        issue = "00000000-0000-0000-0000-000000000003"
        pin = self.scope
        observe = AsyncMock()
        legacy = AsyncMock()

        async def make_reservation(stage, choice):
            return self.sender(stage, AsyncMock(), model=choice.route.model)

        reserve_route = AsyncMock(side_effect=make_reservation)
        reserve = provider_pool_reserver(
            observe, reserve_route, legacy, pooled_lifecycle_roles=("assess", "publish"),
        )
        for role in ("assess", "publish"):
            with self.subTest(role=role):
                stage = NativeStage(issue, "FIX-1", role, role, 2, 0, pin, "plan", self.path)
                route = ProviderRoute("opencode-route", "opencode-zen", "opencode", "exact-free",
                                      pin, pin, pin, pin, workspace, project, "owner/repo",
                                      frozenset({role}))
                stock = replace(route, route_id="stock", provider="codex",
                                client="codex", model="included")
                request = PoolRequest(
                    LinearKey(workspace, project, issue), "owner/repo", pin, pin, "operation",
                    "ordinary-software", role, "new", (stock.route_id, route.route_id),
                )
                denied = RouteAvailability(stock, request, "hard-quota", 1, 3, pin, True, True, False)
                available = RouteAvailability(route, request, "available", 1, 3, pin, True, True, True)
                snapshot = ProviderSnapshot(request, (stock, route), (denied, available),
                                            {"codex": "codex", "opencode-zen": "opencode"},
                                            2, False, False)
                observe.return_value = snapshot
                self.assertEqual((await reserve(stage)).route_id, route.route_id)
                reserve_route.assert_awaited_once()
                reserve_route.reset_mock()

                observe.return_value = replace(snapshot, pending_original=True)
                with self.assertRaisesRegex(UnconfirmedTurn, "requires reconciliation"):
                    await reserve(stage)
                observe.return_value = replace(snapshot, observations=(denied,))
                self.assertIsNone(await reserve(stage))
                observe.return_value = None
                self.assertIsNone(await reserve(stage))
                reserve_route.assert_not_awaited()
                legacy.assert_not_awaited()

    async def test_shared_reserver_uses_next_qualified_route_after_explicit_no_start(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        pin = self.scope
        routes = (
            ProviderRoute("first", "codex", "codex", "included", pin, pin, pin, pin,
                          workspace, project, "owner/repo", frozenset({"author"})),
            ProviderRoute("next", "opencode-zen", "opencode", "exact-free", pin,
                          "b" * 64, pin, pin, workspace, project, "owner/repo",
                          frozenset({"author"})),
        )
        stage = NativeStage("00000000-0000-0000-0000-000000000003", "FIX-1", "investigate",
                            "author", 1, 0, pin, "plan", self.path)
        request = PoolRequest(LinearKey(workspace, project, stage.issue_id), "owner/repo", pin,
                              stage.scope_sha256, "operation", "ordinary-software", "author", "new",
                              tuple(route.route_id for route in routes))
        snapshot = ProviderSnapshot(
            request, routes,
            tuple(RouteAvailability(route, request, "available", 1, 3, pin, True, True, True)
                  for route in routes),
            {route.provider: route.client for route in routes}, 2, False, False,
        )

        reserve_route = AsyncMock(side_effect=(None, ReservedSender(
            stage, "next", "opencode", "exact-free", "next-operation", AsyncMock(),
        )))
        reserve = provider_pool_reserver(AsyncMock(return_value=snapshot), reserve_route, AsyncMock())

        sender = await reserve(stage)

        self.assertEqual(sender.route_id, "next")
        self.assertEqual([call.args[1].route.route_id for call in reserve_route.await_args_list],
                         ["first", "next"])

    async def test_shared_reserver_does_not_fail_over_an_exception_or_cancellation(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        pin = self.scope
        routes = (
            ProviderRoute("first", "codex", "codex", "included", pin, pin, pin, pin,
                          workspace, project, "owner/repo", frozenset({"author"})),
            ProviderRoute("next", "opencode-zen", "opencode", "exact-free", pin,
                          "b" * 64, pin, pin, workspace, project, "owner/repo",
                          frozenset({"author"})),
        )
        stage = NativeStage("00000000-0000-0000-0000-000000000003", "FIX-1", "investigate",
                            "author", 1, 0, pin, "plan", self.path)
        request = PoolRequest(LinearKey(workspace, project, stage.issue_id), "owner/repo", pin,
                              stage.scope_sha256, "operation", "ordinary-software", "author", "new",
                              tuple(route.route_id for route in routes))
        snapshot = ProviderSnapshot(
            request, routes,
            tuple(RouteAvailability(route, request, "available", 1, 3, pin, True, True, True)
                  for route in routes),
            {route.provider: route.client for route in routes}, 2, False, False,
        )
        observe = AsyncMock(return_value=snapshot)

        denied = AsyncMock(side_effect=Unavailable("reservation effect unknown"))
        reserve = provider_pool_reserver(observe, denied, AsyncMock())
        with self.assertRaisesRegex(Unavailable, "reservation effect unknown"):
            await reserve(stage)
        self.assertEqual(denied.await_count, 1)

        cancelled = AsyncMock(side_effect=asyncio.CancelledError())
        reserve = provider_pool_reserver(observe, cancelled, AsyncMock())
        with self.assertRaises(asyncio.CancelledError):
            await reserve(stage)
        self.assertEqual(cancelled.await_count, 1)
