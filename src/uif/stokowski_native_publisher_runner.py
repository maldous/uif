"""Give the native Codex publisher direct network access inside workspace-write."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from types import ModuleType


def install_publisher_network(runner: ModuleType) -> None:
    """Extend Core's argv builder for its preflight-authorized publish turn."""
    if getattr(runner.run_codex_turn, "_uif_publisher_network", False):
        return

    original_turn = runner.run_codex_turn
    original_args = runner.build_codex_args
    publisher: ContextVar[tuple[asyncio.Task, Path] | None] = ContextVar(
        "native_codex_publisher", default=None
    )

    @wraps(original_args)
    def build_codex_args(model, prompt, workspace_path, sandbox="workspace-write"):
        argv = original_args(model, prompt, workspace_path, sandbox)
        bound = publisher.get()
        if bound is None or bound[1] != workspace_path or sandbox != "workspace-write":
            return argv
        try:
            task = asyncio.current_task()
        except RuntimeError:
            return argv
        if task is not bound[0]:
            return argv

        # Core builds the command once, before executing any hooks or awaiting.
        publisher.set(None)
        if argv[-2:] != ["--", "-"]:
            return argv
        return argv[:-2] + ["-c", "sandbox_workspace_write.network_access=true"] + argv[-2:]

    @wraps(original_turn)
    async def run_codex_turn(
        model,
        hooks_cfg,
        prompt,
        workspace_path,
        issue,
        attempt,
        on_pid=None,
        turn_timeout_ms=3_600_000,
        stall_timeout_ms=300_000,
        env=None,
        sandbox="workspace-write",
    ):
        binding = None
        if (
            attempt.state_name == "publish"
            and attempt.issue_id == issue.id
            and attempt.workspace_path == str(workspace_path)
            and sandbox == "workspace-write"
        ):
            task = asyncio.current_task()
            if task is not None:
                binding = (task, workspace_path)
        token = publisher.set(binding)
        try:
            return await original_turn(
                model, hooks_cfg, prompt, workspace_path, issue, attempt,
                on_pid, turn_timeout_ms, stall_timeout_ms, env, sandbox,
            )
        finally:
            publisher.reset(token)

    run_codex_turn._uif_publisher_network = True
    runner.build_codex_args = build_codex_args
    runner.run_codex_turn = run_codex_turn
