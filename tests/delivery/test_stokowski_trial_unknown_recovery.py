from hashlib import sha256
import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from uif.stokowski_trial_unknown_recovery import ISSUE_ID, OPERATION, SCOPE_SHA256, retain_unknown_trial_assessment


class TrialUnknownRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_archive_is_exact_idempotent_and_leaves_original_held_after_interruption(self):
        row = {"issue_id": ISSUE_ID, "scope_sha256": SCOPE_SHA256, "run": 6, "state": "assess", "phase": "report-unknown",
               "report_posted": False, "provider_intent": {"invocation": OPERATION}}
        raw = json.dumps(row, indent=3).encode() + b"\n"
        expected = sha256(raw).hexdigest()
        with TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            record = workspace / "settlement.json"
            record.write_bytes(raw)
            archived = {}

            def retain(*args, context, **kwargs):
                encoded = json.dumps(context, sort_keys=True).encode()
                pin = sha256(encoded).hexdigest()
                archived.setdefault(pin, encoded)
                return pin

            publication = SimpleNamespace(
                _open_scoped_directory=lambda *_: os.open(workspace, os.O_RDONLY),
                _read_regular_bytes=lambda *_a, **_kw: record.read_bytes(),
                retain_stage_evidence=retain,
            )
            owner = AsyncMock(side_effect=[None, None, RuntimeError("owner changed after archive")])
            with self.assertRaisesRegex(RuntimeError, "owner changed"):
                await retain_unknown_trial_assessment(publication, workspace, expected, owner)
            self.assertEqual(len(archived), 1)
            pin = await retain_unknown_trial_assessment(publication, workspace, expected, AsyncMock())
            self.assertEqual(list(archived), [pin])
            self.assertEqual(record.read_bytes(), raw)
            self.assertEqual(base64.b64decode(json.loads(archived[pin])["settlement_base64"]), raw)
            record.write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "digest changed"):
                await retain_unknown_trial_assessment(publication, workspace, expected, AsyncMock())
            self.assertEqual(len(archived), 1)

    async def test_native_gate_resume_preserves_one_original_and_refuses_stale_owner(self):
        import asyncio
        from uif.stokowski_trial_unknown_recovery import reconcile_unknown_trial_assessment

        issue = SimpleNamespace(id=ISSUE_ID, identifier="UIF-1374", state="Todo")
        row = {"issue_id": ISSUE_ID, "scope_sha256": SCOPE_SHA256, "run": 6, "state": "assess",
               "phase": "report-unknown", "report_posted": False,
               "provider_intent": {"invocation": OPERATION}}
        raw = json.dumps(row, indent=2).encode()
        pin = sha256(raw).hexdigest()
        with TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            path = workspace / "settlement.json"
            path.write_bytes(raw)
            archive = []
            publication = SimpleNamespace(
                scope=lambda _: SCOPE_SHA256,
                _open_scoped_directory=lambda *_: os.open(workspace, os.O_RDONLY),
                _read_regular_bytes=lambda *_a, **_kw: path.read_bytes(),
                retain_stage_evidence=lambda *_a, context, **_kw: archive.append(context) or "archive",
            )
            attempt = SimpleNamespace(settlement_record=row)
            owner = SimpleNamespace(
                project_name="UIF", running={ISSUE_ID: attempt}, _tasks={ISSUE_ID: asyncio.current_task()},
                claimed={ISSUE_ID}, _issue_state_runs={ISSUE_ID: 6},
                _issue_current_state={ISSUE_ID: "assess"}, _settlement_path=lambda _: workspace,
                _save_settlement=lambda _, replacement: path.write_text(json.dumps(replacement)),
                _resume_settlement=AsyncMock(side_effect=RuntimeError("interrupted at gate settlement")),
            )
            fence = AsyncMock()
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                await reconcile_unknown_trial_assessment(owner, issue, publication, pin, fence)
            self.assertEqual(base64.b64decode(archive[0]["settlement_base64"]), raw)
            persisted = json.loads(path.read_text())
            self.assertEqual((persisted["kind"], persisted["state"]), ("gate-only", "delivery-exception"))
            self.assertFalse(persisted["report_posted"])
            self.assertNotIn("provider_intent", persisted)
            # A restarted Core restores the exact pending gate-only settlement;
            # only its current registered task may resume the existing effects.
            restored = SimpleNamespace(settlement_record=persisted)
            owner.running[ISSUE_ID] = restored
            owner._resume_settlement = AsyncMock(return_value=True)
            owner._tasks[ISSUE_ID] = object()
            with self.assertRaisesRegex(RuntimeError, "owner changed"):
                await reconcile_unknown_trial_assessment(owner, issue, publication, pin, fence)
            owner._resume_settlement.assert_not_awaited()
            owner._tasks[ISSUE_ID] = asyncio.current_task()
            self.assertTrue(await reconcile_unknown_trial_assessment(owner, issue, publication, pin, fence))
            owner._resume_settlement.assert_awaited_once_with(issue, restored)
            self.assertEqual(len(archive), 1)
            # Core's existing gate retirement (simulated here) clears the old
            # claim, and the handler cannot enter it again.
            owner.running.clear()
            owner.claimed.clear()
            self.assertFalse(await reconcile_unknown_trial_assessment(owner, issue, publication, pin, fence))

    async def test_fence_issuer_replaces_only_a_completed_original_task(self):
        import asyncio
        from unittest.mock import patch
        from uif.stokowski_trial_unknown_recovery import inspect_trial_recovery, issue_trial_recovery_fence, RUN_STATE_COMMENT

        issue = SimpleNamespace(id=ISSUE_ID, identifier="UIF-1374", state="Todo")
        attempt = SimpleNamespace(settlement_record={
            "phase": "report-unknown", "run": 6, "provider_intent": {"invocation": OPERATION},
        })
        comments = [{"id": RUN_STATE_COMMENT, "body": "<!-- stokowski:state -->"}]
        client = SimpleNamespace(fetch_issue=AsyncMock(return_value=issue))
        owner = SimpleNamespace(
            project_name="UIF", running={ISSUE_ID: attempt}, claimed={ISSUE_ID},
            _tasks={}, _issue_state_runs={ISSUE_ID: 6}, _ensure_linear_client=lambda: client,
            cfg=SimpleNamespace(tracker=SimpleNamespace(project_slug="uif")),
            _publication_comments=AsyncMock(return_value=comments),
        )
        publication = SimpleNamespace(scope=lambda _: SCOPE_SHA256)
        tracking = lambda _: {"type": "state", "state": "assess", "run": 6}
        old = asyncio.get_running_loop().create_future()
        owner._tasks[ISSUE_ID] = old
        args = (owner, issue, publication, "a" * 64, tracking)
        self.assertFalse(await issue_trial_recovery_fence(*args))
        client.fetch_issue.assert_not_awaited()
        self.assertEqual(await inspect_trial_recovery(owner, issue, publication, tracking),
                         (None, "original-task-still-running"))
        old.set_result(None)

        async def reconcile(_owner, _issue, _publication, _pin, fence, **_):
            self.assertIsNot(owner._tasks[ISSUE_ID], old)
            await fence()
            client.fetch_issue.return_value = SimpleNamespace(id=ISSUE_ID, state="In Progress")
            with self.assertRaisesRegex(RuntimeError, "Linear state or report changed"):
                await fence()
            return True

        with patch("uif.stokowski_trial_unknown_recovery.reconcile_unknown_trial_assessment",
                   new=AsyncMock(side_effect=reconcile)) as settle:
            comments.append({"id": "later", "body": "<!-- stokowski:report -->"})
            self.assertFalse(await issue_trial_recovery_fence(*args))
            self.assertIs(owner._tasks[ISSUE_ID], old)
            self.assertEqual(await inspect_trial_recovery(owner, issue, publication, tracking),
                             (None, "later-report-present"))
            settle.assert_not_awaited()
            comments.pop()
            self.assertTrue(await issue_trial_recovery_fence(*args))
            settle.assert_awaited_once()

    async def test_protected_action_is_fixed_to_exact_original_and_authenticated_caller(self):
        from unittest.mock import patch
        from uif.stokowski_trial_unknown_recovery import bind_trial_unknown_owner_action

        issue = SimpleNamespace(id=ISSUE_ID, state="Todo")
        client = SimpleNamespace(fetch_issue=AsyncMock(return_value=issue))
        owner = SimpleNamespace(
            project_name="UIF", _ensure_linear_client=lambda: client,
            cfg=SimpleNamespace(tracker=SimpleNamespace(project_slug="uif")),
        )
        publication = SimpleNamespace(scope=lambda _: SCOPE_SHA256)
        authenticate = AsyncMock(return_value=False)
        parse_tracking = lambda _: None
        bound = bind_trial_unknown_owner_action(owner, publication, "a" * 64, parse_tracking, authenticate)
        self.assertFalse(await bound("other-operation"))
        authenticate.assert_not_awaited()
        self.assertFalse(await bound(OPERATION))
        client.fetch_issue.assert_not_awaited()
        authenticate.return_value = True
        with patch("uif.stokowski_trial_unknown_recovery.issue_trial_recovery_fence",
                   new=AsyncMock(return_value=True)) as issue_fence:
            self.assertTrue(await bound(OPERATION))
            client.fetch_issue.assert_awaited_once_with(ISSUE_ID, "uif")
            from uif.stokowski_trial_unknown_recovery import RUN6
        issue_fence.assert_awaited_once_with(owner, issue, publication, "a" * 64, parse_tracking, original_spec=RUN6)

    async def test_run7_archive_records_exact_truncated_generation_without_creating_report(self):
        from uif.stokowski_trial_unknown_recovery import RUN7

        row = {"issue_id": ISSUE_ID, "scope_sha256": SCOPE_SHA256, "run": 7, "state": "assess",
               "kind": "worker", "phase": "report-unknown", "report_posted": False,
               "provider_intent": {"invocation": RUN7.operation, "role": "assess",
                                   "model": dict(RUN7.receipt)["model"]}}
        raw = json.dumps(row).encode()
        with TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            retain = unittest.mock.Mock(return_value="archive")
            publication = SimpleNamespace(
                _open_scoped_directory=lambda *_: os.open(workspace, os.O_RDONLY),
                _read_regular_bytes=lambda *_a, **_kw: raw, retain_stage_evidence=retain,
            )
            pin = sha256(raw).hexdigest()
            with self.assertRaises(ValueError):
                await retain_unknown_trial_assessment(publication, workspace, pin, AsyncMock())
            with unittest.mock.patch(
                "uif.stokowski_trial_unknown_recovery._read_run7_receipt", return_value=b"incorrect",
            ):
                with self.assertRaisesRegex(ValueError, "receipt digest differs"):
                    await retain_unknown_trial_assessment(publication, workspace, pin, AsyncMock(), original_spec=RUN7)
            retained_receipt = {"provider_receipt": {"sha256": "verified fixture"}}
            with unittest.mock.patch(
                "uif.stokowski_trial_unknown_recovery.verified_provider_receipt", return_value=retained_receipt,
            ) as verify:
                await retain_unknown_trial_assessment(publication, workspace, pin, AsyncMock(), original_spec=RUN7)
            verify.assert_called_once_with(RUN7)
            args, kwargs = retain.call_args
            self.assertEqual(args[1], None)
            self.assertEqual(kwargs["run"], 7)
            self.assertEqual(kwargs["context"]["provider_receipt"], retained_receipt["provider_receipt"])
            self.assertEqual(base64.b64decode(kwargs["context"]["settlement_base64"]), raw)
            raw = json.dumps({**row, "expected_report_body": "a later report"}).encode()
            with self.assertRaisesRegex(ValueError, "receipt reconciliation"):
                await retain_unknown_trial_assessment(
                    publication, workspace, sha256(raw).hexdigest(), AsyncMock(), original_spec=RUN7,
                )
            retain.assert_called_once()
