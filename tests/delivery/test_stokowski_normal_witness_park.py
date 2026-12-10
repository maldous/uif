"""Existing Core pause/slot bookkeeping; all destinations are synthetic fixtures."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import errno
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

import test_stokowski_cold_normal_slots as fixture
from stokowski.orchestrator import MultiOrchestrator
from stokowski import publication
from uif.handoff_store import digest
from uif.stokowski_native_terminal_settlement import ProtectedNativeTerminalPort
from uif.stokowski_normal_witness_park import bind_normal_witness_park

ISSUE = fixture.ISSUE


class WitnessParkTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.cold = fixture.ColdNormalSlotTests()
        self.cold.setUp()
        for callback, args, kwargs in self.cold._cleanups:
            self.addCleanup(callback, *args, **kwargs)
        self.cold._cleanups.clear()
        self.owner, self.native, self.remote = self.cold.owner, self.cold.native, self.cold.remote
        self.body, self.canonical = "Published synthetic report", {"verified": True, "merge": "e" * 40}
        self.value = publication.read(self.cold.workspace, publication.RECORD)
        self.value["publication_intent"] = {"binding": deepcopy(self.value["binding"]), "operation": "f" * 32}
        publication.save(self.cold.workspace, publication.RECORD, self.value)
        self.cold.record.update(expected_report_body=self.body, report_posted=True, publication_event="complete",
                                post_disposition={"publication_receipt": self.canonical})
        self.cold.record["provider_intent"]["invocation"] = "f" * 32
        self.cold.record["provider_receipt"]["invocation"] = "f" * 32
        self.cold.persist()
        self.pub = NS(scope=publication.scope, accepted=Mock(side_effect=lambda *a: deepcopy(self.value)),
            observe=Mock(return_value="merged"), canonical=Mock(side_effect=lambda *a: deepcopy(self.canonical)))
        self.owner._publication_receipts = {ISSUE: self.canonical}
        self.owner._publication_comments = AsyncMock(return_value=[{"id": "report", "body": self.body}])
        self.owner._delivery_authority = lambda value: value
        self.owner._states_for = lambda issue: {"publish": NS(publication={"role": "publish"})}
        class Multi(MultiOrchestrator):
            pass
        self.multi = Multi.__new__(Multi)
        self.multi.pool, self.multi.orchestrators = self.owner.pool, {"UIF": self.owner}
        self.controller = bind_normal_witness_park(NS(MultiOrchestrator=Multi), self.native, self.pub,
                                                  owner_for_original=lambda _: self.owner)
        self.original = replace(self.cold.fx.original, candidate=self.cold.proof.candidate.binding.candidate,
            scope_sha256=self.cold.grant.scope_sha256, publication_sha256=digest(self.value),
            report_sha256=digest({"body": self.body}))
        self.mode, self.ready = "missing", False
        self.block_reader = None
        async def acceptance(original):
            if self.block_reader is not None:
                entered, release = self.block_reader
                entered.set(); await release.wait()
            if self.mode == "denied":
                raise PermissionError("Synthetic denied witness access")
            if not self.ready:
                name = str(self.controller.path(original)) if self.mode == "missing" else "/unrelated/source.py"
                raise FileNotFoundError(errno.ENOENT, "synthetic missing evidence", name)
            return {"accepted": True}
        reader = self.controller.wrap_acceptance_reader(acceptance)
        async def prepare(original):
            await reader(original)
            return True
        self.submit, self.read = AsyncMock(), AsyncMock()
        base = ProtectedNativeTerminalPort("UIF", "maldous/uif", self.submit, self.read, prepare)
        self.cold.fx.maintenance.publication = self.pub
        self.port = self.controller.wrap_terminal(self.cold.fx.maintenance.wrap_terminal(
            base, owner_for_original=lambda _: self.owner))
        fixture_case = self
        async def pending(owner, issue, attempt):
            return await fixture_case.port.preflight(fixture_case.original)
        self.cold.Core._resume_settlement = pending

    async def start(self):
        return await self.cold.cold()

    async def pause_and_join(self):
        self.assertTrue(self.multi.pause("UIF"))
        task = self.controller.tasks.get(self.owner)
        if task is not None:
            await task

    async def test_missing_witness_does_not_naturally_release_then_real_pause_parks(self):
        before = (self.cold.workspace / ".stokowski/settlement.json").read_bytes()
        await self.start()
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertTrue(self.owner._tasks[ISSUE].done())
        self.assertEqual(await self.controller.readback(ISSUE), {
            "schema": "uif.native-normal-witness-park/1", "issue_id": ISSUE,
            "parkable": True, "ready_for_checkpoint": False})
        await self.pause_and_join()
        receipt = await self.controller.readback(ISSUE)
        self.assertTrue(receipt["ready_for_checkpoint"])
        self.assertFalse(receipt["slot_held"])
        self.assertFalse(receipt["issue_task_running"])
        self.assertEqual(self.owner.pool.project_running("UIF"), 0)
        self.assertIn(ISSUE, self.owner.claimed)
        self.assertIn(ISSUE, self.owner.running)
        self.assertEqual((self.cold.workspace / ".stokowski/settlement.json").read_bytes(), before)
        self.assertNotIn("attempted", self.owner.running[ISSUE].settlement_record)
        self.remote.renew.assert_not_called(); self.remote.acquire.assert_not_called()
        self.submit.assert_not_awaited()

    async def test_pause_waits_for_inflight_read_before_any_slot_release(self):
        await self.start()
        entered, release = asyncio.Event(), asyncio.Event()
        self.block_reader = entered, release
        await self.owner._reconcile()
        await entered.wait()
        self.multi.pause("UIF")
        await asyncio.sleep(0)
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertFalse(self.controller.tasks[self.owner].done())
        release.set()
        await self.owner._tasks[ISSUE]
        await self.controller.tasks[self.owner]
        self.assertTrue((await self.controller.readback(ISSUE))["ready_for_checkpoint"])

    async def test_reopen_uses_real_cold_slot_before_ready_preflight(self):
        await self.start(); await self.pause_and_join()
        fence = self.cold.fx.claim.lease.fence
        self.ready = True
        self.assertTrue(self.multi.resume("UIF"))
        await self.owner._reconcile(); await self.owner._tasks[ISSUE]
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertIn(ISSUE, self.owner._slot_held)
        self.assertEqual(self.cold.fx.claim.lease.fence, fence)
        self.submit.assert_not_awaited()

    async def test_unknown_terminal_intent_is_not_parked(self):
        await self.start()
        self.owner.running[ISSUE].settlement_record["attempted"] = True
        await self.pause_and_join()
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertFalse((await self.controller.readback(ISSUE))["ready_for_checkpoint"])

    async def test_expired_claim_keeps_slot_and_original_without_renewal(self):
        await self.start()
        self.cold.fx.now = self.cold.fx.claim.lease.expires_at + 1
        await self.pause_and_join()
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertFalse((await self.controller.readback(ISSUE))["ready_for_checkpoint"])
        self.remote.renew.assert_not_called()

    async def test_unrelated_missing_file_cannot_park(self):
        self.mode = "other"
        with self.assertRaises(FileNotFoundError):
            await self.start()
        await self.pause_and_join()
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertNotIn(ISSUE, self.controller.waiting)

    async def test_permission_denial_cannot_be_reclassified_as_witness_wait(self):
        self.mode = "denied"
        with self.assertRaises(PermissionError):
            await self.start()
        await self.pause_and_join()
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertNotIn(ISSUE, self.controller.waiting)

    async def test_changed_canonical_evidence_is_not_a_checkpoint_frontier(self):
        await self.start()
        self.pub.canonical.side_effect = lambda *a: {"different": True}
        await self.pause_and_join()
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertNotIn(ISSUE, self.controller.parked)

    async def test_first_author_pause_and_unrelated_projects_add_no_park_work(self):
        self.assertTrue(self.multi.pause("UIF"))
        self.assertFalse(self.multi.pause("Other"))
        self.assertEqual(self.controller.tasks, {})
        self.remote.read_claim.assert_not_called()
