from types import SimpleNamespace
import asyncio
from pathlib import Path
from unittest.mock import Mock

import unittest

from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.native_provisioned_assignments import AssignmentView
from uif.handoff_store import Hold


def _check_protected_dynamic_no_write_assignment_without_codex(state, expected):
    composition = NativeComposition(SimpleNamespace(routes={}), "/unused")
    admission = {"project": "UIF", "scope_sha256": "scope", "attempt": "claim",
                 "read_paths": [], "write_roots": []}
    provisioned = {"project": "UIF", "assignment": {"project": "UIF", "scope_sha256": "scope"},
                   "admissions": {state: admission}, "grant_sha256": "pinned-grant"}
    record = {"assignments": AssignmentView({}, lambda issue: provisioned, lambda: ("issue",)),
              "coordinator_epoch": 7, "workspace_id": "workspace"}
    composition.installation = lambda: record
    composition._provisioned_record = Mock(return_value=provisioned)
    from dataclasses import make_dataclass
    Grant = make_dataclass("Grant", [("expected_grant_sha256", str)])
    composition._assignment_grant = Mock(return_value=Grant("unused"))

    assert composition.assess_only_admission("UIF", "issue", "scope") == (admission if expected else None)
    grant = composition.assignment("UIF", "issue", "scope")
    assert getattr(grant, "expected_grant_sha256", None) == "pinned-grant"
    assert composition.ordinary_admissions("UIF", "issue", "scope") == {state: admission}
    assert composition.assess_only_admission("UIF", "issue", "different") is None
    assert composition.assignment("UIF", "issue", "different") is None
    assert composition.assess_only_admission("OffMenu", "issue", "scope") is None

    # A static assignment never borrows a dynamic no-write exception.
    record["assignments"]["issue"] = provisioned["assignment"]
    assert composition.assess_only_admission("UIF", "issue", "scope") is None
    assert composition.assignment("UIF", "issue", "scope") is None


class ProviderNeutralDynamicAssignmentTest(unittest.TestCase):
    def test_assess(self):
        _check_protected_dynamic_no_write_assignment_without_codex("assess", True)

    def test_investigate(self):
        _check_protected_dynamic_no_write_assignment_without_codex("investigate", False)


class ProviderNeutralOrdinaryPrologueTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.composition = NativeComposition(SimpleNamespace(routes={}), "/unused")
        self.issue = SimpleNamespace(id="exact-issue")
        self.grant = SimpleNamespace(expected_grant_sha256="a" * 64,
            scope=SimpleNamespace(key=SimpleNamespace(issue_id=self.issue.id)), scope_sha256="b" * 64)
        self.claim = SimpleNamespace(project="Fixture", attempt_id="exact-attempt",
                                     lease=SimpleNamespace(fence=object()))
        self.stage = SimpleNamespace(type="agent", runner="configured", permission_mode="plan",
                                     publication=False, admission_review=False, hooks=None, session="fresh")
        self.attempt = SimpleNamespace(state_name="investigate", attempt=0, session_id="exact-attempt")
        self.owner = SimpleNamespace(project_name="Fixture", running={self.issue.id: self.attempt},
            _tasks={self.issue.id: asyncio.current_task()}, _issue_state_runs={self.issue.id: 1},
            _states_for=lambda _: {"investigate": self.stage})
        self.composition._running.set((self.grant, self.claim))
        self.composition.ordinary_admissions = Mock(return_value={"investigate": {
            "project": "Fixture", "scope_sha256": self.grant.scope_sha256,
            "attempt": self.claim.attempt_id, "read_paths": [], "write_roots": []}})
        self.composition.current_no_write = Mock(return_value=True)
        self.composition.current = Mock(return_value=self.claim)
        self.composition.verify_workspace = Mock(return_value=Path("/exact-workspace"))

    async def verify(self):
        # unittest runs setUp and the test in separate Tasks. Bind the actual
        # currently executing Native task, not the setup task.
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        return await self.composition._verify_protected_ordinary_start(
            self.owner, self.issue, "investigate", 1)

    async def test_exact_dynamic_no_write_grant_allows_provider_neutral_prologue(self):
        self.assertEqual(await self.verify(), (self.grant, self.claim, Path("/exact-workspace")))
        self.composition.current_no_write.assert_called_once_with(self.claim)

    async def test_missing_or_other_attempt_assignment_cannot_use_runner_choice_as_authority(self):
        for value in ({}, {"investigate": {"attempt": "other"}}):
            self.composition.ordinary_admissions.return_value = value
            with self.assertRaisesRegex(Hold, "authority_ordinary_start_owner"):
                await self.verify()
        self.composition.current_no_write.assert_not_called()

    async def test_write_stage_and_changed_current_fence_remain_refused(self):
        self.stage.permission_mode = "workspace-write"
        with self.assertRaisesRegex(Hold, "authority_ordinary_start_owner"):
            await self.verify()
        self.stage.permission_mode = "plan"
        self.composition.current.return_value = SimpleNamespace(
            attempt_id=self.claim.attempt_id, lease=SimpleNamespace(fence=object()))
        with self.assertRaisesRegex(Hold, "authority_ordinary_start_owner_changed"):
            await self.verify()
        self.composition.verify_workspace.assert_not_called()
