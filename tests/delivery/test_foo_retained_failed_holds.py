import asyncio
import sys
import unittest
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.retained_failed_holds import restore_detached_failed_holds
from uif.stokowski_cloudflare.retained_retry_holds import bind_retained_startup
try:
    from stokowski.orchestrator import Orchestrator
    from stokowski.pool import ConcurrencyPool
except ModuleNotFoundError:
    Orchestrator = ConcurrencyPool = None


class Attempt:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


@unittest.skipUnless(ConcurrencyPool is not None, "requires pinned Native Core")
class FailedHoldTests(TestCase):
    def setUp(self):
        self.calls = []
        async def reconcile(): self.calls.append("reconcile")
        async def retry(*args): self.calls.append("retry")
        self.owner = SimpleNamespace(project_name="UIF", _running=False, running={},
            claimed=set(), _slot_held=set(), _tasks={}, retry_attempts={}, _retry_timers={},
            pool=ConcurrencyPool(global_cap=1, per_project_caps={"UIF": 1}, paused={"UIF"}),
            _is_eligible=lambda *args: True,
            _dispatch=lambda *args: self.calls.append("dispatch"),
            _schedule_retry=lambda *args: self.calls.append("schedule"),
            _handle_retry=retry, _release_slot=lambda issue: self.owner._slot_held.remove(issue),
            _reconcile=reconcile)
        self.row = dict(issue_id="4d77dd5b-3953-471f-aecc-a0ba78deeef1", issue_identifier="UIF-1",
            attempt=7, state_name="investigate", status="failed", session_id="failed-session",
            error="feed acknowledgement lost",
            **{key: char * 64 for key, char in zip(("claim_sha256", "fence_sha256", "journal_sha256",
              "replay_fence_sha256", "owner_sha256", "workspace_sha256", "original_sha256"), "1234567")})

    def restore(self, verifier=lambda row: True):
        return restore_detached_failed_holds(self.owner, [self.row], project="UIF",
            run_attempt=Attempt, verify_failed=verifier)

    def test_restores_exact_failed_slot_without_any_effect(self):
        hold, = self.restore()
        attempt = self.owner.running[hold.issue_id]
        self.assertEqual((attempt.status, attempt.state_name, attempt.attempt), ("failed", "investigate", 7))
        self.assertTrue(attempt._uif_retained_recipient)
        self.assertEqual(self.owner.claimed, {hold.issue_id})
        self.assertEqual(self.owner._slot_held, {hold.issue_id})
        self.assertTrue(self.owner.pool.is_paused("UIF"))
        self.assertEqual(self.owner.pool.total_running(), 1)

    def test_explicit_none_attempt_is_preserved_but_missing_is_refused(self):
        row = self.row | {"attempt": None}
        hold, = restore_detached_failed_holds(self.owner, [row], project="UIF",
            run_attempt=Attempt, verify_failed=lambda _: True)
        self.assertIsNone(hold.attempt)
        self.assertIsNone(self.owner.running[hold.issue_id].attempt)
        another = SimpleNamespace(project_name="UIF", _running=False, running={}, claimed=set(),
            _slot_held=set(), _tasks={}, retry_attempts={}, _retry_timers={},
            pool=ConcurrencyPool(global_cap=1, per_project_caps={"UIF": 1}, paused={"UIF"}),
            _is_eligible=lambda *args: True, _dispatch=lambda *args: None,
            _schedule_retry=lambda *args: None, _handle_retry=lambda *args: None,
            _release_slot=lambda *args: None)
        with self.assertRaisesRegex(Hold, "scope"):
            restore_detached_failed_holds(another, [{key: value for key, value in row.items()
                                                     if key != "attempt"}], project="UIF",
                run_attempt=Attempt, verify_failed=lambda _: True)
        issue = SimpleNamespace(id=hold.issue_id)
        self.assertFalse(self.owner._is_eligible(issue))
        self.owner._dispatch(issue); self.owner._schedule_retry(issue)
        asyncio.run(self.owner._handle_retry(hold.issue_id)); self.owner._release_slot(hold.issue_id)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.owner.pool.total_running(), 1)

    def test_guards_leave_original_visible_and_do_not_run_cleanup(self):
        hold, = self.restore()
        attempt = self.owner.running[hold.issue_id]
        asyncio.run(self.owner._reconcile())
        self.assertEqual(self.calls, ["reconcile"])
        self.assertIs(self.owner.running[hold.issue_id], attempt)
        self.assertEqual(self.owner._slot_held, {hold.issue_id})

    def test_bad_or_unverified_rows_have_no_partial_effect(self):
        for row, verifier in ((self.row | {"status": "settling"}, lambda _: True),
                              (self.row, lambda _: False)):
            with self.subTest(row=row["status"]):
                with self.assertRaises(Hold):
                    restore_detached_failed_holds(self.owner, [row], project="UIF",
                        run_attempt=Attempt, verify_failed=verifier)
                self.assertFalse(self.owner.running)
                self.assertFalse(self.owner.claimed)
                self.assertFalse(self.owner._slot_held)
                self.assertEqual(self.owner.pool.total_running(), 0)

    def test_cold_owner_and_duplicate_requirements(self):
        self.owner.running["old"] = Attempt()
        with self.assertRaisesRegex(Hold, "not_cold"):
            self.restore()
        self.owner.running.clear()
        with self.assertRaisesRegex(Hold, "duplicate"):
            restore_detached_failed_holds(self.owner, [self.row, self.row], project="UIF",
                run_attempt=Attempt, verify_failed=lambda _: True)

    def test_slot_failure_rolls_back_before_any_owner_mutation(self):
        second = self.row | {"issue_id": "0b3491f1-eeaf-4933-95ee-aaa24993ad7f",
                             "issue_identifier": "UIF-3"}
        with self.assertRaisesRegex(Hold, "slot"):
            restore_detached_failed_holds(self.owner, [self.row, second], project="UIF",
                run_attempt=Attempt, verify_failed=lambda _: True)
        self.assertTrue(self.owner.pool.is_paused("UIF"))
        self.assertEqual(self.owner.pool.total_running(), 0)
        self.assertFalse(self.owner.running)

    def test_v2_requires_verifier_before_any_projection(self):
        retry = dict(issue_id="04c15ed4-5893-4561-a2f0-61970af302dd", issue_identifier="UIF-2",
            session_id=None, state_name=None, status=None, attempt=1, error="paused")
        record = {"schema": "uif.native-retained-startup/2", "project": "UIF",
                  "checkpoint_sha256": "b" * 64, "paused_projects": ["UIF"],
                  "retrying": [retry], "failed": [self.row]}
        async def cleanup(): pass
        self.owner._startup_cleanup = cleanup
        self.owner.pool.paused.clear()
        with patch("uif.stokowski_cloudflare.remote_authority.protected_record", return_value=record):
            bind = bind_retained_startup("/etc/uif/recovery.json", digest(record))
            bind_with_verifier = bind_retained_startup("/etc/uif/recovery.json", digest(record),
                                                       verify_failed=lambda row: True)
        with patch.dict(sys.modules, {"stokowski.models": SimpleNamespace(RetryEntry=SimpleNamespace,
                                                                             RunAttempt=Attempt)}):
            with self.assertRaisesRegex(Hold, "verifier"):
                bind(self.owner)
            self.assertFalse(self.owner.retry_attempts)
            self.assertFalse(self.owner.pool.paused)
            eligible, dispatch = self.owner._is_eligible, self.owner._dispatch
            self.owner.pool.per_project_caps["Other"] = 1
            with self.assertRaisesRegex(Hold, "retained_failed_pool"):
                bind_with_verifier(self.owner)
            self.assertFalse(self.owner.retry_attempts or self.owner.running or self.owner.claimed)
            self.assertIs(self.owner._is_eligible, eligible)
            self.assertIs(self.owner._dispatch, dispatch)
            del self.owner.pool.per_project_caps["Other"]
            self.owner.pool.global_cap = 0
            with self.assertRaisesRegex(Hold, "retained_failed_slot"):
                bind_with_verifier(self.owner)
            self.assertFalse(self.owner.retry_attempts or self.owner.running or self.owner.claimed)
            self.assertEqual(self.owner.pool.total_running(), 0)
            self.owner.pool.global_cap = 1
            bind_with_verifier(self.owner)
        self.assertIn(self.row["issue_id"], self.owner.running)

    def test_pinned_core_reconcile_retains_no_task_original_and_visits_settling(self):
        held = Attempt(issue_id=self.row["issue_id"], issue_identifier="UIF-1",
                       attempt=7, status="failed", state_name="investigate")
        held._uif_retained_recipient = True
        settling = Attempt(issue_id="04c15ed4-5893-4561-a2f0-61970af302dd",
                           issue_identifier="UIF-2", status="settling")
        seen = []
        class Client:
            async def fetch_issue_states_by_ids(self, issue_ids):
                seen.append(tuple(issue_ids)); return {held.issue_id: "In Progress"}
        owner = object.__new__(Orchestrator)
        owner.running, owner._tasks = {held.issue_id: held, settling.issue_id: settling}, {}
        owner._last_issues = {settling.issue_id: SimpleNamespace()}
        owner._ensure_linear_client = lambda: Client()
        owner.workflow = SimpleNamespace(config=SimpleNamespace(
            terminal_linear_states=lambda: [], active_linear_states=lambda: ["In Progress"],
            linear_states=SimpleNamespace(review="Review")))
        resumed = []
        async def resume(issue, attempt): resumed.append((issue, attempt))
        owner._resume_settlement = resume
        async def reconcile_and_drain():
            await Orchestrator._reconcile(owner)
            await asyncio.sleep(0)
        asyncio.run(reconcile_and_drain())
        self.assertEqual(seen, [(held.issue_id,)])
        self.assertEqual(resumed, [(owner._last_issues[settling.issue_id], settling)])
        self.assertIs(owner.running[held.issue_id], held)
        self.assertIs(owner.running[settling.issue_id], settling)
