import asyncio
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from uif.handoff_store import decode, wire
from uif.native_model_adapter import TurnKey, UnconfirmedTurn
from uif.stokowski_native_guarded_review import GuardedNativeReviewRequest
from uif.stokowski_native_provider_runner import NativeStage
from uif.stokowski_native_review_retry import (
    RETRY_READY,
    new_native_review_retry_intent,
    read_native_review_retry,
    restore_native_review_retry_pending,
    resume_native_review_retry,
    retain_native_review_retry,
    retain_native_review_retry_request,
)


class NativeReviewRetryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.issue = SimpleNamespace(id="issue", identifier="UIF-1359")
        self.stage = NativeStage(self.issue.id, self.issue.identifier, "independent-review",
                                 "review", 3, 0, "1" * 64, "plan", Path("/fixture"))
        turn = TurnKey(self.issue.id, self.stage.stage, 3, 0, "2" * 32, "codex", "model")
        self.author = wire({"session_id": "exact-author"})
        self.request = GuardedNativeReviewRequest(
            turn, self.stage.scope_sha256, "3" * 64, sha256(self.author).hexdigest(), "4" * 64,
            "5" * 64, "6" * 40, "exact-author", "7" * 64, "8" * 64, "9" * 64,
        )
        self.binding = {"route_id": "guarded", "role": "review", "invocation": turn.invocation}
        record = {
            "issue_id": self.issue.id, "identifier": self.issue.identifier, "state": self.stage.stage,
            "attempt": None, "run": self.stage.run, "scope_sha256": self.stage.scope_sha256,
            "kind": "worker", "phase": "report-unknown", "provider_intent": self.binding,
            "guarded_review_request": asdict(self.request), "metrics": {}, "report_posted": False,
        }
        self.attempt = self.worker(record, None)
        self.disk = wire(record)
        self.checkpoint = b"new fixture checkpoint"
        self.writes = 0
        self.failure = None
        self.owner = SimpleNamespace(
            project_name="UIF", running={self.issue.id: self.attempt}, _tasks={},
            claimed={self.issue.id}, _pending_gates={}, _slot_held={self.issue.id},
            _issue_current_state={self.issue.id: self.stage.stage}, _issue_state_runs={self.issue.id: 3},
            retry_attempts={}, pool=None, _settlement_path=lambda *_: self.stage.workspace,
            _save_settlement=self.save, _on_worker_exit=self.exit_worker,
        )
        self.enterContext(patch("uif.stokowski_native_provider_runner._protected_review_records",
                                side_effect=lambda *_: (self.checkpoint, self.disk)))

    def worker(self, record, attempt):
        return SimpleNamespace(settlement_record=record, attempt=attempt, state_name=self.stage.stage,
                               status="settling", session_id=None, report=None, result_text=None,
                               report_posted=False, publication_event=None)

    def save(self, issue, record):
        self.assertIs(self.owner.running[issue.id].settlement_record, record)
        if self.failure == "before":
            raise OSError("fixture interrupted before write")
        self.disk = wire(record)
        self.writes += 1
        if self.failure == "after":
            raise OSError("fixture acknowledgement lost")

    async def exit_worker(self, issue, attempt):
        self.assertEqual(attempt.status, "failed")
        self.owner.running.pop(issue.id)
        self.owner._tasks.pop(issue.id)
        self.owner.retry_attempts[issue.id] = (attempt.attempt or 0) + 1

    def own(self, attempt):
        self.owner.running[self.issue.id] = attempt
        self.owner._tasks[self.issue.id] = asyncio.current_task()

    def certify(self):
        self.own(self.attempt)
        retain_native_review_retry(self.owner, self.issue, self.attempt, self.request, "a" * 64,
                                   publication=object())

    async def test_cold_retry_can_reschedule_exact_attempt_after_lost_timer(self):
        self.certify()
        record = decode(self.disk)
        self.assertEqual(record["phase"], RETRY_READY)
        self.assertEqual(read_native_review_retry(record)["next_attempt"], 1)
        cold = self.worker(record, None)
        self.own(cold)
        self.owner._issue_state_runs[self.issue.id] = 4
        self.assertFalse(await resume_native_review_retry(self.owner, self.issue, cold, self.request))
        self.assertEqual(self.owner.retry_attempts, {})
        self.owner._issue_state_runs[self.issue.id] = 3
        self.assertTrue(await resume_native_review_retry(self.owner, self.issue, cold, self.request))
        self.assertFalse(await resume_native_review_retry(self.owner, self.issue, cold, self.request))
        self.assertEqual(self.owner.retry_attempts, {self.issue.id: 1})
        self.owner.retry_attempts.clear()
        cold = self.worker(decode(self.disk), None)
        self.own(cold)
        self.assertTrue(await resume_native_review_retry(self.owner, self.issue, cold, self.request))
        self.assertEqual(self.owner.retry_attempts, {self.issue.id: 1})
        self.assertEqual(self.writes, 1)

    async def test_certification_accepts_only_exact_durable_save(self):
        self.failure = "before"
        with self.assertRaises(UnconfirmedTurn):
            self.certify()
        self.assertEqual(self.attempt.settlement_record["phase"], "report-unknown")
        self.failure = "after"
        self.certify()
        self.assertEqual(self.attempt.settlement_record, decode(self.disk))
        self.assertEqual(self.writes, 1)

    async def test_successor_is_deferred_until_exact_request_and_one_write(self):
        self.certify()
        record = decode(self.disk)
        attempt = self.worker(None, 1)
        self.own(attempt)
        stage = replace(self.stage, attempt=1)
        binding = {**self.binding, "invocation": "b" * 32}
        with self.assertRaises(UnconfirmedTurn):
            new_native_review_retry_intent(self.owner, self.issue, attempt, stage, object(), binding,
                                           retained_author=b"another author", expected_record=record)
        intent = new_native_review_retry_intent(self.owner, self.issue, attempt, stage, object(), binding,
                                               retained_author=self.author, expected_record=record)
        attempt.settlement_record = intent
        self.assertEqual(decode(self.disk), record)
        exact = asdict(replace(
            self.request, turn=replace(self.request.turn, attempt=1, invocation="b" * 32),
            checkpoint_sha256=sha256(self.checkpoint).hexdigest(), prompt_sha256="c" * 64,
        ))
        with self.assertRaises(UnconfirmedTurn):
            retain_native_review_retry_request(self.owner, self.issue, attempt, stage, object(), intent,
                                               {**exact, "authority_sha256": "d" * 64}, expected_record=record,
                                               expected_checkpoint=self.checkpoint)
        self.assertEqual(decode(self.disk), record)
        self.failure = "after"
        retain_native_review_retry_request(self.owner, self.issue, attempt, stage, object(), intent, exact,
                                           expected_record=record, expected_checkpoint=self.checkpoint)
        self.assertEqual(decode(self.disk)["guarded_review_request"], exact)
        self.assertEqual(self.writes, 2)
        retain_native_review_retry_request(self.owner, self.issue, attempt, stage, object(), intent, exact,
                                           expected_record=record, expected_checkpoint=self.checkpoint)
        self.assertEqual(self.writes, 2)

    async def test_pre_reservation_failure_reattaches_original_attempt(self):
        self.certify()
        record = decode(self.disk)
        attempt = self.worker(None, 1)
        restore_native_review_retry_pending(attempt, record)
        self.assertEqual(attempt.status, "settling")
        self.assertIs(attempt.settlement_record, record)
        self.assertIsNone(attempt.attempt)
        self.assertEqual(decode(self.disk), record)
