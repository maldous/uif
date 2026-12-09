import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import sys
from uif.handoff_store import digest

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.retained_retry_holds import restore_detached_retry_holds, bind_retained_startup


class RetainedRetryTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        async def handle(*args, **kwargs):
            self.calls.append("handle")
        self.owner = SimpleNamespace(project_name="UIF", _running=False, retry_attempts={},
            running={}, _retry_timers={}, claimed=set(),
            _is_eligible=lambda *a, **k: True,
            _dispatch=lambda *a, **k: self.calls.append("dispatch"),
            _schedule_retry=lambda *a, **k: self.calls.append("schedule"),
            _handle_retry=handle)
        self.row = dict(issue_id="4d77dd5b-3953-471f-aecc-a0ba78deeef1", issue_identifier="UIF-1",
            session_id=None, state_name=None, status=None, attempt=110, error="paused")

    def restore(self, rows=None):
        return restore_detached_retry_holds(self.owner, [self.row] if rows is None else rows,
            project="UIF", retry_entry=SimpleNamespace)

    def test_restored_hold_has_no_claim_timer_or_dispatch(self):
        hold, = self.restore()
        issue = SimpleNamespace(id=hold.issue_id)
        row = self.owner.retry_attempts[hold.issue_id]
        self.assertEqual((row.attempt, row.error, row.due_at_ms), (110, "paused", 0))
        self.assertFalse(self.owner._is_eligible(issue))
        self.owner._dispatch(issue)
        self.owner._schedule_retry(issue)
        asyncio.run(self.owner._handle_retry(issue.id))
        self.assertEqual(self.calls, [])
        self.assertFalse(self.owner._retry_timers)
        self.assertFalse(self.owner.claimed)

    def test_unrelated_issue_keeps_existing_behavior(self):
        self.restore()
        issue = SimpleNamespace(id="other")
        self.assertTrue(self.owner._is_eligible(issue))
        self.owner._dispatch(issue)
        self.owner._schedule_retry(issue)
        asyncio.run(self.owner._handle_retry(issue.id))
        self.assertEqual(self.calls, ["dispatch", "schedule", "handle"])

    def test_refusals_do_not_partially_mutate_owner(self):
        for rows in ([self.row, self.row], [self.row | {"error": "running"}]):
            with self.assertRaises(Hold):
                self.restore(rows)
            self.assertFalse(self.owner.retry_attempts)
        self.owner._running = True
        with self.assertRaisesRegex(Hold, "not_cold"):
            self.restore()


    def test_startup_restores_holds_and_does_not_delete_checkpoint(self):
        self.owner.pool = SimpleNamespace(total_running=lambda: 0,
            pause=lambda name: self.calls.append(("paused", name)))

        async def cleanup():
            self.calls.append("ordinary cleanup")

        self.owner._startup_cleanup = cleanup
        record = {"schema": "uif.native-retained-startup/1", "project": "UIF",
                  "checkpoint_sha256": "b" * 64, "paused_projects": ["UIF", "OffMenu"],
                  "retrying": [self.row]}
        with patch("uif.stokowski_cloudflare.remote_authority.protected_record", return_value=record):
            with self.assertRaisesRegex(Hold, "binding"):
                bind_retained_startup("/etc/uif/recovery.json", "f" * 64)
            bind = bind_retained_startup("/etc/uif/recovery.json", digest(record))
        with patch.dict(sys.modules, {"stokowski.models": SimpleNamespace(RetryEntry=SimpleNamespace)}):
            bind(self.owner)
        self.assertIn(self.row["issue_id"], self.owner.retry_attempts)
        asyncio.run(self.owner._startup_cleanup())
        self.assertEqual(self.calls, [("paused", "UIF"), ("paused", "OffMenu")])
        self.assertIs(self.owner._startup_cleanup, cleanup)
