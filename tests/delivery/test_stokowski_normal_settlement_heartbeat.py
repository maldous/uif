"""Synthetic authority; real settlement context/current renewal and terminal port."""
import asyncio
from contextvars import ContextVar
from dataclasses import asdict, replace
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

import test_stokowski_writable_author_runtime as fixture
from uif.handoff_store import Hold
from uif.native_model_adapter import Unavailable
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_control_normal_delivery import NativeNormalDeliveryCandidate, NormalDeliveryContinuation
from uif.stokowski_native_git_publisher import GitPublicationBinding
from uif.stokowski_native_terminal_settlement import (
    NativeTerminalOriginal, ProtectedNativeTerminalPort, ProtectedNativeTerminalRequest,
)
from uif.stokowski_normal_settlement_heartbeat import install_normal_settlement_lease_maintenance

ISSUE = "df3dabba-f7c0-4029-9a2f-03389013a716"


class NormalLeaseTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.fx = fixture.WritableAuthorRuntimeTest()
        self.fx.setUp()
        for callback, args, kwargs in self.fx._cleanups:
            self.addCleanup(callback, *args, **kwargs)
        self.fx._cleanups.clear()
        scope = replace(self.fx.assignment.scope, key=replace(self.fx.assignment.scope.key, issue_id=ISSUE))
        self.grant = replace(self.fx.assignment, scope=scope,
                             attempts=("author", "review", "publish"), expected_grant_sha256=None)
        self.claim = replace(self.fx.claim, attempt_id="publish", lease=replace(self.fx.claim.lease,
            fence=replace(self.fx.claim.lease.fence, scope=scope)))
        binding = GitPublicationBinding("UIF-1382", ISSUE, "independent-review", 3,
            self.grant.scope_sha256, "b" * 40, "candidate", "maldous/uif", "develop", "git",
            "c" * 32, "d" * 40, "e" * 64)
        candidate = NativeNormalDeliveryCandidate(binding, "f" * 40, "author", "a" * 64,
                                                 self.fx.admission.workspace_directory)
        self.proof = NormalDeliveryContinuation("1" * 64, self.fx.remote.identity, self.grant,
            replace(self.claim, attempt_id="author"), self.fx.workspace, self.fx.admission.workspace_directory, ("src/owned.py",),
            (("investigate", "author"), ("independent-review", "review"), ("publish", "publish")),
            candidate, "a" * 64, "b" * 64, "normal-control", "c" * 64, "d" * 64)
        self.now = 1000
        self.remote = self.fx.remote
        self.remote.clock = lambda: datetime.fromtimestamp(self.now, timezone.utc)
        self.verified = ContextVar("normal_verified_claim", default=None)
        def read(*args):
            self.verified.set(self.claim)
            return self.claim
        def renew(claim):
            self.claim = replace(claim, lease=replace(claim.lease, expires_at=self.now + 300))
            self.verified.set(self.claim)
            return self.claim
        self.remote.read_claim = Mock(side_effect=read)
        self.remote.renew = Mock(side_effect=renew)
        self.remote.verify_claim = Mock(side_effect=lambda identity, claim: self.verified.get() == claim)
        self.native = NativeComposition(self.remote, "/unused")
        self.native.installation = Mock(return_value={"assignments": {}})
        self.native.normal_delivery_proof = Mock(side_effect=lambda _: self.proof)
        self.native.original_lease = Mock(side_effect=lambda _: self.claim.lease)
        self.native.ordinary_admissions = Mock(return_value={"publish": {"attempt": "publish"}})
        self.native._review_postimage = Mock(return_value=None)
        self.native.verify_workspace = Mock(return_value=self.fx.workspace)
        self.native._first_workspace = Mock()
        self.issue = NS(id=ISSUE, identifier="UIF-1382")
        self.record = dict(issue_id=ISSUE, identifier="UIF-1382", kind="worker", phase="transition",
            state="publish", run=3, session_id="provider-session", scope_sha256=self.grant.scope_sha256,
            normal_delivery_control_request_id=self.proof.control_request_id,
            normal_delivery_receipt_sha256=self.proof.receipt_sha256,
            normal_delivery_authority_attempt_id="publish")
        self.attempt = NS(state_name="publish", status="settling", session_id="provider-session",
                          settlement_record=self.record, native_authority_attempt_id="publish")
        self.paused = False
        self.owner = NS(project_name="UIF", running={ISSUE: self.attempt}, _tasks={}, claimed={ISSUE},
            completed=set(), _pending_gates={}, _slot_held={ISSUE},
            _issue_state_runs={ISSUE: 3}, _issue_current_state={ISSUE: "publish"},
            pool=NS(is_paused=lambda _: self.paused), _last_issues={ISSUE: self.issue})
        self.publication = NS(scope=lambda _: self.grant.scope_sha256)
        self.maintenance = install_normal_settlement_lease_maintenance(self.native, self.publication)
        self.original = NativeTerminalOriginal("UIF", ISSUE, "UIF-1382", 3,
            self.grant.scope_sha256, "maldous/uif", binding.candidate, "f" * 32,
            "a" * 64, "b" * 64, "report", "Done")
        self.preflight, self.read, self.submit = AsyncMock(return_value=False), AsyncMock(), AsyncMock()
        self.port = self.maintenance.wrap_terminal(ProtectedNativeTerminalPort("UIF", "maldous/uif",
            self.submit, self.read, self.preflight), owner_for_original=lambda _: self.owner)

    def activate(self):
        self.owner._tasks[ISSUE] = asyncio.current_task()

    async def test_release_probe_wait_renews_same_fence_without_terminal_intent(self):
        self.activate(); self.now = self.claim.lease.expires_at - 80
        fence = self.claim.lease.fence
        self.assertFalse(await self.port.preflight(self.original))
        self.remote.renew.assert_called_once()
        self.assertEqual(self.claim.lease.fence, fence)
        self.assertNotIn("attempted", self.record)
        self.assertNotIn("native_terminal_original", self.record)
        self.preflight.assert_awaited_once_with(self.original)
        self.submit.assert_not_awaited()
        self.assertIsNone(self.native._running.get())
        self.native.original_lease.assert_called_once()  # Existing cold context path.

    async def test_warm_normal_settlement_uses_existing_context_and_same_fence(self):
        self.activate(); self.now = self.claim.lease.expires_at - 80
        pair = (self.grant, self.claim)
        token = self.native._running.set(pair)
        try:
            with self.native.settlement_context(self.owner, self.issue, self.attempt) as selected:
                self.assertEqual(selected, pair)
            self.assertEqual(self.native._running.get(), pair)
        finally:
            self.native._running.reset(token)
        self.remote.renew.assert_called_once()
        self.native.original_lease.assert_not_called()

    async def test_retained_terminal_reads_keep_operation_and_do_not_resubmit(self):
        self.activate()
        self.record.update(native_terminal_original=asdict(self.original), attempted=True)
        before = dict(self.record)
        await self.port.read_original(self.original)
        await self.port.read_original(self.original)
        self.assertEqual(self.read.await_count, 2)
        self.submit.assert_not_awaited()
        self.assertEqual(self.record, before)

    async def test_paused_missing_slot_or_wrong_task_never_renews(self):
        self.activate(); self.now = self.claim.lease.expires_at - 80
        for mode in ("paused", "slot", "task"):
            self.paused = mode == "paused"
            self.owner._slot_held = set() if mode == "slot" else {ISSUE}
            self.owner._tasks[ISSUE] = None if mode == "task" else asyncio.current_task()
            with self.subTest(mode=mode), self.assertRaises(Unavailable):
                await self.port.preflight(self.original)
        self.remote.renew.assert_not_called()
        self.preflight.assert_not_awaited()

    async def test_expired_fence_remains_held_without_restoration(self):
        self.activate(); self.now = self.claim.lease.expires_at + 1
        with self.assertRaises((Hold, Unavailable)):
            await self.port.preflight(self.original)
        self.remote.renew.assert_not_called()
        self.preflight.assert_not_awaited()

    async def test_authority_stop_and_pending_gate_do_not_renew(self):
        self.activate(); self.now = self.claim.lease.expires_at - 80
        self.native.normal_delivery_proof.side_effect = Hold("synthetic owner stopped")
        with self.assertRaises(Hold):
            await self.port.preflight(self.original)
        self.native.normal_delivery_proof.side_effect = lambda _: self.proof
        self.owner._pending_gates[ISSUE] = object()
        with self.assertRaises(Unavailable):
            await self.port.preflight(self.original)
        self.remote.renew.assert_not_called()
        self.preflight.assert_not_awaited()

    async def test_verified_reclaimed_generation_keeps_that_same_new_fence(self):
        self.activate()
        previous = self.claim.lease
        self.claim = replace(self.claim, lease=replace(previous,
            fence=replace(previous.fence, generation=2, lease_id="legitimate-new-fence")))
        self.grant = replace(self.grant, previous=previous, previous_completion_sha256="7" * 64)
        self.proof = replace(self.proof, assignment=self.grant,
                             claim=replace(self.claim, attempt_id="author"))
        self.now = self.claim.lease.expires_at - 80
        expected = self.claim.lease.fence
        self.assertFalse(await self.port.preflight(self.original))
        self.assertEqual(self.claim.lease.fence, expected)
        self.assertEqual(self.claim.lease.fence.generation, 2)
        self.remote.renew.assert_called_once()

    async def test_changed_candidate_receipt_or_stage_attempt_is_not_kept_alive(self):
        self.activate(); self.now = self.claim.lease.expires_at - 80
        with self.assertRaises(Unavailable):
            await self.port.preflight(replace(self.original, candidate="0" * 40))
        self.record["normal_delivery_receipt_sha256"] = "0" * 64
        with self.assertRaises(Unavailable):
            await self.port.preflight(self.original)
        self.record["normal_delivery_receipt_sha256"] = self.proof.receipt_sha256
        self.claim = replace(self.claim, attempt_id="different-stage")
        with self.assertRaises((Hold, Unavailable)):
            await self.port.preflight(self.original)
        self.remote.renew.assert_not_called()

    async def test_unrelated_historical_settlement_delegates_without_renewal(self):
        self.activate(); other = NS(id="00000000-0000-0000-0000-000000000099", identifier="UIF-1")
        self.native.authority_attempt_id = Mock(return_value="publish")
        token = self.native._running.set((replace(self.grant,
            scope=replace(self.grant.scope, key=replace(self.grant.scope.key, issue_id=other.id))), self.claim))
        try:
            other_record = dict(self.record, issue_id=other.id, identifier=other.identifier)
            other_attempt = NS(state_name="publish", status="settling", session_id="provider-session",
                               settlement_record=other_record)
            self.owner.running[other.id] = other_attempt
            self.owner._issue_state_runs[other.id] = 3
            with self.native.settlement_context(self.owner, other, other_attempt):
                pass
        finally:
            self.native._running.reset(token)
        self.remote.renew.assert_not_called()

    async def test_installation_is_inert_and_idempotent(self):
        self.assertIs(install_normal_settlement_lease_maintenance(self.native, self.publication), self.maintenance)
        self.remote.read_claim.assert_not_called()
        self.remote.renew.assert_not_called()
