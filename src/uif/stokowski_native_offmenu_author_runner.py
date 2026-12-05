"""Select the stock writable mode for Native's prepared OffMenu author turn."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import wraps
import json
import logging
from pathlib import Path
from stat import S_ISDIR
from types import ModuleType


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PreparedTurn:
    owner: object
    attempt: object
    task: asyncio.Task
    workspace: Path
    record: dict
    directory: tuple[int, int]


def _owns_investigation(owner, issue_id, attempt, task, *, project="OffMenu") -> bool:
    return (
        owner.project_name == project
        and task is not None
        and owner._tasks.get(issue_id) is task
        and owner.running.get(issue_id) is attempt
        and attempt is not None
        and attempt.issue_id == issue_id
        and attempt.state_name == "investigate"
        and owner._issue_current_state.get(issue_id) == "investigate"
        and issue_id in owner.claimed
        and issue_id in owner._slot_held
        and issue_id not in owner._pending_gates
        and not (owner.pool and owner.pool.is_paused(owner.project_name))
    )


def _directory_identity(path: Path) -> tuple[int, int] | None:
    stat = path.stat(follow_symlinks=False)
    return (stat.st_dev, stat.st_ino) if S_ISDIR(stat.st_mode) else None


def _effective_launch_declaration(issue, attempt, record: dict) -> str:
    """Describe the already-verified exception without changing static config."""
    selection = record["selection"]
    declaration = {
        "configured_permission_mode": "plan",
        "configured_permission_mode_note": "workflow default below; verified prepared author launch is writable",
        "effective_permission_mode": "workspace-write",
        "issue_id": issue.id,
        "issue_identifier": issue.identifier,
        "isolated_workspace": {"check_authority": True, "write_authority": True},
        "owning_source_receipt": record["source_comment_id"],
        "run": record["run"],
        "scope_sha256": record["scope_sha256"],
        "source_commit": selection["commit"],
        "source_ref": selection.get("ref"),
        "source_repository": selection.get("repo"),
        "attempt": attempt.attempt,
    }
    payload = json.dumps(declaration, sort_keys=True, separators=(",", ":"))
    # Dynamic Git/issue fields must not terminate the HTML envelope.
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e")
    return "<!-- stokowski:effective-launch " + payload + " -->\n\n"


def install_prepared_offmenu_author(orchestrator: ModuleType, publication: ModuleType) -> None:
    """Retain the established OffMenu prepared-author behavior."""
    install_prepared_author(orchestrator, publication, project="OffMenu")


def install_prepared_author(orchestrator, publication, *, project, admits_source=None):
    """Carry successful Core preparation into its existing runner call once."""
    if project != "OffMenu" and not callable(admits_source):
        raise ValueError("Prepared author requires an enrolled project source scope")
    native_prepare = orchestrator.Orchestrator._prepare_working_source
    native_run = orchestrator.run_turn
    prepared: ContextVar[PreparedTurn | None] = ContextVar("prepared_native_author", default=None)

    @wraps(native_prepare)
    async def prepare(owner, path, issue, comments):
        prepared.set(None)
        record = await native_prepare(owner, path, issue, comments)
        task = asyncio.current_task()
        attempt = owner.running.get(issue.id)
        if (
            _owns_investigation(owner, issue.id, attempt, task, project=project)
            and isinstance(record, dict)
            and record.get("phase") == "prepared"
            and record.get("issue_id") == issue.id
            and record.get("run") == owner._issue_state_runs.get(issue.id)
            and record.get("scope_sha256") == publication.scope(issue)
            and (admits_source is None or admits_source(path, issue, record))
        ):
            try:
                directory = _directory_identity(path)
            except OSError:
                return record
            if directory is not None:
                prepared.set(PreparedTurn(owner, attempt, task, path, record, directory))
        return record

    @wraps(native_run)
    async def run_turn(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path, issue,
                       attempt, on_event=None, on_pid=None, env=None):
        proof = prepared.get()
        prepared.set(None)
        if (
            proof is not None
            and proof.task is asyncio.current_task()
            and proof.attempt is attempt
            and proof.workspace == workspace_path
            and str(workspace_path) == attempt.workspace_path
            and runner_type == "codex"
            and claude_cfg.permission_mode == "plan"
            # Stock Codex can await a before_run hook before spawning. The
            # commissioned author flow has no hook at that boundary.
            and not hooks_cfg.before_run
            and _owns_investigation(proof.owner, issue.id, attempt, proof.task, project=project)
            and proof.record["run"] == proof.owner._issue_state_runs.get(issue.id)
            and proof.record["scope_sha256"] == publication.scope(issue)
        ):
            try:
                owner = proof.owner
                current = await owner._publication_current_issue(issue)
                comments = await owner._publication_comments(issue.id)
                selection = proof.record["selection"]
                source = proof.record.get("resolved") or selection
                active_state = orchestrator.state_key(owner.cfg.linear_states.active)
                terminal_states = {orchestrator.state_key(s) for s in owner.cfg.terminal_linear_states()}
                verified = (
                    (admits_source is None or (
                        current.id == issue.id and current.identifier == issue.identifier
                        and publication.scope(current) == proof.record["scope_sha256"]
                        and admits_source(workspace_path, current, proof.record)
                    ))
                    and orchestrator.state_key(current.state) == active_state
                    and all(b.state and orchestrator.state_key(b.state) in terminal_states
                            for b in current.blocked_by)
                    and publication.human_context(comments) == proof.record["human_context_sha256"]
                    and publication.working_source_readback(proof.record, comments) == proof.record["source_comment_id"]
                    and _owns_investigation(owner, issue.id, attempt, proof.task, project=project)
                    and proof.record["run"] == owner._issue_state_runs.get(issue.id)
                    and _directory_identity(workspace_path) == proof.directory
                    and publication._read_working_source(workspace_path) == proof.record
                    and publication.git(workspace_path, "branch", "--show-current") == source["branch"]
                    and publication.git(workspace_path, "rev-parse", "HEAD^{commit}") == selection["commit"]
                )
            except Exception:
                # Authority checks use current native I/O. If a read cannot
                # be verified, defer to the original stock permission mode.
                verified = False
            if verified:
                claude_cfg = replace(claude_cfg, permission_mode="auto")
                declaration = _effective_launch_declaration(issue, attempt, proof.record)
                # Core owns its existing prompt ceiling.  Absence of room for
                # context does not revoke this already verified writable turn.
                if len(declaration) + len(prompt) <= orchestrator.CODEX_MAX_PROMPT_CHARS:
                    prompt = declaration + prompt
                logger.info("Prepared %s author using workspace-write issue=%s run=%s",
                            project, issue.identifier, proof.record["run"], extra={"linked_to": issue.identifier})

        return await native_run(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path,
                                issue, attempt, on_event=on_event, on_pid=on_pid, env=env)

    orchestrator.Orchestrator._prepare_working_source = prepare
    orchestrator.run_turn = run_turn
