import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from uif import stokowski_native_publication_recovery as recovery


try:
    from stokowski import models, orchestrator, publication, tracking
except ImportError:
    orchestrator = None


@unittest.skipIf(orchestrator is None, "requires the retained native Core fixture")
class NativePublicationRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.issue = models.Issue(recovery.ISSUE_ID, recovery.ISSUE, "fixture", state="Blocked")
        self.owner = orchestrator.Orchestrator(self.root / "workflow.yaml", "UIF")
        self.owner._settlement_path = lambda issue: self.root / issue.identifier
        self.owner.workflow = SimpleNamespace(config=SimpleNamespace(
            linear_states=SimpleNamespace(active="In Progress"), tracker=SimpleNamespace(project_slug="fixture")))
        self.owner._workflow_name_for = lambda _: "docs-candidate"
        self.owner._has_slot = lambda: (True, None)
        self.owner._states_for = lambda _: {"publish": SimpleNamespace(publication={"role": "publish"})}
        self.owner._delivery_authority = lambda role: role
        self.owner._native_stage_custody_contract = lambda issue, state: {"fixture": True}
        self.owner._management_context = lambda *args: "fixture-context"
        self.owner._pending_gates[self.issue.id] = recovery.GATE
        self.owner._issue_current_state[self.issue.id] = recovery.GATE
        self.owner._issue_state_runs[self.issue.id] = 1
        self.path = self.owner._settlement_path(self.issue)
        self.gate = tracking.make_gate_comment(recovery.GATE, "waiting", run=1, context="fixture-context")
        self.original = {"gate_body": self.gate, "gate_readback": {"id": recovery.GATE_ID,
                         "sha256": recovery._sha256(self.gate)}, "expected_report_body": "original report"}
        self.record = {"binding": {"human_context_sha256": publication.human_context([])},
                       "publication_intent": {"operation": recovery.OPERATION}}
        publication.save(self.path, recovery.SETTLEMENT, self.original)
        publication.save(self.path, publication.RECORD, self.record)
        self.comments = [dict(id=identifier, body=body, createdAt=f"2026-12-02T23:00:0{order}Z")
                         for order, (identifier, body) in enumerate([
                             (recovery.REVIEW_ID, "<!-- stokowski:report -->\nfixture review"),
                             (recovery.INTENT_ID, publication.INTENT_MARKER),
                             (recovery.REPORT_ID, "original report"), (recovery.GATE_ID, self.gate)])]
        self.record["binding"]["human_context_sha256"] = publication.human_context(self.comments)
        publication.save(self.path, publication.RECORD, self.record)
        self.tracker = AsyncMock()
        self.tracker.fetch_issue.side_effect = lambda *_: self.issue

        def post(_, body):
            self.comments.append(dict(id="receiving", body=body, createdAt="2026-12-02T23:01:00Z"))
            return True

        def update(_, state):
            self.issue = replace(self.issue, state=state)
            return True

        self.tracker.post_comment.side_effect = post
        self.tracker.update_issue_state.side_effect = update
        self.owner._ensure_linear_client = lambda: self.tracker
        self.owner._publication_current_issue = AsyncMock(side_effect=lambda *_: self.issue)
        self.owner._publication_comments = AsyncMock(side_effect=lambda *_: self.comments.copy())
        self.activate(patch.object(recovery, "ORIGINAL_SHA256", recovery._original_digest(self.original)))
        self.activate(patch.object(publication, "scope", return_value=recovery.SCOPE))
        self.activate(patch.object(publication, "tracked_acceptance", return_value=True))
        self.activate(patch.object(publication, "tracked_intent", return_value=self.record["publication_intent"]))
        self.observe = self.activate(patch.object(recovery, "_candidate_observation", return_value=self.record))
        self.native_preflight = self.activate(patch.object(orchestrator.Orchestrator, "_publication_preflight", new_callable=AsyncMock))
        for module, name in [(orchestrator.Orchestrator, "_recover_checkpoint_review"),
                             (orchestrator.Orchestrator, "_publication_preflight"),
                             (orchestrator.Orchestrator, "_announce_state"),
                             (orchestrator.Orchestrator, "_checkpoint_receiving_current"),
                             (publication, "checkpoint_receiving_candidate")]:
            self.addCleanup(setattr, module, name, getattr(module, name))
        recovery.install_publication_recovery(orchestrator.Orchestrator, publication, tracking.parse_latest_tracking)

    def activate(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    async def receive(self):
        return await self.owner._recover_checkpoint_review(
            self.issue, self.comments, tracking.parse_latest_tracking(self.comments), recovery.GATE,
            revalidate=True)

    async def test_native_receiving_then_publish_keeps_original_and_one_marker(self):
        self.assertTrue(await self.receive())
        self.assertTrue(await self.owner._tasks[self.issue.id])
        self.assertEqual(self.issue.state, "In Progress")
        self.assertEqual(self.owner._issue_state_runs[self.issue.id], 1)
        self.assertEqual(self.owner._issue_current_state[self.issue.id], "publish")
        self.assertNotIn(self.issue.id, self.owner.claimed)
        self.assertEqual(publication.read(self.owner.ledger.path.parent, recovery.ORIGINAL_RECEIPT), self.original)
        marker = self.comments[-1]["body"]
        await self.owner._announce_state(self.issue, "publish", 1)
        self.assertEqual(self.comments[-1]["body"], marker)
        self.owner.claimed.add(self.issue.id)
        self.owner.running[self.issue.id] = models.RunAttempt(self.issue.id, self.issue.identifier, state_name="publish")
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        await self.owner._publication_preflight(self.path, self.issue, 1, {"role": "publish"})
        self.native_preflight.assert_awaited_once()
        self.tracker.post_comment.assert_awaited_once()
        self.tracker.update_issue_state.assert_awaited_once_with(self.issue.id, "In Progress")

    async def test_unknown_linear_comment_never_replays(self):
        self.tracker.post_comment.side_effect = TimeoutError("fixture lost acknowledgement")
        self.assertTrue(await self.receive())
        self.assertFalse(await self.owner._tasks[self.issue.id])
        attempt = self.owner.running[self.issue.id]
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
        self.tracker.post_comment.assert_awaited_once()
        self.tracker.update_issue_state.assert_not_awaited()
        self.assertIn(self.issue.id, self.owner.claimed)
        self.assertEqual(self.issue.state, "Blocked")

    async def test_unknown_destination_and_existing_claim_submit_no_effects(self):
        self.observe.side_effect = ValueError("fixture GitHub unavailable")
        with self.assertRaisesRegex(ValueError, "GitHub unavailable"):
            await self.receive()
        self.owner.claimed.add(self.issue.id)
        self.assertFalse(await self.receive())
        self.observe.assert_called_once()
        self.tracker.post_comment.assert_not_awaited()
        self.tracker.update_issue_state.assert_not_awaited()
        self.assertEqual(publication.read(self.path, recovery.SETTLEMENT), self.original)
