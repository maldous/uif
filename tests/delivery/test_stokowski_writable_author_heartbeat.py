"""Synthetic protocol only; actual current()/enrolled runtime and worker context."""
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import asdict, replace
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_writable_author_runtime as fixture
from uif.handoff_store import Hold
from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute, _StockRPC
from uif.stokowski_native_author_receipt import PreparedAuthorWorkspace
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_native_stock_author import StockNativeAuthorPort
from uif import stokowski_native_stock_author as stock_author
from uif import stokowski_writable_author_heartbeat as heartbeat


class WritableHeartbeatTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.fx = fixture.WritableAuthorRuntimeTest()
        self.fx.setUp()
        for callback, args, kwargs in self.fx._cleanups:
            self.addCleanup(callback, *args, **kwargs)
        self.fx._cleanups.clear()
        self.remote = self.fx.remote
        self.now = 1000
        self.remote.clock = lambda: datetime.fromtimestamp(self.now, timezone.utc)
        self.remote.observe_native_assignment = Mock(return_value={
            "authority": asdict(self.remote.identity), "installation_sha256": "1" * 64,
            "coordinator_epoch": 4, "state": "owned"})
        self.remote.original_lease = Mock(side_effect=AssertionError("No unsupported original observation"))
        self.verified = ContextVar("synthetic_authenticated_claim", default=None)
        def read(project, key, by_attempt):
            if not by_attempt:
                return None
            self.verified.set(self.fx.claim)
            return self.fx.claim
        self.remote.read_claim.side_effect = read
        self.remote.verify_claim.side_effect = lambda identity, claim: self.verified.get() == claim
        def renew(claim):
            self.fx.claim = replace(claim, lease=replace(claim.lease, expires_at=self.now + 300))
            self.verified.set(self.fx.claim)
            return self.fx.claim
        self.remote.renew = Mock(side_effect=renew)
        self.native = NativeComposition(self.remote, "/unused")
        self.native.installation = Mock(return_value={"assignments": {}, "coordinator_epoch": 4,
            "workspace_id": self.fx.assignment.scope.key.workspace_id})
        self.fx.composition = self.native
        self.runtime = self.fx.restart()
        self.native.install_writable_author_runtime(self.runtime)
        self.enterContext(patch("uif.stokowski_writable_author_runtime._placement"))
        self.stage = NativeStage(self.fx.issue.id, self.fx.issue.identifier, "investigate", "author",
            3, 0, self.fx.assignment.scope_sha256, "auto", self.fx.workspace)
        self.turn = TurnKey(self.stage.issue_id, self.stage.stage, 3, 0, "0" * 32,
                            self.fx.route.client, self.fx.route.model)
        self.worker = None
        async def assert_current():
            if self.worker is None:
                self.worker = asyncio.current_task()
            self.assertIs(asyncio.current_task(), self.worker)
        self.guard = AsyncMock(side_effect=assert_current)
        self.call = ModelCall(self.turn, self.stage, "synthetic", None, None, self.guard)
        stock = object.__new__(StockCodexBinding)
        stock.route = StockCodexRoute(self.fx.route.model, "synthetic", "pro")
        stock._connection_error = ConnectionError
        self.port = StockNativeAuthorPort(self.fx.route, stock, lambda: 1234,
            lambda: self.fx.route.credential_epoch_sha256, AsyncMock(return_value=True),
            AsyncMock(), "codex", 3600, self.fx.workspace.parent / "private-profile")
        self.prepared = PreparedAuthorWorkspace(self.fx.workspace, self.fx.admission.workspace_directory,
            self.stage, self.turn, self.fx.route, self.fx.assignment.source.head, (), 1024 * 1024, True, True)

    def install(self, author, receive):
        author._uif_writable_heartbeat = None
        self.enterContext(patch.object(stock_author, "_author_result", author))
        self.enterContext(patch.object(_StockRPC, "receive", receive))
        heartbeat.install_writable_stock_author_heartbeat(self.native, interval_seconds=0.01)

    async def test_quiet_long_turn_renews_same_fence_in_native_worker_context(self):
        entered = asyncio.Event()
        async def receive(rpc):
            entered.set()
            await asyncio.sleep(0.05)
            return {"method": "synthetic-terminal"}
        async def author(*args):
            self.now = self.fx.claim.lease.expires_at - 80  # Still live; existing renewal is due.
            return await _StockRPC.receive(NS())
        self.install(author, receive)
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            original = self.fx.claim.lease.fence
            result = await stock_author._author_result(self.port, self.call, self.prepared, None)
            self.assertEqual(result["method"], "synthetic-terminal")
            self.assertEqual(self.fx.claim.lease.fence, original)
            self.assertGreater(self.fx.claim.lease.expires_at, self.now + 80)
        self.assertTrue(entered.is_set())
        self.remote.renew.assert_called_once()
        self.remote.acquire.assert_called_once()  # Only the original synthetic dispatch.
        self.remote.original_lease.assert_not_called()
        self.assertGreaterEqual(self.guard.await_count, 4)

    async def test_expired_lease_is_not_renewed_or_restored(self):
        async def receive(rpc):
            await asyncio.sleep(0.05)
            return {}
        async def author(*args):
            self.now = self.fx.claim.lease.expires_at + 1
            return await _StockRPC.receive(NS())
        self.install(author, receive)
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            with self.assertRaises((Hold, Unavailable)):
                await stock_author._author_result(self.port, self.call, self.prepared, None)
        self.remote.renew.assert_not_called()

    async def test_changed_fence_during_wait_cannot_use_another_current_claim(self):
        async def receive(rpc):
            await asyncio.sleep(0.05)
            return {}
        async def author(*args):
            self.fx.claim = replace(self.fx.claim, lease=replace(self.fx.claim.lease,
                fence=replace(self.fx.claim.lease.fence, generation=2, lease_id="different")))
            return await _StockRPC.receive(NS())
        self.install(author, receive)
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            with self.assertRaises((Hold, Unavailable)):
                await stock_author._author_result(self.port, self.call, self.prepared, None)
        self.remote.renew.assert_not_called()

    async def test_short_readonly_and_unrelated_receive_keep_original_paths(self):
        author = AsyncMock(return_value="unchanged")
        receive = AsyncMock(return_value={"plain": True})
        self.install(author, receive)
        self.assertEqual(await stock_author._author_result(
            replace(self.port, max_turn_seconds=60), self.call, self.prepared, None), "unchanged")
        self.assertEqual(await stock_author._author_result(self.port,
            replace(self.call, stage=replace(self.stage, permission_mode="plan")), self.prepared, None), "unchanged")
        self.assertEqual(await _StockRPC.receive(NS()), {"plain": True})
        self.remote.read_claim.assert_not_called()
        self.remote.renew.assert_not_called()

    async def test_long_non_uif_and_unbound_legacy_author_are_unchanged(self):
        author = AsyncMock(return_value="legacy")
        self.install(author, AsyncMock())
        self.assertEqual(await stock_author._author_result(self.port, self.call, self.prepared, None), "legacy")
        token = self.native._running.set((self.fx.assignment, replace(self.fx.claim, project="Other")))
        try:
            self.assertEqual(await stock_author._author_result(self.port, self.call, self.prepared, None), "legacy")
        finally:
            self.native._running.reset(token)
        self.remote.read_claim.assert_not_called()
        self.guard.assert_not_awaited()

    async def test_cancel_joins_receive_and_does_not_leave_heartbeat(self):
        entered, finished = asyncio.Event(), asyncio.Event()
        async def receive(rpc):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                finished.set()
        async def author(*args):
            return await _StockRPC.receive(NS())
        self.install(author, receive)
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            task = asyncio.create_task(stock_author._author_result(self.port, self.call, self.prepared, None))
            await entered.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(finished.is_set())
        calls = self.remote.read_claim.call_count
        await asyncio.sleep(0.03)
        self.assertEqual(self.remote.read_claim.call_count, calls)

    async def test_current_and_resolver_share_authenticated_thread_context(self):
        # verify_claim checks the ContextVar set by read_claim/renew. This would
        # fail if the resolver were called in a second to_thread context.
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            state = heartbeat._Heartbeat(self.native, self.port, self.call, self.prepared,
                                         asyncio.current_task(), 20)
            await state.beat()
            self.assertIsNotNone(state.original)
            with self.assertRaisesRegex(Unavailable, "original Native worker"):
                await asyncio.create_task(state.beat())

    async def test_real_stock_author_preserves_unknown_accepted_turn_on_heartbeat_failure(self):
        """Run actual _author_result and RPC.turn; all physical I/O is synthetic."""
        submitted = []
        @asynccontextmanager
        async def connect(*args, **kwargs):
            yield NS(send=AsyncMock())
        self.port.stock._connect = connect
        self.port.stock.socket_path = "/synthetic-never-opened.sock"
        self.port.stock.reservation_ready = Mock(return_value=True)
        async def request(rpc, method, params):
            if method == "turn/start":
                submitted.append(method)
                self.now = self.fx.claim.lease.expires_at + 1
                return {"turn": {"id": "synthetic-accepted-turn"}}
            self.assertEqual(method, "initialize")
            return {}
        async def receive(rpc):
            await asyncio.sleep(0.1)
            raise AssertionError("Expired custody must fail before this synthetic terminal")
        self.enterContext(patch.object(_StockRPC, "request", request))
        for name, value in {
            "_socket_identity": Mock(return_value=1234),
            "_binary_matches": Mock(return_value=True),
            "_account": AsyncMock(), "_verify_private_login": AsyncMock(),
            "_writer_policy_version": AsyncMock(return_value=1),
            "verify_stock_start_requirements": AsyncMock(),
            "_start_writer_thread": AsyncMock(return_value="synthetic-thread"),
            "read_stock_thread_tools": AsyncMock(return_value=NS()),
            "prepare_author_workspace": AsyncMock(return_value=self.prepared),
        }.items():
            self.enterContext(patch.object(stock_author, name, value))
        self.install(stock_author._author_result, receive)
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            with self.assertRaisesRegex(UnconfirmedTurn, "outcome requires reconciliation"):
                await stock_author._author_result(self.port, self.call, self.prepared, NS())
        self.assertEqual(submitted, ["turn/start"])
        self.remote.renew.assert_not_called()

    async def test_installer_is_inert_and_rejects_invalid_or_rebound_owner(self):
        self.install(AsyncMock(), AsyncMock())
        heartbeat.install_writable_stock_author_heartbeat(self.native, interval_seconds=0.01)
        self.remote.read_claim.assert_not_called()
        for value in (0, float("inf"), 31):
            with self.assertRaises(Unavailable):
                heartbeat.install_writable_stock_author_heartbeat(self.native, interval_seconds=value)
        other = NativeComposition(self.remote, "/unused")
        with self.assertRaisesRegex(Unavailable, "already bound"):
            heartbeat.install_writable_stock_author_heartbeat(other, interval_seconds=0.01)
