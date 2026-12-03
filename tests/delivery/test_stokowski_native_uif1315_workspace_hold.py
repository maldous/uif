"""Focused qualification for configured Git-review workspace prelaunch holds."""

import asyncio
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif import stokowski_native_uif1315_workspace_hold as hold

try:
    from stokowski import orchestrator as native_orchestrator
except ImportError:
    native_orchestrator = None


class NativeInputHold(RuntimeError):
    def __init__(self, binding, evidence):
        self.binding = binding
        self.evidence = evidence


class WorkspaceHoldTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.issue = SimpleNamespace(id="fixture-a", identifier="UIF-1315", state="In Progress")
        self.attempt = SimpleNamespace(state_name=hold.STAGE)
        self.hook = SimpleNamespace(on_stage_enter="set -eu\ngit config --local user.name fixture\n")
        self.review = SimpleNamespace(
            hooks=self.hook,
            transitions={"report-blocked": "delivery-exception"},
        )
        self.gate = SimpleNamespace(hooks=None, linear_state="blocked", transitions={}, allow_approval=False)
        self.owner = SimpleNamespace(
            cfg=SimpleNamespace(linear_states=SimpleNamespace(
                todo="To Do", active="In Progress", awaiting_ci="Awaiting CI", review="Review", gate_approved="In Review",
                rework="To Do", backlog="Backlog", blocked="Blocked",
            )),
            _issue_state_runs={self.issue.id: 7},
            _states_for=lambda _: {hold.STAGE: self.review, "delivery-exception": self.gate},
            _publication_comments=AsyncMock(return_value=[{"id": "current"}]),
            _input_hold_binding=Mock(return_value={"stage": hold.STAGE, "run": 7, "context": "fixture"}),
        )
        self.native_ensure = AsyncMock(side_effect=self._native_ensure)

        class FixtureOrchestrator:
            async def _run_worker(owner, issue, attempt):
                return await self.module.ensure_workspace(self.root, issue.identifier, SimpleNamespace())

        module = SimpleNamespace(
            Orchestrator=FixtureOrchestrator,
            NativeInputHold=NativeInputHold,
            ensure_workspace=self.native_ensure,
            sanitize_key=lambda value: value.replace("/", "_"),
        )
        self.module = module
        hold.install_uif1315_workspace_hold(module)

    async def _native_ensure(self, root, identifier, hooks):
        path = Path(root) / identifier
        if not path.resolve().is_relative_to(Path(root).resolve()):
            raise ValueError(f"Workspace path {path.resolve()} escapes root {Path(root).resolve()}")
        path.mkdir(exist_ok=True)
        if not (path / ".git").exists():
            (path / ".git").mkdir()
        return SimpleNamespace(path=path, created_now=True)

    async def test_existing_missing_git_holds_any_identifier_before_native_create_or_model(self):
        (self.root / self.issue.identifier).mkdir()
        with self.assertRaises(NativeInputHold) as raised:
            await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)

        self.native_ensure.assert_not_awaited()
        self.owner._publication_comments.assert_awaited_once_with(self.issue.id)
        self.owner._input_hold_binding.assert_called_once()
        self.assertEqual(raised.exception.binding, {"stage": hold.STAGE, "run": 7, "context": "fixture"})
        self.assertEqual(raised.exception.evidence["reason"], hold.REASON)
        self.assertIn("no agent/model started", raised.exception.evidence["directory"])

    @unittest.skipIf(native_orchestrator is None, "requires pinned native Core")
    async def test_pinned_core_consumes_typed_hold_without_scheduling_retry(self):
        """The real Core hold branch consumes retry state before any model turn."""
        self.owner._settlement_is_terminal = AsyncMock(return_value=False)
        self.owner._input_hold_repairs = {}
        self.owner._pending_gates = {}
        self.owner.retry_attempts = {self.issue.id: object()}
        timer = SimpleNamespace(cancel=Mock())
        self.owner._retry_timers = {self.issue.id: timer}
        self.owner._issue_current_state = {}
        client = SimpleNamespace(
            post_comment=AsyncMock(return_value=True),
            update_issue_state=AsyncMock(return_value=True),
        )
        self.owner._ensure_linear_client = Mock(return_value=client)
        self.owner._delivery_tracking = lambda value: value
        self.owner._schedule_retry = Mock()
        self.owner._publication_comments = AsyncMock(return_value=[])
        native_hold = native_orchestrator.NativeInputHold(
            {"stage": hold.STAGE, "run": 7, "context": "fixture", "workflow": "default"},
            {"directory": "fixture missing .git", "reason": hold.REASON},
        )

        await native_orchestrator.Orchestrator._hold_prelaunch_input(
            self.owner, self.issue, native_hold
        )

        self.assertNotIn(self.issue.id, self.owner.retry_attempts)
        timer.cancel.assert_called_once()
        self.owner._schedule_retry.assert_not_called()
        self.assertEqual(self.owner._pending_gates[self.issue.id], "delivery-exception")
        self.assertEqual(self.issue.state, "Blocked")

    async def test_first_create_delegates_to_native_workspace_clone_path(self):
        result = await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_awaited_once()
        self.assertTrue((result.path / ".git").is_dir())

    async def test_source_free_or_non_git_review_does_not_change_native_behavior(self):
        self.hook.on_stage_enter = "set -eu\nprintf source-free\n"
        (self.root / self.issue.identifier).mkdir()
        result = await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_awaited_once()
        self.assertTrue((result.path / ".git").is_dir())

    async def test_second_identifier_with_same_configured_hook_holds(self):
        other = SimpleNamespace(id="other", identifier="UIF-7", state="In Progress")
        (self.root / other.identifier).mkdir()
        self.owner._issue_state_runs[other.id] = 3
        with self.assertRaises(NativeInputHold):
            await self.module.Orchestrator._run_worker(self.owner, other, self.attempt)
        self.native_ensure.assert_not_awaited()

    async def test_worktree_gitfile_is_a_valid_boundary(self):
        source = self.root / "source"
        path = self.root / self.issue.identifier
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", str(source)], check=True, env=env)
        (source / "fixture.txt").write_text("fixture\n")
        subprocess.run(["git", "-C", str(source), "add", "fixture.txt"], check=True, env=env)
        subprocess.run(["git", "-C", str(source), "-c", "user.name=Fixture",
                        "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"],
                       check=True, env=env)
        subprocess.run(["git", "-C", str(source), "worktree", "add", "--detach", "-q", str(path)],
                       check=True, env=env)
        result = await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_awaited_once()
        self.assertTrue((result.path / ".git").is_file())

    async def test_worktree_readback_ignores_inherited_git_directory_overrides(self):
        source = self.root / "source"
        path = self.root / self.issue.identifier
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", str(source)], check=True, env=env)
        (source / "fixture.txt").write_text("fixture\n")
        subprocess.run(["git", "-C", str(source), "add", "fixture.txt"], check=True, env=env)
        subprocess.run(["git", "-C", str(source), "-c", "user.name=Fixture",
                        "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"],
                       check=True, env=env)
        subprocess.run(["git", "-C", str(source), "worktree", "add", "--detach", "-q", str(path)],
                       check=True, env=env)
        with patch.dict(os.environ, {"GIT_DIR": str(source / ".git"),
                                     "GIT_WORK_TREE": str(source)}, clear=False):
            await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_awaited_once()

    async def test_malformed_regular_gitfile_holds_before_native_retry(self):
        path = self.root / self.issue.identifier
        path.mkdir()
        (path / ".git").write_text("not a parsed gitfile\n")
        with self.assertRaises(NativeInputHold):
            await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_not_awaited()

    async def test_corrupt_git_directory_holds_before_native_retry(self):
        path = self.root / self.issue.identifier
        (path / ".git").mkdir(parents=True)
        (path / ".git" / "HEAD").write_text("ref: refs/heads/missing\n")
        with self.assertRaises(NativeInputHold):
            await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_not_awaited()

    async def test_git_symlink_never_counts_as_a_boundary(self):
        path = self.root / self.issue.identifier
        target = self.root / "external-git"
        path.mkdir()
        target.mkdir()
        (path / ".git").symlink_to(target, target_is_directory=True)
        with self.assertRaises(NativeInputHold):
            await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_not_awaited()

    async def test_dangling_gitfile_symlink_holds_without_traversal(self):
        path = self.root / self.issue.identifier
        path.mkdir()
        (path / ".git").symlink_to(self.root / "missing-gitdir")
        with self.assertRaises(NativeInputHold):
            await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_not_awaited()

    async def test_workspace_escape_delegates_to_core_before_any_binding_read(self):
        escaped_tmp = TemporaryDirectory()
        self.addCleanup(escaped_tmp.cleanup)
        escaped = Path(escaped_tmp.name)
        (self.root / self.issue.identifier).symlink_to(escaped, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "escapes root"):
            await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_awaited_once()
        self.owner._publication_comments.assert_not_awaited()
        self.owner._input_hold_binding.assert_not_called()

    async def test_parent_git_marker_does_not_bypass_per_issue_boundary(self):
        (self.root / ".git").mkdir()
        (self.root / self.issue.identifier).mkdir()
        with self.assertRaises(NativeInputHold):
            await self.module.Orchestrator._run_worker(self.owner, self.issue, self.attempt)
        self.native_ensure.assert_not_awaited()

    @unittest.skipIf(native_orchestrator is None, "requires pinned native Core")
    def test_core_hold_binding_is_stable_while_missing_and_changes_after_git_recovery(self):
        """Polling a broken directory retains its hold; Git recovery changes it."""
        workspace = self.root / self.issue.identifier
        workspace.mkdir()
        prompt = self.root / "prompt.md"
        prompt.write_text("fixture prompt\n")
        workflow = self.root / "workflow.yaml"
        workflow.write_text("fixture workflow\n")
        state = SimpleNamespace(prompt=str(prompt), transitions={"report-blocked": "delivery-exception"})
        owner = SimpleNamespace(
            cfg=SimpleNamespace(
                prompts=SimpleNamespace(global_prompt=[]),
                delivery={"repo": "fixture/repo", "base": "develop"},
                tracker=SimpleNamespace(project_slug="fixture"),
            ),
            workflow_path=workflow,
            _states_for=lambda _: {hold.STAGE: state},
            _workflow_for=lambda _: None,
            _workflow_name_for=lambda _: "default",
            _management_context=lambda *_: "fixture-context",
        )
        first = native_orchestrator.Orchestrator._input_hold_binding(
            owner, self.issue, [], workspace, hold.STAGE, 7, "Blocked"
        )
        self.assertEqual(first, native_orchestrator.Orchestrator._input_hold_binding(
            owner, self.issue, [], workspace, hold.STAGE, 7, "Blocked"
        ))
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_CONFIG_")}
        subprocess.run(["git", "init", "-q", str(workspace)], check=True, env=env)
        subprocess.run(["git", "-C", str(workspace), "config", "user.email", "fixture@example.invalid"], check=True, env=env)
        subprocess.run(["git", "-C", str(workspace), "config", "user.name", "Fixture"], check=True, env=env)
        (workspace / "fixture.txt").write_text("fixture\n")
        subprocess.run(["git", "-C", str(workspace), "add", "fixture.txt"], check=True, env=env)
        subprocess.run(["git", "-C", str(workspace), "commit", "-qm", "fixture"], check=True, env=env)
        with patch.dict(os.environ, env, clear=True):
            recovered = native_orchestrator.Orchestrator._input_hold_binding(
                owner, self.issue, [], workspace, hold.STAGE, 7, "Blocked"
            )
        self.assertNotEqual(first, recovered)
