"""Narrow prepared-source successor composition for a qualified Core assess."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from pathlib import Path

from uif.stokowski_native_uif93_run16_retry import _archive_pinned


def supersede_prepared_source(
    publication, admission_event, *, owner, attempt, issue, path: Path,
    run: int, report: dict, comments: list[dict], source_sha256: str,
    settlement_sha256: str, authorized_selection: dict,
) -> None:
    """Use at Core's qualified retain point, under its existing claim.

    The caller supplies independently pinned input, including the terminal
    settlement preserved by Core before the new worker overwrites settlement.json.
    This function does not acquire a claim or authorize a changed source edition.
    """
    if any(
        not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
        for digest in (source_sha256, settlement_sha256)
    ):
        raise ValueError("Prepared source succession requires exact original byte pins")
    task = asyncio.current_task()
    context = publication.human_context(comments)
    if (
        task is None
        or owner._tasks.get(issue.id) is not task
        or owner.running.get(issue.id) is not attempt
        or issue.id not in owner.claimed
        or owner._issue_current_state.get(issue.id) != "assess"
        or owner._issue_state_runs.get(issue.id) != run
        or issue.id in owner._pending_gates
        or owner._settlement_path(issue) != path
        or attempt.admission_context != context
        or attempt.publication_event == "report-blocked"
        or admission_event(report, issue=issue.identifier, state="assess", run=run) != "complete"
    ):
        raise ValueError("Prepared source succession requires the owning qualified Core assess")

    repository = owner.cfg.delivery.get("repo")
    selected = publication.working_source_selection(
        report["routing"].get("working_source"), repository,
    )
    scope = publication.scope(issue)
    directory = publication._open_scoped_directory(path.resolve(), (".stokowski",))
    try:
        old = json.loads(publication._read_regular_bytes(
            publication.WORKING_SOURCE.name, dir_fd=directory,
            max_bytes=publication._EVIDENCE_FILE_LIMIT, expected_sha256=source_sha256,
        ))
        settled = json.loads(publication._read_regular_bytes(
            f"settlement.run-{run - 1}.archive.json", dir_fd=directory,
            max_bytes=publication._EVIDENCE_FILE_LIMIT, expected_sha256=settlement_sha256,
        ))
    finally:
        os.close(directory)

    old_run = old.get("run")
    if (
        old.get("phase") != "prepared"
        or old.get("issue_id") != issue.id
        or old.get("scope_sha256") != scope
        or type(old_run) is not int or not 0 < old_run <= run - 1
        or old.get("selection") != selected
        or selected != authorized_selection
        or settled.get("issue_id") != issue.id
        or settled.get("identifier") != issue.identifier
        or settled.get("scope_sha256") != scope
        or settled.get("run") != run - 1
        or settled.get("kind") != "worker"
        or settled.get("phase") != "complete"
        or settled.get("target") != "delivery-exception"
        or settled.get("report_posted") is not True
        or settled.get("state_readback") != {"id": issue.id, "state": "Blocked"}
    ):
        raise ValueError("Prepared source or preserved settlement differs from qualified inputs")

    gate = settled.get("gate_readback") or {}
    body = settled.get("gate_body")
    if (
        not gate.get("id")
        or not isinstance(body, str)
        or hashlib.sha256(body.encode()).hexdigest() != gate.get("sha256")
        or [c.get("body") for c in comments if c.get("id") == gate["id"]] != [body]
    ):
        raise ValueError("Original settlement gate readback unavailable")
    if not old.get("source_comment_id") or publication.working_source_readback(old, comments) != old["source_comment_id"]:
        raise ValueError("Original prepared source disposition unavailable")

    branch = selected.get("branch") or "stokowski-source/" + hashlib.sha256(
        json.dumps([issue.id, scope, old_run, selected], sort_keys=True).encode(),
    ).hexdigest()
    tree = publication.git(path, "rev-parse", selected["commit"] + "^{tree}")
    if (
        selected.get("tree", tree) != tree
        or (
            "tree" not in selected and old.get("resolved") != {"tree": tree, "branch": branch}
        )
        or publication.git(path, "remote", "get-url", "--all", "origin") != f"https://github.com/{repository}.git"
        or not publication.clean_head(path, {"candidate": selected["commit"], "branch": branch})
        or (path / publication.BINDING).exists()
    ):
        raise ValueError("Prepared source checkout differs from its clean exact edition")

    _archive_pinned(
        publication, path.resolve(), publication.WORKING_SOURCE,
        Path(f"working-source.run-{old_run}.archive.json"), source_sha256,
    )
    publication._save_working_source(path, {
        "issue_id": issue.id, "scope_sha256": scope, "run": run,
        "human_context_sha256": context, "selection": selected, "phase": "selected",
    })
