import asyncio
from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, patch

from uif.handoff_store import decode, digest, wire
from uif.native_model_adapter import TurnKey, UnconfirmedTurn
from uif.stokowski_native_guarded_review import GuardedNativeReviewRequest
from uif.stokowski_native_provider_runner import NativeStage
from uif.stokowski_native_review_retry import (
    RETRY_READY,
    install_native_review_retry_prologue,
    new_native_review_retry_intent,
    read_native_review_retry,
    restore_native_review_retry_pending,
    resume_native_review_retry,
    retain_native_review_retry,
    retain_native_review_retry_request,
)

try:
    from stokowski import orchestrator as installed
    from stokowski import publication
except ModuleNotFoundError as exc:
    if exc.name != "stokowski":
        raise
    installed = publication = None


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
        attach = self.worker(dict(record), 1)
        restore_native_review_retry_pending(attach, record)
        self.assertEqual(attach.status, "settling")
        superseded = self.worker({**record, "guarded_review_request": {"new": True}}, 1)
        with self.assertRaises(UnconfirmedTurn):
            restore_native_review_retry_pending(superseded, record)

    async def test_prologue_protects_exact_retry_but_not_unrelated_worker(self):
        self.certify()
        record = decode(self.disk)
        calls = []
        operation = self

        class FixtureCore:
            async def _run_worker(owner, issue, attempt):
                if getattr(owner, "commit_guarded", False):
                    stage = replace(operation.stage, attempt=1)
                    binding = {**operation.binding, "invocation": "b" * 32}
                    intent = new_native_review_retry_intent(
                        owner, issue, attempt, stage, publication, binding,
                        retained_author=operation.author, expected_record=record,
                    )
                    attempt.settlement_record = intent
                    request = replace(
                        operation.request,
                        turn=replace(operation.request.turn, attempt=1, invocation="b" * 32),
                        checkpoint_sha256=sha256(operation.checkpoint).hexdigest(),
                    )
                    retain_native_review_retry_request(
                        owner, issue, attempt, stage, publication, intent, asdict(request),
                        expected_record=record, expected_checkpoint=operation.checkpoint,
                    )
                    await owner._publish_run_report(issue, attempt, None, attempt.state_name)
                    return
                attempt.settlement_record = {"phase": "transition"}
                owner._save_settlement(issue, attempt.settlement_record)
                await owner._publish_run_report(issue, attempt, None, attempt.state_name)
                await owner._hold_prelaunch_input(issue, None)
                await owner._on_worker_exit(issue, attempt)

            def _save_settlement(self, issue, intent):
                calls.append("save")
                if getattr(self, "commit_guarded", False):
                    operation.save(issue, intent)

            async def _publish_run_report(self, *args):
                calls.append("report")

            async def _hold_prelaunch_input(self, *args):
                calls.append("hold")

            async def _on_worker_exit(self, *args):
                calls.append("exit")

        publication = SimpleNamespace(
            _open_scoped_directory=lambda *_: os.open("/", os.O_RDONLY | os.O_DIRECTORY),
            _read_regular_bytes=lambda *args, **kwargs: self.disk,
            scope=lambda _: self.stage.scope_sha256,
        )
        self.assertTrue(install_native_review_retry_prologue(SimpleNamespace(Orchestrator=FixtureCore), publication))
        owner = FixtureCore()
        owner.__dict__.update({key: value for key, value in vars(self.owner).items()
                               if key not in {"_save_settlement", "_on_worker_exit"}})
        self.owner = owner
        attempt = self.worker(None, 1)
        self.own(attempt)
        await owner._run_worker(self.issue, attempt)
        self.assertEqual(calls, [])
        self.assertEqual(attempt.settlement_record, record)
        self.assertEqual((attempt.status, attempt.attempt), ("settling", None))
        self.assertEqual(decode(self.disk), record)

        owner.project_name = "OffMenu"
        unrelated = self.worker(None, 1)
        self.own(unrelated)
        await owner._run_worker(self.issue, unrelated)
        self.assertEqual(calls, ["save", "report", "hold", "exit"])
        self.assertEqual(decode(self.disk), record)

        calls.clear()
        owner.project_name = "UIF"
        owner.commit_guarded = True
        successor = self.worker(None, 1)
        self.own(successor)
        await owner._run_worker(self.issue, successor)
        self.assertEqual(calls, ["save", "report"])
        self.assertEqual(decode(self.disk)["guarded_review_request"]["turn"]["attempt"], 1)
        self.assertEqual(successor.attempt, 1)


