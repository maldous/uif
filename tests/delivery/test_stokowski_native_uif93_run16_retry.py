"""Qualification for the approved one-time UIF-93 run 16 native retry."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif import stokowski_native_uif93_run16_retry as retry


try:
    from stokowski import (
        config,
        models,
        orchestrator as native_orchestrator,
        publication as native_publication,
    )
except ImportError:
    config = models = native_orchestrator = native_publication = None


@unittest.skipIf(native_publication is None, "requires the retained native Core fixture")
class ExactArchiveTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.state = self.workspace / ".stokowski"
        self.state.mkdir()
        self.payload = b'{"fixture":"original"}\n'
        self.digest = retry._digest(self.payload)
        self.publication = SimpleNamespace(
            _EVIDENCE_FILE_LIMIT=4096,
            _open_scoped_directory=native_publication._open_scoped_directory,
            _read_regular_bytes=native_publication._read_regular_bytes,
        )

    def test_hard_link_preserves_exact_original_and_is_idempotent(self):
        source = self.state / "settlement.json"
        archive = Path("archived-settlement.json")
        source.write_bytes(self.payload)

        retry._archive_pinned(self.publication, self.workspace, Path(source.name), archive, self.digest)
        first = source.stat()
        retained = (self.state / archive).stat()
        self.assertEqual((first.st_dev, first.st_ino), (retained.st_dev, retained.st_ino))
        retry._archive_pinned(self.publication, self.workspace, Path(source.name), archive, self.digest)
        self.assertEqual((self.state / archive).read_bytes(), self.payload)

    def test_existing_separate_archive_is_refused(self):
        (self.state / "settlement.json").write_bytes(self.payload)
        (self.state / "archived-settlement.json").write_bytes(self.payload)
        with self.assertRaisesRegex(RuntimeError, "hard link"):
            retry._archive_pinned(
                self.publication,
                self.workspace,
                Path("settlement.json"),
                Path("archived-settlement.json"),
                self.digest,
            )


@unittest.skipIf(native_publication is None, "requires the retained native Core fixture")
class FixtureInstallation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.state = self.workspace / ".stokowski"
        self.state.mkdir()
        self.issue = SimpleNamespace(
            id=retry.ISSUE_ID,
            identifier=retry.ISSUE,
            title="fixture",
            state="Blocked",
            blocked_by=[],
        )
        self.active_issue = SimpleNamespace(**{**self.issue.__dict__, "state": "In Progress"})
        self.source = {
            "phase": "prepared",
            "issue_id": retry.ISSUE_ID,
            "run": 15,
            "scope_sha256": retry.SCOPE_SHA256,
            "human_context_sha256": "fixture-context",
        }
        self.candidate = {
            "archive": str(retry.EVIDENCE),
            "candidate": retry.CANDIDATE,
            "run": retry.RUN,
        }
        self.record = {
            "issue_id": retry.ISSUE_ID,
            "kind": "checkpoint-receiving",
            "state": retry.STAGE,
            "run": retry.RUN,
            "origin_gate": retry.GATE,
            "phase": "complete",
            "receiving": {
                "purpose": retry.RECEIVING_PURPOSE,
                "candidate": self.candidate,
                "human_context_sha256": "fixture-context",
            },
            "receiving_readback": {"id": "receiving", "sha256": "fixture"},
            "receiving_state_readback": "In Progress",
            "rework_body": "receiving marker",
            "original_settlement": {"session_id": retry.SESSION_ID},
            "uif93_retry": {
                "schema": retry.RETRY_SCHEMA,
                "attempt": retry.ATTEMPT,
                "candidate": retry.CANDIDATE,
                "phase": "admitted",
            },
        }
        self.native_dispatch_calls = []
        self.native_recover = AsyncMock(return_value="native-recover")
        self.native_settle = AsyncMock(return_value=True)
        self.native_run = AsyncMock(return_value="runner-result")

        native_recover = self.native_recover
        native_settle = self.native_settle
        native_dispatch_calls = self.native_dispatch_calls

        class FixtureOrchestrator:
            async def _recover_checkpoint_review(owner, issue, comments, tracking, gate, *, revalidate=False):
                return await native_recover(issue, comments, tracking, gate, revalidate=revalidate)

            async def _settle_checkpoint_receiving(owner, issue, attempt):
                return await native_settle(issue, attempt)

            def _delivery_authority(owner, role):
                return {**owner.cfg.delivery, **role}

            def _is_eligible(owner, issue, *, retry_entry=None):
                return issue.id not in owner.running and issue.id not in owner.claimed

            def _dispatch(owner, issue, attempt_num=None):
                native_dispatch_calls.append((issue.id, attempt_num))
                owner.claimed.add(issue.id)
                attempt = models.RunAttempt(
                    issue.id,
                    issue.identifier,
                    attempt=attempt_num,
                    state_name=retry.STAGE,
                )
                owner.running[issue.id] = attempt
                owner._tasks[issue.id] = asyncio.current_task()

            def _schedule_retry(owner, issue, attempt_num, delay_ms, error=None):
                owner.scheduled.append((attempt_num, delay_ms, error))

            def _save_settlement(owner, issue, record):
                owner.saved_records.append(record.copy())
                owner.save_callback(issue, record)

            def _new_settlement(owner, issue, attempt, event=None, kind="worker"):
                record = {
                    "issue_id": issue.id,
                    "kind": kind,
                    "state": attempt.state_name,
                    "run": owner._issue_state_runs[issue.id],
                    "attempt": attempt.attempt,
                    "event": event,
                }
                attempt.settlement_record = record
                owner._save_settlement(issue, record)
                return record

            async def _prepare_working_source(owner, path, issue, comments):
                owner.prepared_comments = comments
                return owner.source

        self.owner = FixtureOrchestrator()
        self.owner.project_name = "OffMenu"
        self.owner.running = {}
        self.owner.claimed = set()
        self.owner.retry_attempts = {}
        self.owner._tasks = {}
        self.owner._slot_held = set()
        self.owner._pending_gates = {self.issue.id: retry.GATE}
        self.owner._issue_current_state = {self.issue.id: retry.GATE}
        self.owner._issue_state_runs = {self.issue.id: retry.RUN}
        self.owner.scheduled = []
        self.owner.saved_records = []
        self.owner.save_callback = self.save
        self.owner.prepared_comments = None
        self.owner.source = self.source
        self.owner.current = self.issue
        self.owner.comments = []
        self.owner.pool = None
        self.owner.cfg = SimpleNamespace(
            claude=config.ClaudeConfig(permission_mode="plan"),
            delivery={"repo": retry.REPOSITORY, "base": retry.BASE},
            linear_states=SimpleNamespace(active="In Progress", blocked="Blocked"),
            terminal_linear_states=Mock(return_value=["Done", "Canceled", "Duplicate"]),
        )
        self.owner._workflow_name_for = Mock(return_value="default")
        self.owner._states_for = Mock(return_value={
            retry.GATE: SimpleNamespace(type="gate", allow_approval=False),
            retry.STAGE: SimpleNamespace(
                type="agent", runner="codex", permission_mode="plan", publication=None),
        })
        self.owner._management_context = Mock(return_value="fixture-management")
        self.owner._has_slot = Mock(return_value=(True, None))
        self.owner._settlement_path = Mock(return_value=self.workspace)
        self.owner._publication_current_issue = AsyncMock(side_effect=lambda *_: self.owner.current)
        self.owner._publication_comments = AsyncMock(side_effect=lambda *_: self.owner.comments.copy())
        self.owner._native_stage_custody_contract = Mock(return_value={"fixture": True})
        self.owner._delivery_tracking = Mock(side_effect=lambda value: value)
        self.owner._release_slot = Mock(side_effect=lambda issue_id: self.owner._slot_held.discard(issue_id))

        self.publication = SimpleNamespace(
            BINDING=Path("review-binding.json"),
            WORKING_SOURCE=Path("working-source.json"),
            INTENT_MARKER="<!-- stokowski:publication-intent ",
            _EVIDENCE_FILE_LIMIT=4 * 1024 * 1024,
            read=Mock(side_effect=lambda *_: self.record),
            checkpoint_receiving_candidate=Mock(return_value={"native": True}),
            human_context=Mock(return_value="fixture-context"),
            scope=Mock(return_value=retry.SCOPE_SHA256),
            _read_working_source=Mock(return_value=self.source),
        )
        self.orchestrator = SimpleNamespace(
            Orchestrator=FixtureOrchestrator,
            run_turn=self.native_run,
            state_key=lambda value: value.lower().replace(" ", "-"),
        )
        self.parse_tracking = Mock(side_effect=lambda comments: {"fixture": comments[-1]["id"]}
                                   if comments else None)
        retry.install_uif93_run16_retry(
            self.orchestrator, self.publication, self.parse_tracking)

    def save(self, issue, record):
        self.record = record
        self.publication.read.side_effect = lambda *_: self.record

    def receiving_comments(self):
        return [{"id": "receiving", "body": "receiving marker", "createdAt": "2026-12-03T04:00:00Z"}]

    async def test_receiver_readback_requires_exact_latest_marker(self):
        comments = self.receiving_comments()
        self.record["receiving_readback"]["sha256"] = retry._digest("receiving marker")
        self.owner._delivery_tracking = Mock(
            side_effect=lambda parsed: parsed)
        self.parse_tracking.side_effect = lambda rows: {
            "id": rows[-1]["id"], "body": rows[-1]["body"]
        } if rows else None

        self.assertTrue(retry._receiver_matches(
            self.publication,
            self.parse_tracking,
            self.owner,
            self.active_issue,
            comments,
            self.record,
        ))
        changed = [{**comments[0], "body": "newer or changed marker"}]
        self.assertFalse(retry._receiver_matches(
            self.publication,
            self.parse_tracking,
            self.owner,
            self.active_issue,
            changed,
            self.record,
        ))

    async def test_recovery_registers_exact_receiver_without_linear_or_publication_effect(self):
        tracking = {
            "type": "gate",
            "state": retry.GATE,
            "status": "waiting",
            "run": retry.RUN,
            "context": "fixture-management",
        }
        original = {"fixture": "original"}
        self.record = original
        self.publication.read.side_effect = lambda *_: self.record
        self.owner.comments = [{"id": "gate"}]
        self.owner._begin_checkpoint_receiving = Mock(return_value=True)
        self.owner._delivery_tracking = Mock(return_value=tracking)
        with (
            patch.object(retry, "_pinned_json", return_value=original),
            patch.object(retry, "_source_records"),
            patch.object(retry, "_original_matches", return_value=True),
            patch.object(retry, "_candidate_observation", return_value=self.candidate),
            patch.object(retry, "_archive_pinned") as archive,
        ):
            result = await self.owner._recover_checkpoint_review(
                self.issue, self.owner.comments, tracking, retry.GATE)

        self.assertTrue(result)
        self.owner._begin_checkpoint_receiving.assert_called_once()
        self.assertEqual(archive.call_count, 2)
        self.native_recover.assert_not_awaited()

    async def test_wrong_owner_holds_and_other_issue_delegates_unchanged(self):
        tracking = {
            "type": "gate", "state": retry.GATE, "status": "waiting",
            "run": retry.RUN, "context": "fixture-management",
        }
        self.owner.project_name = "UIF"
        with patch.object(retry, "_pinned_json") as read:
            self.assertFalse(await self.owner._recover_checkpoint_review(
                self.issue, [], tracking, retry.GATE))
        read.assert_not_called()

        other = SimpleNamespace(id="other", identifier="UIF-1")
        result = await self.owner._recover_checkpoint_review(other, [], {}, retry.GATE)
        self.assertEqual(result, "native-recover")
        self.native_recover.assert_awaited_once()

    async def test_wrong_run_and_gate_delegate_without_special_receiving_effects(self):
        wrong_run = {
            "type": "gate", "state": retry.GATE, "status": "waiting",
            "run": retry.RUN + 1, "context": "fixture-management",
        }
        self.assertEqual(
            await self.owner._recover_checkpoint_review(
                self.issue, [], wrong_run, retry.GATE),
            "native-recover",
        )
        self.assertEqual(
            await self.owner._recover_checkpoint_review(
                self.issue, [], {}, "another-gate"),
            "native-recover",
        )
        self.assertEqual(self.native_recover.await_count, 2)

    async def test_changed_candidate_never_registers_or_archives_receiver(self):
        tracking = {
            "type": "gate", "state": retry.GATE, "status": "waiting",
            "run": retry.RUN, "context": "fixture-management",
        }
        original = {"fixture": "original"}
        self.owner.comments = [{"id": "gate"}]
        self.owner._delivery_tracking = Mock(return_value=tracking)
        self.owner._begin_checkpoint_receiving = Mock(return_value=True)
        with (
            patch.object(retry, "_pinned_json", return_value=original),
            patch.object(retry, "_source_records"),
            patch.object(retry, "_original_matches", return_value=True),
            patch.object(
                retry,
                "_candidate_observation",
                side_effect=ValueError("candidate changed"),
            ),
            patch.object(retry, "_archive_pinned") as archive,
        ):
            with self.assertRaisesRegex(ValueError, "candidate changed"):
                await self.owner._recover_checkpoint_review(
                    self.issue, self.owner.comments, tracking, retry.GATE)

        archive.assert_not_called()
        self.owner._begin_checkpoint_receiving.assert_not_called()

    async def test_receiving_settlement_persists_one_admitted_retry(self):
        self.record["phase"] = "transition"
        self.record.pop("uif93_retry")
        attempt = models.RunAttempt(
            self.issue.id, self.issue.identifier, state_name=retry.STAGE, status="settling")
        attempt.settlement_record = self.record
        self.owner.running[self.issue.id] = attempt
        self.owner.claimed.add(self.issue.id)
        self.owner._tasks[self.issue.id] = asyncio.current_task()

        async def settle(_, __):
            authority = self.owner._delivery_authority(None)
            observed = self.publication.checkpoint_receiving_candidate(
                self.workspace,
                self.issue,
                retry.RUN,
                authority,
                retry.EVIDENCE,
            )
            self.assertEqual(observed, self.candidate)
            self.owner.current = self.active_issue
            self.record["receiving_state_readback"] = "In Progress"
            return True

        self.native_settle.side_effect = settle
        with patch.object(retry, "_candidate_observation", return_value=self.candidate):
            self.assertTrue(await self.owner._settle_checkpoint_receiving(self.issue, attempt))

        self.assertEqual(self.record["uif93_retry"]["phase"], "admitted")
        self.assertEqual(self.record["uif93_retry"]["attempt"], 1)
        self.assertTrue(self.owner.saved_records)

    async def test_dispatch_persists_launch_intent_and_never_replays_unknown_start(self):
        self.owner.current = self.active_issue
        self.owner._pending_gates.clear()
        self.owner._issue_current_state[self.issue.id] = retry.STAGE
        self.owner._slot_held.add(self.issue.id)
        with patch.object(retry, "_candidate_observation", return_value=self.candidate):
            self.owner._dispatch(self.active_issue)

        self.assertEqual(self.record["uif93_retry"]["phase"], "launch-started")
        self.assertEqual(self.native_dispatch_calls, [(self.issue.id, 1)])
        self.owner.running.clear()
        self.owner._tasks.clear()
        self.owner.claimed.clear()
        self.owner._slot_held.add(self.issue.id)
        self.assertFalse(self.owner._is_eligible(self.active_issue))
        self.owner._dispatch(self.active_issue)
        self.assertEqual(self.native_dispatch_calls, [(self.issue.id, 1)])
        self.owner._release_slot.assert_called()

    async def test_predispatch_failure_releases_only_the_reserved_slot(self):
        self.owner.current = self.active_issue
        self.owner._pending_gates.clear()
        self.owner._issue_current_state[self.issue.id] = retry.STAGE
        self.owner._slot_held.add(self.issue.id)
        with patch.object(
            retry, "_candidate_observation", side_effect=ValueError("candidate changed")
        ):
            with self.assertRaisesRegex(ValueError, "candidate changed"):
                self.owner._dispatch(self.active_issue)

        self.assertNotIn(self.issue.id, self.owner._slot_held)
        self.assertNotIn(self.issue.id, self.owner.claimed)
        self.assertEqual(self.native_dispatch_calls, [])
        self.assertEqual(self.record["uif93_retry"]["phase"], "admitted")

        self.owner._slot_held.add(self.issue.id)
        self.owner.save_callback = Mock(side_effect=OSError("receipt unavailable"))
        with patch.object(
            retry, "_candidate_observation", return_value=self.candidate
        ):
            with self.assertRaisesRegex(OSError, "receipt unavailable"):
                self.owner._dispatch(self.active_issue)

        self.assertNotIn(self.issue.id, self.owner._slot_held)
        self.assertNotIn(self.issue.id, self.owner.claimed)
        self.assertEqual(self.native_dispatch_calls, [])

    async def test_real_core_bookkeeping_retires_failed_claim_but_keeps_no_replay(self):
        self.owner.current = self.active_issue
        self.owner._pending_gates.clear()
        self.owner._issue_current_state[self.issue.id] = retry.STAGE
        self.owner._slot_held.add(self.issue.id)
        self.record["uif93_retry"]["phase"] = "launch-started"
        attempt = models.RunAttempt(
            self.issue.id,
            self.issue.identifier,
            attempt=1,
            workspace_path=str(self.workspace),
            state_name=retry.STAGE,
            status="failed",
        )
        self.owner.running[self.issue.id] = attempt
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        self.owner.claimed.add(self.issue.id)
        for name in (
            "total_input_tokens",
            "total_output_tokens",
            "total_cache_creation_tokens",
            "total_cache_read_tokens",
            "total_tokens",
            "total_cost_usd",
            "total_tool_calls",
            "total_seconds_running",
        ):
            setattr(self.owner, name, 0)
        self.owner._last_session_ids = {}
        self.owner._last_completed_at = {}

        native_orchestrator.Orchestrator._finish_worker_bookkeeping(
            self.owner, self.active_issue, attempt)
        self.assertIn(self.issue.id, self.owner.claimed)
        self.owner._schedule_retry(
            self.active_issue, attempt_num=2, delay_ms=10_000, error="fixture")

        self.assertNotIn(self.issue.id, self.owner.claimed)
        self.assertEqual(self.owner.scheduled, [])
        self.assertEqual(self.record["uif93_retry"]["phase"], "launch-started")
        self.assertFalse(self.owner._is_eligible(self.active_issue))

    async def test_worker_settlement_atomically_retains_launch_receipt(self):
        self.owner.current = self.active_issue
        self.owner._pending_gates.clear()
        self.owner._issue_current_state[self.issue.id] = retry.STAGE
        self.record["uif93_retry"]["phase"] = "launch-started"
        attempt = models.RunAttempt(
            self.issue.id,
            self.issue.identifier,
            attempt=1,
            workspace_path=str(self.workspace),
            state_name=retry.STAGE,
            status="succeeded",
        )
        self.owner.running[self.issue.id] = attempt
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        self.owner.claimed.add(self.issue.id)

        result = self.owner._new_settlement(
            self.active_issue, attempt, event="complete")

        self.assertEqual(result["kind"], "worker")
        self.assertEqual(
            result["uif93_retry_launch"]["candidate"], retry.CANDIDATE)
        self.assertEqual(
            result["uif93_retry_launch"]["phase"], "launch-started")

    async def test_other_issue_dispatch_is_unmodified(self):
        other = SimpleNamespace(id="other", identifier="UIF-1")
        self.owner._dispatch(other)
        self.assertEqual(self.native_dispatch_calls, [("other", None)])

    async def test_future_uif93_stage_attempt_one_delegates_unchanged(self):
        attempt = models.RunAttempt(
            self.issue.id,
            self.issue.identifier,
            attempt=1,
            workspace_path=str(self.workspace),
            state_name="independent-review",
        )
        result = await self.orchestrator.run_turn(
            "codex",
            config.ClaudeConfig(permission_mode="plan"),
            config.HooksConfig(),
            "prompt",
            self.workspace,
            self.active_issue,
            attempt,
        )

        self.assertEqual(result, "runner-result")
        self.assertEqual(
            self.native_run.await_args.args[1].permission_mode, "plan")

    async def test_exact_attempt_enters_workspace_write_after_fresh_readback(self):
        attempt = models.RunAttempt(
            self.issue.id,
            self.issue.identifier,
            attempt=1,
            workspace_path=str(self.workspace),
            state_name=retry.STAGE,
        )
        self.owner.current = self.active_issue
        self.owner.comments = self.receiving_comments()
        self.owner.running[self.issue.id] = attempt
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        self.owner.claimed.add(self.issue.id)
        self.owner._slot_held.add(self.issue.id)
        self.owner._pending_gates.clear()
        self.owner._issue_current_state[self.issue.id] = retry.STAGE
        self.record["uif93_retry"]["phase"] = "launch-started"
        with (
            patch.object(retry, "WORKSPACE", self.workspace),
            patch.object(retry, "_receiver_matches", return_value=True),
            patch.object(retry, "_comment", return_value={"id": retry.REWORK_COMMENT}),
            patch.object(retry, "_source_records", return_value=(self.source, {})),
            patch.object(retry, "_candidate_observation", return_value=self.candidate),
        ):
            prepared = await self.owner._prepare_working_source(
                self.workspace, self.active_issue, self.owner.comments)
            self.assertEqual(prepared, self.source)
            result = await self.orchestrator.run_turn(
                "codex",
                config.ClaudeConfig(permission_mode="plan"),
                config.HooksConfig(),
                "prompt",
                self.workspace,
                self.active_issue,
                attempt,
            )

        self.assertEqual(result, "runner-result")
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "auto")

    async def test_changed_candidate_refuses_before_runner(self):
        attempt = models.RunAttempt(
            self.issue.id,
            self.issue.identifier,
            attempt=1,
            workspace_path=str(self.workspace),
            state_name=retry.STAGE,
        )
        self.owner.current = self.active_issue
        self.owner.comments = self.receiving_comments()
        self.owner.running[self.issue.id] = attempt
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        self.owner.claimed.add(self.issue.id)
        self.owner._slot_held.add(self.issue.id)
        self.owner._pending_gates.clear()
        self.owner._issue_current_state[self.issue.id] = retry.STAGE
        self.record["uif93_retry"]["phase"] = "launch-started"
        observations = [self.candidate, ValueError("candidate changed")]
        with (
            patch.object(retry, "WORKSPACE", self.workspace),
            patch.object(retry, "_receiver_matches", return_value=True),
            patch.object(retry, "_comment", return_value={"id": retry.REWORK_COMMENT}),
            patch.object(retry, "_source_records", return_value=(self.source, {})),
            patch.object(retry, "_candidate_observation", side_effect=observations),
        ):
            await self.owner._prepare_working_source(
                self.workspace, self.active_issue, self.owner.comments)
            with self.assertRaisesRegex(ValueError, "candidate changed"):
                await self.orchestrator.run_turn(
                    "codex",
                    config.ClaudeConfig(permission_mode="plan"),
                    config.HooksConfig(),
                    "prompt",
                    self.workspace,
                    self.active_issue,
                    attempt,
                )
        self.native_run.assert_not_awaited()
