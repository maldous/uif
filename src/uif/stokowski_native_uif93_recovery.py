"""Preserve the approved UIF-93 review original during Core preparation."""

from __future__ import annotations

import asyncio
from functools import wraps
from hashlib import sha256
import json
import logging
import os
from pathlib import Path

try:
    from .stokowski_native_offmenu_author_runner import _owns_investigation
except ImportError:  # The immutable Foo launcher installs sibling modules.
    from stokowski_native_offmenu_author_runner import _owns_investigation


logger = logging.getLogger(__name__)
WORKSPACE = Path("/var/lib/uif-stokowski/native-core-workspaces/offmenu-workers-ai-20261123/UIF-93")
ISSUE_ID = "30967f61-791e-48aa-982a-e3e2ef43f651"
RUN = 15
SCOPE_SHA256 = "d0120b1492b4fc359b0add5534de7bbac50bebc2a03920ff3d3edfc2b4d8b333"
SOURCE_SHA256 = "26d949a3d7619a8fa75d57cc2593f15d4889455ccaaed4a7271814f7203419de"
SETTLEMENT_SHA256 = "a7a791e2c3fc70cf34a1fc7c68c8ebb77589ea838b22287722469175952b2481"
BINDING_SHA256 = "e1d9369a775b36cb61e7cd0bdf8df270067fa02abd27a2c7d776ec2cd76bd2a7"
REVIEW_INVOCATION = "a304f87c59524f75a5a6e18ef0bc6742"
ARCHIVE_NAME = f"superseded-source-free-review-uif93-run12-{REVIEW_INVOCATION}.json"
STATE_COMMENT = "107ec6b6-e127-4466-8e58-9660b1b4af68"
STATE_COMMENT_SHA256 = "93068b0f41c56dbccb80928dc8f46fce30cede091218eb7d28f17a3eecda60bf"
REVIEW_COMMENT = "0b8bb433-3861-47cb-8c8c-70b31b99b9dd"
REVIEW_COMMENT_SHA256 = "b29e20d87b416ddd3f22aa819a447dab4f35ecc4752483e2a025ac7037f16327"
SOURCE_COMMENT = "76976946-060a-4467-9c23-7ef8c189bd0b"
PRIOR_HEAD = "56026538d15d29f6f5afd427294a82be69557908"
REPOSITORY = "maldous/offmenu"
SELECTION = {
    "repo": REPOSITORY,
    "ref": "refs/heads/develop",
    "commit": "cd8328ac6316a6654b6c53923be904cb8471b601",
}


def _pinned_bytes(publication, directory, name, digest):
    return publication._read_regular_bytes(
        name, dir_fd=directory, max_bytes=publication._EVIDENCE_FILE_LIMIT,
        expected_sha256=digest,
    )


def _preserve_binding(publication, directory) -> bool:
    name = publication.BINDING.name
    try:
        original = _pinned_bytes(publication, directory, name, BINDING_SHA256)
    except FileNotFoundError:
        _pinned_bytes(publication, directory, ARCHIVE_NAME, BINDING_SHA256)
        return False

    try:
        os.link(name, ARCHIVE_NAME, src_dir_fd=directory, dst_dir_fd=directory,
                follow_symlinks=False)
    except FileExistsError:
        # A previous invocation may have durably saved the original first.
        pass

    def identity(entry):
        info = os.stat(entry, dir_fd=directory, follow_symlinks=False)
        return info.st_dev, info.st_ino

    if (_pinned_bytes(publication, directory, ARCHIVE_NAME, BINDING_SHA256) != original
            or _pinned_bytes(publication, directory, name, BINDING_SHA256) != original
            or identity(name) != identity(ARCHIVE_NAME)):
        raise RuntimeError("UIF-93 review history does not bind the original active file")
    os.fsync(directory)
    os.unlink(name, dir_fd=directory)
    os.fsync(directory)
    return True