@skipUnless(installed is not None, "Requires the installed Native Core prologue")
class InstalledRetryPrologueTests(IsolatedAsyncioTestCase):
    async def test_real_checkpoint_failure_and_cancellation_keep_certified_marker(self):
        path = Path(self.enterContext(TemporaryDirectory()))
        issue = SimpleNamespace(id="issue", identifier="UIF-1359", title="Fixture",
                               description="Test certified retry", state="In Progress")
        step = "independent-review"
        scope = publication.scope(issue)
        old_turn = TurnKey(issue.id, step, 3, 0, "1" * 32, "codex", "fixture")
        request = GuardedNativeReviewRequest(old_turn, scope, "2" * 64, "3" * 64, "4" * 64,
                                             "5" * 64, "6" * 40, "author", "7" * 64, "8" * 64, "9" * 64)
        record = {
            "issue_id": issue.id, "identifier": issue.identifier, "state": step, "attempt": None,
            "kind": "worker", "run": 3, "scope_sha256": scope, "phase": RETRY_READY,
            "original_status": "failed", "provider_outcome": "not-invoked",
            "provider_intent": {"invocation": old_turn.invocation, "role": "review"},
            "guarded_review_request": asdict(request), "guarded_review_no_fork_sha256": "a" * 64,
            "guarded_review_retry": {"schema": "uif.guarded-native-review-retry/1",
                                     "next_attempt": 1, "request_sha256": digest(asdict(request))},
        }
        settlement = Path(".stokowski/settlement.json")
        publication.save(path, settlement, record)

        publish_report = AsyncMock()

        class FixtureCore(installed.Orchestrator):
            _publish_run_report = publish_report

        site = SimpleNamespace(Orchestrator=FixtureCore)
        self.assertTrue(install_native_review_retry_prologue(site, publication))
        worker = FixtureCore._run_worker
        self.assertTrue(install_native_review_retry_prologue(site, publication))
        self.assertIs(FixtureCore._run_worker, worker)
        owner = object.__new__(FixtureCore)
        owner.project_name = "UIF"
        config = SimpleNamespace(
            tracker=SimpleNamespace(project_slug="fixture"), active_linear_states=lambda: ("In Progress",),
            terminal_linear_states=lambda: ("Done",), workspace=SimpleNamespace(resolved_root=lambda: path),
            claude=None, hooks=None, agent_env=dict, linear_states=SimpleNamespace(todo="Todo"),
        )
        owner.workflow = SimpleNamespace(config=config)
        owner._ensure_linear_client = lambda: SimpleNamespace(fetch_issue=AsyncMock(return_value=issue))
        owner._states_for = lambda *_: {
            step: SimpleNamespace(runner="codex", hooks=None, publication={"role": "review"},
                                  admission_review=False),
        }
        owner._settlement_path = lambda *_: path
        owner._publication_current_issue = AsyncMock(return_value=issue)
        owner._publication_comments = AsyncMock(return_value=[])
        owner._delivery_authority = lambda value: value
        owner._issue_current_state, owner._issue_state_runs = {issue.id: step}, {issue.id: 3}
        owner.claimed, owner._slot_held, owner._pending_gates, owner.pool = {issue.id}, {issue.id}, {}, None
        workspace = self.enterContext(patch.object(installed, "ensure_workspace", new_callable=AsyncMock))
        self.enterContext(patch.object(installed, "merge_state_config", return_value=(None, None)))
        self.enterContext(patch.object(installed.artifacts_mod, "prepare", return_value=path))
        self.enterContext(patch.object(installed.report_mod, "discard"))
        self.enterContext(patch.object(publication, "source_free_clean", return_value=False))
        checkpoint = self.enterContext(patch.object(publication, "checkpoint", side_effect=RuntimeError("fixture refused")))
        run_turn = self.enterContext(patch.object(installed, "run_turn", new_callable=AsyncMock))
        cancelled = asyncio.Event()

        async def stall(*_args):
            cancelled.set()
            await asyncio.Future()

        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                attempt = installed.RunAttempt(issue_id=issue.id, issue_identifier=issue.identifier,
                                               state_name=step, attempt=1)
                owner.running = {issue.id: attempt}
                workspace.reset_mock()
                workspace.return_value = SimpleNamespace(path=path)
                workspace.side_effect = stall if cancel else None
                task = asyncio.create_task(owner._run_worker(issue, attempt))
                owner._tasks = {issue.id: task}
                if cancel:
                    await asyncio.wait_for(cancelled.wait(), 2)
                    task.cancel()
                await asyncio.wait_for(task, 2)
                self.assertEqual((attempt.status, attempt.attempt), ("settling", None))
                self.assertEqual(publication.read(path, settlement), record)
                self.assertIs(owner.running[issue.id], attempt)
                self.assertIs(owner._tasks[issue.id], task)
                self.assertEqual(attempt.settlement_record, record)
        checkpoint.assert_called_once()
        publish_report.assert_not_awaited()
        run_turn.assert_not_awaited()
