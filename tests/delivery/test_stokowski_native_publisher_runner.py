import asyncio
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace

from uif.stokowski_native_publisher_runner import install_publisher_network


NETWORK_ARGS = ["-c", "sandbox_workspace_write.network_access=true"]


def native_runner(before_build=None):
    runner = ModuleType("native_runner")

    def build_codex_args(model, prompt, workspace_path, sandbox="workspace-write"):
        return [
            "codex", "-a", "never", "exec", "--ignore-user-config", "--ephemeral",
            "--skip-git-repo-check", "--json", "--sandbox", sandbox,
            "-c", 'model_reasoning_effort="medium"', "--cd", str(workspace_path),
            "--model", model, "--", "-",
        ]

    async def run_codex_turn(
        model, hooks_cfg, prompt, workspace_path, issue, attempt,
        on_pid=None, turn_timeout_ms=3_600_000, stall_timeout_ms=300_000,
        env=None, sandbox="workspace-write",
    ):
        if before_build is not None:
            await before_build(runner, model, prompt, workspace_path, sandbox)
        argv = runner.build_codex_args(model, prompt, workspace_path, sandbox)
        return argv, (hooks_cfg, issue, attempt, on_pid, turn_timeout_ms, stall_timeout_ms, env)

    runner.build_codex_args = build_codex_args
    runner.run_codex_turn = run_codex_turn
    return runner


class PublisherRunnerTests(unittest.IsolatedAsyncioTestCase):
    workspace = Path("/workspaces/UIF-1361")

    def setUp(self):
        self.issue = SimpleNamespace(id="a3df3215-cdae-498f-83f1-25bff74de105")
        self.attempt = SimpleNamespace(
            state_name="publish", issue_id=self.issue.id, workspace_path=str(self.workspace)
        )
        self.hooks = object()
        self.on_pid = object()
        self.env = {"STOKOWSKI_STATE": "publish", "CODEX_HOME": "/test/native-auth"}

    def run_turn(self, runner, sandbox="workspace-write"):
        return runner.run_codex_turn(
            "gpt-6.2-sol", self.hooks, "existing prompt", self.workspace, self.issue,
            self.attempt, self.on_pid, 123_456, 45_678, self.env, sandbox,
        )

    def baseline(self, runner, sandbox="workspace-write"):
        return runner.build_codex_args("gpt-6.2-sol", "existing prompt", self.workspace, sandbox)

    async def test_only_argv_changes_for_preflight_publish_turn(self):
        runner = native_runner()
        baseline = self.baseline(runner)
        install_publisher_network(runner)
        install_publisher_network(runner)
        argv, forwarded = await self.run_turn(runner)
        self.assertEqual(argv, baseline[:-2] + NETWORK_ARGS + baseline[-2:])
        self.assertEqual(forwarded, (
            self.hooks, self.issue, self.attempt, self.on_pid, 123_456, 45_678, self.env,
        ))
        self.assertIs(forwarded[-1], self.env)
        self.assertEqual(self.baseline(runner), baseline)

    async def test_nonpublish_and_unbound_turns_keep_original_argv(self):
        runner = native_runner()
        install_publisher_network(runner)
        for stage, issue_id, workspace, sandbox in (
            ("review", self.issue.id, str(self.workspace), "workspace-write"),
            ("investigate", self.issue.id, str(self.workspace), "workspace-write"),
            (None, self.issue.id, str(self.workspace), "workspace-write"),
            ("publish", "another-issue", str(self.workspace), "workspace-write"),
            ("publish", self.issue.id, "/workspaces/UIF-0000", "workspace-write"),
            ("publish", self.issue.id, str(self.workspace), "read-only"),
        ):
            with self.subTest(stage=stage, issue_id=issue_id, workspace=workspace, sandbox=sandbox):
                self.attempt.state_name = stage
                self.attempt.issue_id = issue_id
                self.attempt.workspace_path = workspace
                argv, _ = await self.run_turn(runner, sandbox)
                self.assertEqual(argv, self.baseline(runner, sandbox))

    async def test_binding_isolated_from_parallel_and_inherited_tasks(self):
        entered = asyncio.Event()
        proceed = asyncio.Event()
        inherited_argv = []

        async def before_build(runner, model, prompt, workspace_path, sandbox):
            if prompt != "existing prompt":
                return

            async def inherited_build():
                return runner.build_codex_args(model, prompt, workspace_path, sandbox)

            inherited_argv.append(await asyncio.create_task(inherited_build()))
            inherited_argv.append(await asyncio.to_thread(
                runner.build_codex_args, model, prompt, workspace_path, sandbox
            ))
            entered.set()
            await proceed.wait()

        runner = native_runner(before_build)
        baseline = self.baseline(runner)
        install_publisher_network(runner)
        publisher = asyncio.create_task(self.run_turn(runner))
        unrelated = SimpleNamespace(
            state_name="investigate", issue_id=self.issue.id, workspace_path=str(self.workspace)
        )
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            argv, _ = await runner.run_codex_turn(
                "gpt-6.2-sol", self.hooks, "another native turn", self.workspace,
                self.issue, unrelated, env=self.env,
            )
            self.assertEqual(argv, baseline)
            self.assertEqual(inherited_argv, [baseline, baseline])
        finally:
            proceed.set()
            publisher_argv, _ = await publisher
        self.assertEqual(publisher_argv, baseline[:-2] + NETWORK_ARGS + baseline[-2:])
        self.assertEqual(self.baseline(runner), baseline)
