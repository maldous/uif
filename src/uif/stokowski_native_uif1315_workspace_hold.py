"""Hold a Git-requiring native review before it sees a broken checkout.

The scope is the configured ``independent-review`` hook command, rather than an
issue allowlist: only a real shell line that begins ``git config --local`` opts
in.  It preserves Core's normal first-create hook and turns an already-existing
per-issue workspace with no local Git boundary into Core's typed prelaunch
hold.  Core owns the Linear gate and original-retry reconciliation; this
adapter neither repairs a checkout nor creates a retry path.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
import os
from pathlib import Path
import re
import stat
import subprocess
from types import ModuleType


STAGE = "independent-review"
REASON = "existing-workspace-missing-git-review"
_GIT_LOCAL_CONFIG = re.compile(r"(?m)^[ \t]*git[ \t]+config[ \t]+--local(?:[ \t]|$)")


@dataclass(frozen=True)
class _WorkerContext:
    owner: object
    issue: object
    attempt: object


def _git_requiring_review(owner: object, issue: object, attempt: object) -> bool:
    """Match only the configured review hook form that requires local Git."""
    if not getattr(issue, "id", None) or not getattr(issue, "identifier", None):
        return False
    if getattr(attempt, "state_name", None) != STAGE:
        return False
    state = owner._states_for(issue).get(STAGE)
    hooks = getattr(state, "hooks", None)
    script = getattr(hooks, "on_stage_enter", None)
    return isinstance(script, str) and _GIT_LOCAL_CONFIG.search(script) is not None


def _has_workspace_git_boundary(path: Path) -> bool:
    """Accept only a real Git top-level at this exact non-symlink workspace."""
    marker = path / ".git"
    try:
        mode = marker.lstat().st_mode
    except OSError:
        return False
    if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
        return False
    # A regular gitfile is valid only when Git confirms the worktree it names.
    # Do not inherit a caller's Git directory/config overrides into this
    # preflight, and never run a shell or a command that mutates the checkout.
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        result = subprocess.run(
            ("git", "-C", os.fspath(path), "rev-parse", "--show-toplevel"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
            env=environment,
            check=False,
        )
        top_level = Path(result.stdout.strip()).resolve()
        return result.returncode == 0 and top_level == path.resolve()
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _workspace_is_contained(workspace_root: Path, path: Path) -> bool:
    """Mirror Core's resolved-path check before this adapter reads .git."""
    try:
        return path.resolve().is_relative_to(workspace_root.resolve())
    except OSError:
        return False


def _target_state(owner: object, issue: object) -> str:
    state = owner._states_for(issue)[STAGE]
    gate = state.transitions["report-blocked"]
    gate_state = owner._states_for(issue)[gate]
    configured = gate_state.linear_state
    return getattr(owner.cfg.linear_states, configured, configured)


async def _missing_git_hold(orchestrator: ModuleType, context: _WorkerContext, path: Path):
    """Build the exact Core hold binding from current native read-only inputs."""
    owner, issue, attempt = context.owner, context.issue, context.attempt
    comments = await owner._publication_comments(issue.id)
    run = owner._issue_state_runs.get(issue.id, 1)
    binding = owner._input_hold_binding(
        issue, comments, path, STAGE, run, _target_state(owner, issue)
    )
    evidence = {
        "directory": f"existing {issue.identifier} workspace has no usable local Git boundary; no agent/model started",
        "reason": REASON,
        "workspace": str(path),
        "stage": STAGE,
    }
    raise orchestrator.NativeInputHold(binding, evidence)


def install_uif1315_workspace_hold(orchestrator: ModuleType) -> None:
    """Install the configured Git-review prelaunch check without altering Core."""
    if getattr(orchestrator.ensure_workspace, "_uif1315_workspace_hold", False) is True:
        return

    native_ensure_workspace = orchestrator.ensure_workspace
    native_run_worker = orchestrator.Orchestrator._run_worker
    active: ContextVar[_WorkerContext | None] = ContextVar(
        "uif1315_workspace_hold_worker", default=None
    )

    @wraps(native_run_worker)
    async def run_worker(owner, issue, attempt):
        token = active.set(_WorkerContext(owner, issue, attempt))
        try:
            return await native_run_worker(owner, issue, attempt)
        finally:
            active.reset(token)

    @wraps(native_ensure_workspace)
    async def ensure_workspace(workspace_root, issue_identifier, hooks):
        context = active.get()
        root = Path(workspace_root)
        path = root / orchestrator.sanitize_key(issue_identifier)
        if (
            context is not None
            and issue_identifier == getattr(context.issue, "identifier", None)
            and _git_requiring_review(context.owner, context.issue, context.attempt)
            # Core owns the authoritative error for an escaped path.  Do not
            # read a binding (or .git) until its containment condition holds.
            and _workspace_is_contained(root, path)
            and path.exists()
            # A Git marker on workspace_root is not a boundary for this
            # per-issue child.  The child must own a regular .git directory or
            # worktree gitfile that Git resolves to this exact workspace.
            and not _has_workspace_git_boundary(path)
        ):
            await _missing_git_hold(orchestrator, context, path)
        return await native_ensure_workspace(workspace_root, issue_identifier, hooks)

    ensure_workspace._uif1315_workspace_hold = True
    orchestrator.Orchestrator._run_worker = run_worker
    orchestrator.ensure_workspace = ensure_workspace
