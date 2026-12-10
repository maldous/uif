from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
import time
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from uif.handoff_store import digest
from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute, _StockRPC
from uif.stokowski_native_provider_runner import ModelCall, NativeStage, provider_pool_reserver
from uif.stokowski_provider_observer import OwnerProviderRequest, observe_provider_request
from uif.stokowski_native_stock_assessment import (
    bind_stock_native_assessment, reserve_stock_native_assessment,
    stock_native_assessment_adapter,
)
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


class StockNativeAssessmentTests(IsolatedAsyncioTestCase):
    model = "gpt-6.2-sol"
    workspace_id = "00000000-0000-4000-8000-000000000001"
    project_id = "00000000-0000-4000-8000-000000000002"
    issue_id = "00000000-0000-4000-8000-000000000003"
    thread = "11111111-1111-4111-8111-111111111111"

    async def asyncSetUp(self):
        self.source = "a" * 40
        self.stage = NativeStage(self.issue_id, "UIF-1", "assess", "assess", 3, 2,
                                 "f" * 64, "plan", __import__("pathlib").Path("/work/UIF-1"))
        self.route = ProviderRoute("stock-assess", "codex", "codex", self.model, "a" * 64,
                                   digest("fixture-subscription"), "c" * 64, "d" * 64,
                                   self.workspace_id, self.project_id, "maldous/uif", frozenset({"assess"}))
        self.owner = OrdinaryRouteOwner(__import__("pathlib").Path("/work"), self.workspace_id,
                                        self.project_id, "maldous/uif", self.source, (self.route,))
        stock = object.__new__(StockCodexBinding)
        stock.route = StockCodexRoute(self.model, "fixture-user", "pro")
        stock.socket_path = "/run/fixture.sock"
        stock._connection_error = ConnectionError
        stock._cooldown_until = None
        stock._busy = False
        stock._dispatch_reservation = None

        @asynccontextmanager
        async def connect(*_args, **_kwargs):
            yield SimpleNamespace(
                transport=SimpleNamespace(get_extra_info=lambda _: object()), send=AsyncMock(),
            )

        stock._connect = connect
        self.epoch = lambda: self.route.credential_epoch_sha256
        self.port = bind_stock_native_assessment(
            self.owner, route=self.route, stock=stock, owner_pid=lambda: 1234,
            credential_epoch=self.epoch, assert_isolated=AsyncMock(return_value=True),
            binary_matches=lambda *_: True,
            limit_id="codex", max_turn_seconds=20,
        )
        self.turn = TurnKey(self.issue_id, "assess", 3, 2, "e" * 32, "codex", self.model)
        self.current = AsyncMock()
        self.call = ModelCall(self.turn, self.stage, "synthetic", None, None, self.current)
        self.request = PoolRequest(
            LinearKey(self.workspace_id, self.project_id, self.issue_id), "maldous/uif",
            sha256(self.source.encode()).hexdigest(), self.stage.scope_sha256, self.turn.invocation,
            "ordinary-software", "assess", "new", (self.route.route_id,),
        )
        self.choice = PoolSelection(self.route, RouteAvailability(
            self.route, self.request, "available", 10, 70, "b" * 64, True, True, True,
        ), None)
        self.user = {"account": {"type": "chatgpt", "planType": "pro"}, "userId": "fixture-user"}
        self.quota = {"accountId": "fixture-subscription", "ordinaryUsageAllowed": True,
                      "rateLimitsByLimitId": {"codex": {"limitId": "codex", "spendControlReached": False,
                      "secondary": None, "primary": {"usedPercent": 25, "windowDurationMins": 300,
                      "resetsAt": int(time.time()) + 600}}}}
        self.thread_result = {
            "modelProvider": "openai", "model": self.model, "serviceTier": "default",
            "approvalPolicy": "never", "cwd": str(self.stage.workspace),
            "thread": {"id": self.thread, "ephemeral": True, "modelProvider": "openai"},
            "sandbox": {"type": "readOnly", "networkAccess": False},
        }
        self.enterContext(patch("uif.stokowski_native_stock_assessment._assessment_peer", return_value=1234))

    def protocol(self, *, wrong_profile=False, final_user=None):
        async def request(name, params):
            if name == "initialize":
                return {}
            if name == "thread/start":
                self.assertEqual(params["sandbox"], "read-only")
                self.assertFalse(params["config"]["agents.enabled"])
                thread = {**self.thread_result, "sandbox": dict(self.thread_result["sandbox"])}
                if wrong_profile:
                    thread["sandbox"]["networkAccess"] = True
                return thread
            if name == "turn/start":
                return {"turn": {"id": "turn-1"}}
            if name == "account/read":
                sent = any(row.args[0] == "turn/start" for row in self.rpc.await_args_list)
                return final_user if sent and final_user is not None else self.user
            self.assertEqual(name, "account/rateLimits/read")
            return self.quota

        self.rpc = AsyncMock(side_effect=request)
        terminal = {"method": "turn/completed", "params": {"threadId": self.thread, "turn": {
            "id": "turn-1", "status": "completed", "error": None, "itemsView": "summary",
            "items": [{"type": "agentMessage", "phase": "final_answer", "text": "Assessment"}],
        }}}
        return patch.object(_StockRPC, "request", self.rpc), patch.object(_StockRPC, "receive", AsyncMock(side_effect=[terminal]))

    def sends(self):
        return [row for row in self.rpc.await_args_list if row.args[0] == "turn/start"]

    async def test_assessment_accepts_exact_readonly_profile_and_source(self):
        sender = await reserve_stock_native_assessment(self.stage, self.choice, self.port)
        request, receive = self.protocol()
        with request, receive:
            result = await sender.invoke(self.call)
        self.assertEqual(result.text, "Assessment")
        self.assertEqual(result.session_id, self.thread)
        self.assertEqual(len(self.sends()), 1)

    async def test_managed_baseline_observes_and_reserves_but_extra_capability_requires_proof(self):
        adapter = stock_native_assessment_adapter(self.port)
        request, receive = self.protocol()
        with request, receive:
            evidence = await adapter.read()
        self.assertIsNotNone(evidence)
        stage = replace(self.stage, managed=True)

        async def observe(current):
            owner = OwnerProviderRequest(current, self.request, (self.route,), False, False)
            return observe_provider_request(current, owner, (adapter,), lambda _: evidence, time.time)

        async def reserve_route(current, choice):
            return await reserve_stock_native_assessment(current, choice, self.port)
        reserve = AsyncMock(side_effect=reserve_route)
        pool = provider_pool_reserver(observe, reserve, AsyncMock(), pooled_lifecycle_roles=("assess",))
        self.assertIsNotNone(await pool(stage))
        self.assertIsNone(await pool(replace(stage, required_capabilities=frozenset({"tool-calls"}))))
        self.assertEqual(reserve.await_count, 1)
        self.assertEqual(self.sends(), [])

    async def test_wrong_profile_refuses_before_send(self):
        sender = await reserve_stock_native_assessment(self.stage, self.choice, self.port)
        request, receive = self.protocol(wrong_profile=True)
        with request, receive, self.assertRaises(Unavailable):
            await sender.invoke(self.call)
        self.assertEqual(self.sends(), [])

    async def test_isolation_failure_refuses_before_thread_start(self):
        blocked = bind_stock_native_assessment(
            self.owner, route=self.route, stock=self.port.stock, owner_pid=self.port.owner_pid,
            credential_epoch=self.epoch, assert_isolated=AsyncMock(return_value=False),
            limit_id="codex", max_turn_seconds=20,
        )
        sender = await reserve_stock_native_assessment(self.stage, self.choice, blocked)
        request, receive = self.protocol()
        with request, receive, self.assertRaises(Unavailable):
            await sender.invoke(self.call)
        self.assertEqual(self.sends(), [])

    async def test_post_entry_account_drift_is_uncertain_without_resend(self):
        sender = await reserve_stock_native_assessment(self.stage, self.choice, self.port)
        request, receive = self.protocol(final_user={"account": {"type": "chatgpt", "planType": "pro"},
                                                      "userId": "different-user"})
        with request, receive, self.assertRaises(UnconfirmedTurn):
            await sender.invoke(self.call)
        self.assertEqual(len(self.sends()), 1)

    async def test_contention_refuses_second_sender_without_touching_the_original(self):
        first = self.port.stock.reserve_dispatch(
            datetime.now(UTC), 20, model=self.model, issue_id=self.issue_id, attempt_id="d" * 32,
        )
        self.assertIsNotNone(first)
        second = await reserve_stock_native_assessment(self.stage, self.choice, self.port)
        self.assertIsNone(second)
        self.assertIs(self.port.stock._dispatch_reservation, first)
        self.assertTrue(self.port.stock._busy)
        self.assertTrue(self.port.stock.release_dispatch(first))
        self.assertIsNone(self.port.stock._dispatch_reservation)
        self.assertFalse(self.port.stock._busy)

    async def test_wrong_source_metadata_refuses_before_stock_reservation(self):
        stale = replace(self.request, source_sha256="1" * 64)
        choice = replace(self.choice, observation=replace(self.choice.observation, request=stale))
        sender = await reserve_stock_native_assessment(self.stage, choice, self.port)
        request, receive = self.protocol()
        with request, receive, self.assertRaises(Unavailable):
            await sender.invoke(self.call)
        self.assertEqual(self.sends(), [])
        self.assertIsNone(self.port.stock._dispatch_reservation)
        self.assertFalse(self.port.stock._busy)

    async def test_adapter_projects_only_fresh_same_account_evidence(self):
        adapter = stock_native_assessment_adapter(self.port, clock=lambda: 10)
        request, receive = self.protocol()
        with request, receive:
            evidence = await adapter.read()
        row = adapter.project(evidence, self.request)
        self.assertEqual(row.route, self.route)
        self.assertTrue(row.included_only and row.fallback_disabled and row.can_reserve)
