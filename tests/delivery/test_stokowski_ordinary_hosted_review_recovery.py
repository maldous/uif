"""The Native cold observer may read only an exact previously captured review."""

import asyncio
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import test_stokowski_ordinary_stock_reviewer as enrollment
from uif.native_model_adapter import ModelResult, TurnKey, UnconfirmedTurn
from uif.stokowski_local_candidate_review import _review_prompt
from uif.stokowski_native_provider_runner import ModelCall, _canonical_json
from uif.stokowski_ordinary_hosted_review_recovery import (
    install_ordinary_hosted_review_recovery, retain_hosted_review_author, retain_ordinary_hosted_review,
)


class HostedReviewColdSettlementTest(IsolatedAsyncioTestCase):
    def setUp(self):
        f = self.f = enrollment.OrdinaryStockReviewerTest()
        f.setUp()
        root = self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (root / ".stokowski").mkdir(0o700)
        self.checkpoint = {"kind": "git", "candidate": "1" * 40}
        self.author = {"session_id": "original-author"}
        self.comments = []
        self.authority = {"role": "review"}
        self.context = SimpleNamespace(issue=f.issue, comments=self.comments, author_settlement=self.author)
        self.pub = SimpleNamespace(
            BINDING=Path(".stokowski/binding.json"),
            _open_scoped_directory=lambda path, parts: os.open(path.joinpath(*parts), os.O_RDONLY | os.O_DIRECTORY),
            _read_regular_bytes=lambda name, **_: (root / ".stokowski" / name).read_bytes(),
            scope=lambda _: f.stage.scope_sha256, human_context=lambda _: "2" * 64,
        )
        checkpoint = _canonical_json(self.checkpoint, "fixture checkpoint")
        (root / self.pub.BINDING).write_bytes(checkpoint)
        self.stage = replace(f.stage, workspace=root)
        self.review = replace(f.reservation, stage=self.stage, checkpoint_json=checkpoint,
                              author_settlement_json=_canonical_json(self.author, "fixture author"),
                              authority_json=_canonical_json(self.authority, "fixture authority"))
        operation = f.request.operation_id
        self.turn = TurnKey(f.issue.id, self.stage.stage, self.stage.run, self.stage.attempt,
                            operation, f.route.client, f.route.model)
        self.selected = {**asdict(f.route), "roles": sorted(f.route.roles)}
        self.record = dict(kind="worker", phase="report-unknown", issue_id=f.issue.id,
                           identifier=f.issue.identifier, state=self.stage.stage, run=self.stage.run,
                           attempt=self.stage.attempt, scope_sha256=self.stage.scope_sha256,
                           provider_intent={"route_id": f.route.route_id, "invocation": operation,
                                            "client": f.route.client, "model": f.route.model, "role": "review",
                                            "selected_route": self.selected, "openrouter_offer": asdict(f.offer)})
        prompt = _review_prompt(self.checkpoint, f.issue, self.comments, {}, f.reviewer.max_prompt_bytes)
        self.prompt = prompt
        call = ModelCall(self.turn, self.stage, "", None, None,
                         retain_hosted_review_request=lambda r: self.record.update(ordinary_hosted_review_request=r))
        retain_ordinary_hosted_review(call, self.review, reviewer=f.reviewer, observation=f.observed,
                                      author_port=f.author_port, prompt=prompt)
        retain_hosted_review_author(root, self.record["ordinary_hosted_review_request"], self.review)
        self.save(None, self.record)
        self.attempt = SimpleNamespace(settlement_record=self.record, state_name=self.stage.stage,
                                       attempt=self.stage.attempt, workspace_path=None)
        self.native = AsyncMock(return_value=True)

        class Continuation:
            _resume_settlement = self.native

        install_ordinary_hosted_review_recovery(SimpleNamespace(Orchestrator=Continuation), self.pub,
                                                reviewers=(f.reviewer,), author_port=f.author_port)
        self.owner = Continuation()
        self.owner.__dict__.update(project_name="UIF", running={f.issue.id: self.attempt}, _tasks={},
            claimed={f.issue.id}, _pending_gates={}, pool=None, _issue_state_runs={f.issue.id: self.stage.run},
            _issue_current_state={f.issue.id: self.stage.stage}, _settlement_path=lambda _: root,
            _publication_current_issue=AsyncMock(return_value=f.issue),
            _publication_comments=AsyncMock(return_value=self.comments),
            _states_for=lambda _: {self.stage.stage: SimpleNamespace(publication=self.authority)},
            _delivery_authority=lambda a:a, _save_settlement=self.save, _publish_run_report=AsyncMock())
        self.readback = AsyncMock(side_effect=UnconfirmedTurn("generation not yet observed"))
        self.factory = self.enterContext(patch(
            "uif.stokowski_trial_hosted_transport.bind_ordinary_completion_readback", return_value=self.readback,
        ))
        self.enterContext(patch("uif.stokowski_ordinary_hosted_review_recovery.native_review_context",
                                new=AsyncMock(return_value=self.context)))
        self.enterContext(patch("uif.stokowski_local_candidate_review._review_input",
                                new=AsyncMock(return_value=(self.checkpoint, {}))))
        self.enterContext(patch("uif.stokowski_local_candidate_review.os.getuid", return_value=1000))

    def save(self, issue, record):
        (self.root / ".stokowski/settlement.json").write_text(json.dumps(record))

    async def resume(self):
        self.owner._tasks[self.f.issue.id] = asyncio.current_task()
        return await self.owner._resume_settlement(self.f.issue, self.attempt)

    async def test_late_original_recovery_reconciles_frozen_post_without_reposting(self):
        initial = (self.root / ".stokowski/settlement.json").read_bytes()
        self.assertFalse(await self.resume())
        self.assertEqual(initial, (self.root / ".stokowski/settlement.json").read_bytes())
        self.owner._publish_run_report.assert_not_awaited()
        report = {"verdict":"blocked", "summary":"The original candidate lacks evidence.", "routing":self.checkpoint}
        self.readback.side_effect = None
        self.readback.return_value = ModelResult(self.turn, "generation-123", json.dumps(report))

        async def lost_post(*_):
            self.record["expected_report_body"] = "exact frozen report"
            self.save(None, self.record)
            raise OSError("lost acknowledgement")

        self.owner._publish_run_report.side_effect = lost_post
        self.assertFalse(await self.resume())
        self.assertEqual(self.readback.await_args.args[0].prompt, self.prompt)
        self.assertTrue(self.record["ordinary_hosted_review_report_started"])
        self.assertEqual(self.record["provider_receipt"]["session_id"], "generation-123")
        self.assertTrue(await self.resume())
        self.owner._publish_run_report.assert_awaited_once()
        self.native.assert_awaited_once()
        self.assertEqual(self.readback.await_count, 2)

    async def test_old_or_changed_native_inputs_hold_before_observation(self):
        original = self.record["ordinary_hosted_review_request"]
        for field in ("enrollment_sha256", "checkpoint_sha256", "authority_sha256", "comments_sha256",
                      "author_sha256", "prompt_sha256"):
            with self.subTest(field=field):
                self.record["ordinary_hosted_review_request"] = {**original, field: "f"*64}
                self.save(None, self.record)
                self.assertFalse(await self.resume())
                self.readback.assert_not_awaited()
        self.record["ordinary_hosted_review_request"] = original
        self.save(None, self.record)
        self.owner.claimed.clear()
        self.assertFalse(await self.resume())
        self.readback.assert_not_awaited()
        self.owner._publish_run_report.assert_not_awaited()

    async def test_uncertain_report_start_does_not_repost(self):
        self.record["ordinary_hosted_review_report_started"] = True
        self.save(None, self.record)
        self.assertFalse(await self.resume())
        self.readback.assert_not_awaited()
        self.owner._publish_run_report.assert_not_awaited()