def _matches_original(owner, issue, path, attempt, task, publication) -> bool:
    return (
        issue.id == ISSUE_ID and issue.identifier == "UIF-93" and path == WORKSPACE
        and _owns_investigation(owner, ISSUE_ID, attempt, task)
        and owner._issue_state_runs.get(ISSUE_ID) == RUN
        and attempt.workspace_path == str(path) and not attempt.session_id
        and (owner.cfg.delivery or {}).get("repo") == REPOSITORY
        and publication.scope(issue) == SCOPE_SHA256
    )


def _readback_matches(publication, orchestrator, parse_latest_tracking, owner, current, comments):
    bodies = {c["id"]: c.get("body", "") for c in comments if "id" in c}
    review = bodies.get(REVIEW_COMMENT, "")
    ordered = sorted(comments, key=lambda c: c.get("createdAt") or "")
    latest_comment = next((c for c in reversed(ordered) if parse_latest_tracking([c])), {})
    latest = parse_latest_tracking([latest_comment]) or {}
    terminal = {orchestrator.state_key(s) for s in owner.cfg.terminal_linear_states()}
    return (
        orchestrator.state_key(current.state) == orchestrator.state_key(owner.cfg.linear_states.active)
        and all(b.state and orchestrator.state_key(b.state) in terminal for b in current.blocked_by)
        and (latest.get("type"), latest.get("state"), latest.get("run"), latest.get("workflow"))
        == ("state", "investigate", RUN, "default")
        and latest_comment.get("id") == STATE_COMMENT
        and sha256(bodies.get(STATE_COMMENT, "").encode()).hexdigest() == STATE_COMMENT_SHA256
        and sha256(review.encode()).hexdigest() == REVIEW_COMMENT_SHA256
        and not any(body.startswith(publication.INTENT_MARKER) for body in bodies.values())
    )


def install_uif93_recovery(orchestrator, publication, parse_latest_tracking) -> None:
    native_prepare = orchestrator.Orchestrator._prepare_working_source

    @wraps(native_prepare)
    async def prepare(owner, path, issue, comments):
        if (issue.id != ISSUE_ID or path != WORKSPACE
                or owner._issue_state_runs.get(ISSUE_ID) != RUN
                or publication._read_working_source(path).get("phase") != "selected"):
            return await native_prepare(owner, path, issue, comments)

        task = asyncio.current_task()
        attempt = owner.running.get(issue.id)
        if not _matches_original(owner, issue, path, attempt, task, publication):
            raise RuntimeError("UIF-93 original investigation custody requires reconciliation")
        current = await owner._publication_current_issue(issue)
        comments = await owner._publication_comments(issue.id)
        if (not _matches_original(owner, current, path, attempt, task, publication)
                or not _readback_matches(publication, orchestrator, parse_latest_tracking,
                                         owner, current, comments)):
            raise RuntimeError("UIF-93 original Linear tracking or custody requires reconciliation")

        directory = publication._open_scoped_directory(path, (".stokowski",))
        try:
            record = json.loads(_pinned_bytes(
                publication, directory, publication.WORKING_SOURCE.name, SOURCE_SHA256))
            _pinned_bytes(publication, directory, "settlement.json", SETTLEMENT_SHA256)
            if (record.get("human_context_sha256") != publication.human_context(comments)
                    or publication.working_source_readback(record, comments) != SOURCE_COMMENT
                    or record.get("selection") != SELECTION
                    or os.path.lexists(path / publication.RECORD)
                    or publication.git(path, "remote", "get-url", "--all", "origin")
                    != f"https://github.com/{REPOSITORY}.git"
                    or publication.git(path, "branch", "--show-current") != "develop"
                    or publication.git(path, "rev-parse", "HEAD^{commit}") != PRIOR_HEAD
                    or publication.git(path, "status", "--porcelain", "--untracked-files=all",
                                       "--", ".", ":!.stokowski")):
                raise RuntimeError("UIF-93 original workspace or working source requires reconciliation")
            if _preserve_binding(publication, directory):
                logger.info("Preserved UIF-93 run 12 review before native run 15 preparation",
                            extra={"linked_to": "UIF-93"})
        finally:
            os.close(directory)
        return await native_prepare(owner, path, issue, comments)

    orchestrator.Orchestrator._prepare_working_source = prepare
