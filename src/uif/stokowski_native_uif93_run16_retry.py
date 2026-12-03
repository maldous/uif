"""Receive the approved UIF-93 run 16 repair into one writable native attempt."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import wraps
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
from types import ModuleType

try:
    from .stokowski_native_offmenu_author_runner import (
        _directory_identity,
        _owns_investigation,
    )
except ImportError:  # The immutable Foo launcher installs sibling modules.
    from stokowski_native_offmenu_author_runner import (
        _directory_identity,
        _owns_investigation,
    )


logger = logging.getLogger(__name__)

WORKSPACE = Path("/var/lib/uif-stokowski/native-core-workspaces/offmenu-workers-ai-20261123/UIF-93")
ISSUE_ID = "30967f61-791e-48aa-982a-e3e2ef43f651"
ISSUE = "UIF-93"
RUN = 16
ATTEMPT = 1
GATE = "delivery-exception"
STAGE = "investigate"
REPOSITORY = "maldous/offmenu"
BASE = "develop"
BASELINE = "cd8328ac6316a6654b6c53923be904cb8471b601"
CANDIDATE = "d98cd8ccfffb0ea588f80f840b60cd0677e77d67"
CANDIDATE_TREE = "970fe30e27db2c0665eab5b8f91703a226f9ccfb"
BRANCH = "stokowski/uif-93/f7a65f186edc4fbca00acfdd698a1d11"
SCOPE_SHA256 = "d0120b1492b4fc359b0add5534de7bbac50bebc2a03920ff3d3edfc2b4d8b333"

WORKING_SOURCE_SHA256 = "059d39d6f8675b434752d18905834346c8fe575db5601e2be7fcfbdf6b2cb7b1"
REVIEW_BINDING_SHA256 = "f39f1cbae5663365160adbf4a20d28c32e2012a8acc863ea36c3a549f4c4a7ef"
SETTLEMENT_SHA256 = "7985f0cabbe868ff5ed301e11152db2439c0446289fa9f1b4be8965ba1bc70f4"
EVIDENCE_SHA256 = "dc28b3e6e9fbd043fe26c8688de43eaf918ca356572d8d4d4b7d36f249d5a43c"
EVIDENCE = Path(
    ".stokowski/retained-reports/"
    "d5fabcebe39fe937f5f73c559c9f17915c7b722aa20836f58e406c39cd3b4513/evidence.json"
)
SETTLEMENT_ARCHIVE = Path(
    "uif93-run16-read-only-settlement-7985f0cabbe868ff5ed301e11152db243.json"
)
REVIEW_ARCHIVE = Path(
    "uif93-run15-review-binding-a55c5574727a47b69f0df92461a88c21.json"
)

REVIEW_COMMENT = "c38f5fb2-88d0-4e21-85f9-6db5b669faad"
REVIEW_COMMENT_SHA256 = "fc1c5b2c0a97934541a2e4b6bf50f6e73c985bcb899eb3c40689d6814e9be4cb"
REWORK_COMMENT = "5a7c75be-779f-4d93-a647-5a3e29858a87"
REWORK_COMMENT_SHA256 = "ce25a3a99fdb0650ec4b78a5eceb27562078745131c7ab797cf537b919bb63cf"
REWORK_CREATED_AT = "2026-12-03T03:32:10.387Z"
STATE_COMMENT = "dff65c62-f962-4121-b46f-5a811b9faf73"
STATE_COMMENT_SHA256 = "f30aaa290211e6274f1a5eb1625e8dc631f4efeb01214d47cd6e65a573fb81cf"
REPORT_COMMENT = "455a7b7e-c601-4481-bd6c-d3c344d17747"
REPORT_COMMENT_SHA256 = "58d5ff382f01ebd2dc491200d998858759bf6cec9d63de0b8f1df1f2d41321d9"
GATE_COMMENT = "18b3f809-c693-45e9-8561-0f4753d8ff8c"
GATE_COMMENT_SHA256 = "4c496205db508ac1401bb4d4bbf3fb7500e72f0b719ae90d16a6a30c208bc108"
REVIEW_INVOCATION = "a55c5574727a47b69f0df92461a88c21"
SESSION_ID = "01a239f6-66cb-7390-ae16-38bd4e74f570"

RECEIVING_PURPOSE = "uif93-run16-approved-writable-retry"
RETRY_SCHEMA = "uif93-run16-native-retry/1"


@dataclass(frozen=True)
class ReceivingAuthority:
    owner: object
    attempt: object
    task: asyncio.Task


@dataclass(frozen=True)
class WritableTurn:
    owner: object
    attempt: object
    task: asyncio.Task
    workspace: Path
    record: dict
    directory: tuple[int, int]


def _digest(value: bytes | str) -> str:
    if isinstance(value, str):
        value = value.encode()
    return sha256(value).hexdigest()


def _json_digest(value: dict) -> str:
    return _digest(json.dumps(value, sort_keys=True))


def _comment(comments: list[dict], identifier: str, digest: str) -> dict:
    matches = [comment for comment in comments if comment.get("id") == identifier]
    if len(matches) != 1 or _digest(matches[0].get("body", "")) != digest:
        raise ValueError(f"UIF-93 native comment changed: {identifier}")
    return matches[0]


def _pinned_json(publication: ModuleType, path: Path, name: Path, digest: str) -> dict:
    directory = publication._open_scoped_directory(path, (".stokowski",))
    try:
        payload = publication._read_regular_bytes(
            name.name,
            dir_fd=directory,
            max_bytes=publication._EVIDENCE_FILE_LIMIT,
            expected_sha256=digest,
        )
    finally:
        os.close(directory)
    value = json.loads(payload)
    if not isinstance(value, dict):
        raise ValueError(f"UIF-93 native record is not an object: {name}")
    return value


def _pinned_relative(publication: ModuleType, path: Path, relative: Path, digest: str) -> bytes:
    directory = publication._open_scoped_directory(path, relative.parts[:-1])
    try:
        return publication._read_regular_bytes(
            relative.name,
            dir_fd=directory,
            max_bytes=publication._EVIDENCE_FILE_LIMIT,
            expected_sha256=digest,
        )
    finally:
        os.close(directory)


def _archive_pinned(
    publication: ModuleType,
    path: Path,
    source: Path,
    archive: Path,
    digest: str,
) -> None:
    """Hard-link exact old bytes before Core atomically replaces the active file."""
    directory = publication._open_scoped_directory(path, (".stokowski",))
    try:
        original = publication._read_regular_bytes(
            source.name,
            dir_fd=directory,
            max_bytes=publication._EVIDENCE_FILE_LIMIT,
            expected_sha256=digest,
        )
        try:
            os.link(
                source.name,
                archive.name,
                src_dir_fd=directory,
                dst_dir_fd=directory,
                follow_symlinks=False,
            )
        except FileExistsError:
            pass
        retained = publication._read_regular_bytes(
            archive.name,
            dir_fd=directory,
            max_bytes=publication._EVIDENCE_FILE_LIMIT,
            expected_sha256=digest,
        )
        source_stat = os.stat(source.name, dir_fd=directory, follow_symlinks=False)
        archive_stat = os.stat(archive.name, dir_fd=directory, follow_symlinks=False)
        if retained != original or (source_stat.st_dev, source_stat.st_ino) != (
            archive_stat.st_dev,
            archive_stat.st_ino,
        ):
            raise RuntimeError("UIF-93 original archive is not the active-file hard link")
        os.fsync(directory)
    finally:
        os.close(directory)


def _source_records(publication: ModuleType, path: Path) -> tuple[dict, dict]:
    source = _pinned_json(publication, path, publication.WORKING_SOURCE, WORKING_SOURCE_SHA256)
    binding = _pinned_json(publication, path, publication.BINDING, REVIEW_BINDING_SHA256)
    if source != {
        "human_context_sha256": "d9d30643724ae463f27ca39b7636cdd605c25ba7229e80cda2a06bf701f580e3",
        "issue_id": ISSUE_ID,
        "phase": "prepared",
        "prior_branch": "develop",
        "prior_head": "56026538d15d29f6f5afd427294a82be69557908",
        "resolved": {
            "branch": "stokowski-source/65d079ddb16fb3c2d9b911788314fd9b63fda003959737f58886ed8568ac2e12",
            "tree": "336da404d5ddf7bb087841af8a44a01530194425",
        },
        "run": 15,
        "scope_sha256": SCOPE_SHA256,
        "selection": {"commit": BASELINE, "ref": "refs/heads/develop", "repo": REPOSITORY},
        "source_comment_id": "76976946-060a-4467-9c23-7ef8c189bd0b",
    }:
        raise ValueError("UIF-93 prepared source changed")
    expected_binding = {
        "base": BASE,
        "branch": BRANCH,
        "candidate": CANDIDATE,
        "human_context_sha256": source["human_context_sha256"],
        "integration_baseline": BASELINE,
        "invocation": REVIEW_INVOCATION,
        "issue": ISSUE,
        "issue_id": ISSUE_ID,
        "kind": "git",
        "repo": REPOSITORY,
        "run": 15,
        "scope_sha256": SCOPE_SHA256,
        "state": "independent-review",
    }
    if binding != expected_binding:
        raise ValueError("UIF-93 reviewed candidate binding changed")
    return source, binding


def _candidate_observation(publication: ModuleType, path: Path, issue, relative: Path) -> dict:
    if path != WORKSPACE or relative != EVIDENCE or issue.id != ISSUE_ID or issue.identifier != ISSUE:
        raise ValueError("UIF-93 retry candidate scope changed")
    if publication.scope(issue) != SCOPE_SHA256:
        raise ValueError("UIF-93 retry issue scope changed")
    source, binding = _source_records(publication, path)
    evidence = publication.verified_stage_evidence(
        path, relative, max_bytes=publication._EVIDENCE_FILE_LIMIT)
    _pinned_relative(publication, path, relative, EVIDENCE_SHA256)
    context = evidence.get("context") or {}
    report = evidence.get("report")
    if (
        evidence.get("state") != STAGE
        or evidence.get("run") != RUN
        or context.get("issue_id") != ISSUE_ID
        or context.get("issue") != ISSUE
        or context.get("issue_scope_sha256") != SCOPE_SHA256
        or context.get("attempt") != 0
        or context.get("session_id") != SESSION_ID
        or context.get("workflow") != "default"
        or not isinstance(report, dict)
        or report.get("verdict") != "blocked"
        or report.get("changes") != []
        or evidence.get("artifacts") != []
    ):
        raise ValueError("UIF-93 run 16 retained report binding changed")
    if publication.git(path, "remote", "get-url", "--all", "origin") != f"https://github.com/{REPOSITORY}.git":
        raise ValueError("UIF-93 retry origin changed")
    remote = publication.git(path, "ls-remote", "--exit-code", "origin", f"refs/heads/{BASE}").split()
    if remote != [BASELINE, f"refs/heads/{BASE}"]:
        raise ValueError("UIF-93 retry integration baseline changed")
    if (
        publication.git(path, "rev-parse", f"refs/remotes/origin/{BASE}") != BASELINE
        or publication.git(path, "rev-parse", "HEAD^{commit}") != CANDIDATE
        or publication.git(path, "rev-parse", "HEAD^{tree}") != CANDIDATE_TREE
        or publication.git(path, "rev-parse", "HEAD^") != BASELINE
        or publication.git(path, "branch", "--show-current") != BRANCH
        or publication.git(path, "status", "--porcelain", "--untracked-files=all", "--", ".", ":!.stokowski")
    ):
        raise ValueError("UIF-93 retry checkout changed")
    return {
        "archive": str(relative),
        "base": BASE,
        "branch": BRANCH,
        "candidate": CANDIDATE,
        "evidence_sha256": EVIDENCE_SHA256,
        "integration_baseline": BASELINE,
        "issue_id": ISSUE_ID,
        "prior_review_invocation": REVIEW_INVOCATION,
        "receiving_kind": RECEIVING_PURPOSE,
        "repo": REPOSITORY,
        "run": RUN,
        "scope_sha256": SCOPE_SHA256,
        "source_sha256": WORKING_SOURCE_SHA256,
        "tree": CANDIDATE_TREE,
        "review_binding": binding,
        "working_source": source,
    }


def _original_matches(publication: ModuleType, issue, comments: list[dict], original: dict) -> bool:
    try:
        gate = _comment(comments, GATE_COMMENT, GATE_COMMENT_SHA256)
        report = _comment(comments, REPORT_COMMENT, REPORT_COMMENT_SHA256)
        state = _comment(comments, STATE_COMMENT, STATE_COMMENT_SHA256)
        rework = _comment(comments, REWORK_COMMENT, REWORK_COMMENT_SHA256)
        review = _comment(comments, REVIEW_COMMENT, REVIEW_COMMENT_SHA256)
    except ValueError:
        return False
    if not (
        review.get("createdAt", "") < rework.get("createdAt", "")
        < state.get("createdAt", "") < report.get("createdAt", "") < gate.get("createdAt", "")
    ):
        return False
    report_body = report["body"]
    return (
        issue.id == ISSUE_ID
        and issue.identifier == ISSUE
        and publication.scope(issue) == SCOPE_SHA256
        and original.get("issue_id") == ISSUE_ID
        and original.get("identifier") == ISSUE
        and original.get("state") == STAGE
        and original.get("run") == RUN
        and original.get("attempt") == 0
        and original.get("kind") == "worker"
        and original.get("phase") == "complete"
        and original.get("event") == "report-blocked"
        and original.get("target") == GATE
        and original.get("scope_sha256") == SCOPE_SHA256
        and original.get("session_id") == SESSION_ID
        and original.get("report_posted") is True
        and original.get("expected_report_body") == report_body
        and original.get("gate_body") == gate["body"]
        and original.get("gate_readback") == {"id": GATE_COMMENT, "sha256": GATE_COMMENT_SHA256}
        and original.get("state_readback") == {"id": ISSUE_ID, "state": "Blocked"}
        and isinstance(original.get("report"), dict)
        and original["report"].get("verdict") == "blocked"
        and original["report"].get("changes") == []
        and f"\n{EVIDENCE}\n" in report_body
    )


def _receiver_matches(publication: ModuleType, parse_tracking, owner, issue, comments, record) -> bool:
    retry = record.get("uif93_retry")
    proof = record.get("receiving") or {}
    readback = record.get("receiving_readback") or {}
    matches = [comment for comment in comments if comment.get("id") == readback.get("id")]
    latest = owner._delivery_tracking(parse_tracking(comments))
    terminal = {name.strip().lower().replace(" ", "-")
                for name in owner.cfg.terminal_linear_states()}
    dependencies_terminal = all(
        blocker.state and blocker.state.lower().replace(" ", "-") in terminal
        for blocker in issue.blocked_by
    )
    return (
        issue.id == ISSUE_ID
        and issue.identifier == ISSUE
        and issue.state == owner.cfg.linear_states.active
        and dependencies_terminal
        and publication.scope(issue) == SCOPE_SHA256
        and record.get("issue_id") == ISSUE_ID
        and record.get("kind") == "checkpoint-receiving"
        and record.get("state") == STAGE
        and record.get("run") == RUN
        and record.get("origin_gate") == GATE
        and record.get("phase") == "complete"
        and record.get("receiving_state_readback") == owner.cfg.linear_states.active
        and proof.get("purpose") == RECEIVING_PURPOSE
        and proof.get("candidate", {}).get("candidate") == CANDIDATE
        and retry is not None
        and retry.get("schema") == RETRY_SCHEMA
        and retry.get("attempt") == ATTEMPT
        and retry.get("candidate") == CANDIDATE
        and len(matches) == 1
        and matches[0].get("body") == record.get("rework_body")
        and _digest(matches[0]["body"]) == readback.get("sha256")
        and latest == owner._delivery_tracking(parse_tracking([matches[0]]))
        and publication.human_context(comments) == proof.get("human_context_sha256")
        and not any(c.get("body", "").startswith(publication.INTENT_MARKER) for c in comments)
    )


def _retry_record(publication: ModuleType, owner, issue) -> dict | None:
    path = owner._settlement_path(issue)
    try:
        record = publication.read(path, Path(".stokowski/settlement.json"))
    except (FileNotFoundError, ValueError, OSError, json.JSONDecodeError):
        return None
    retry = record.get("uif93_retry")
    if (
        record.get("issue_id") != ISSUE_ID
        or record.get("kind") != "checkpoint-receiving"
        or record.get("state") != STAGE
        or record.get("run") != RUN
        or record.get("origin_gate") != GATE
        or record.get("phase") != "complete"
        or not isinstance(retry, dict)
        or retry.get("schema") != RETRY_SCHEMA
        or retry.get("attempt") != ATTEMPT
        or retry.get("candidate") != CANDIDATE
    ):
        return None
    return record


def _owns_retry(owner, issue, attempt, task) -> bool:
    return (
        issue.id == ISSUE_ID
        and issue.identifier == ISSUE
        and attempt is not None
        and attempt.attempt == ATTEMPT
        and _owns_investigation(owner, ISSUE_ID, attempt, task)
        and owner._issue_state_runs.get(ISSUE_ID) == RUN
        and attempt.workspace_path == str(WORKSPACE)
        and not attempt.session_id
    )


def install_uif93_run16_retry(
    orchestrator: ModuleType,
    publication: ModuleType,
    parse_tracking,
) -> None:
    """Install one exact receiving and writable retry without changing Core."""
    orchestrator_type = orchestrator.Orchestrator
    native_recover = orchestrator_type._recover_checkpoint_review
    native_settle = orchestrator_type._settle_checkpoint_receiving
    native_authority = orchestrator_type._delivery_authority
    native_candidate = publication.checkpoint_receiving_candidate
    native_is_eligible = orchestrator_type._is_eligible
    native_dispatch = orchestrator_type._dispatch
    native_schedule_retry = orchestrator_type._schedule_retry
    native_new_settlement = orchestrator_type._new_settlement
    native_save_settlement = orchestrator_type._save_settlement
    native_prepare = orchestrator_type._prepare_working_source
    native_run = orchestrator.run_turn
    receiving: ContextVar[ReceivingAuthority | None] = ContextVar(
        "uif93_run16_receiving_authority", default=None)
    writable: ContextVar[WritableTurn | None] = ContextVar(
        "uif93_run16_writable_turn", default=None)
    launched_settlement: ContextVar[tuple | None] = ContextVar(
        "uif93_run16_launched_settlement", default=None)

    async def recover(owner, issue, comments, tracking, gate, *, revalidate=False):
        if not (
            issue.id == ISSUE_ID
            and issue.identifier == ISSUE
            and gate == GATE
            and tracking
            and tracking.get("type") == "gate"
            and tracking.get("state") == GATE
            and tracking.get("status") == "waiting"
            and tracking.get("run") == RUN
        ):
            return await native_recover(
                owner, issue, comments, tracking, gate, revalidate=revalidate)
        task = owner._tasks.get(issue.id)
        gate_cfg = owner._states_for(issue).get(GATE)
        stage_cfg = owner._states_for(issue).get(STAGE)
        path = owner._settlement_path(issue)
        if (
            owner.project_name != "OffMenu"
            or owner._workflow_name_for(issue) != "default"
            or not gate_cfg
            or gate_cfg.type != "gate"
            or gate_cfg.allow_approval
            or not stage_cfg
            or stage_cfg.type != "agent"
            or stage_cfg.runner != "codex"
            or (stage_cfg.permission_mode or owner.cfg.claude.permission_mode) != "plan"
            or issue.state != owner.cfg.linear_states.blocked
            or issue.id in owner.running
            or issue.id in owner.claimed
            or issue.id in owner.retry_attempts
            or (task is not None and not task.done())
            or owner._pending_gates.get(issue.id) != GATE
            or owner._issue_current_state.get(issue.id) != GATE
            or owner._issue_state_runs.get(issue.id) != RUN
            or tracking.get("context") != owner._management_context(issue, comments)
            or not owner._has_slot()[0]
            or any(
                not blocker.state
                or orchestrator.state_key(blocker.state)
                not in {orchestrator.state_key(name) for name in owner.cfg.terminal_linear_states()}
                for blocker in issue.blocked_by
            )
        ):
            return False
        try:
            original = _pinned_json(
                publication, path, Path("settlement.json"), SETTLEMENT_SHA256)
            _source_records(publication, path)
        except (FileNotFoundError, ValueError, RuntimeError, OSError, json.JSONDecodeError):
            return False
        if not _original_matches(publication, issue, comments, original):
            return False
        if owner._delivery_tracking(parse_tracking(comments)) != tracking:
            return False
        if revalidate:
            current = await owner._publication_current_issue(issue)
            latest = await owner._publication_comments(issue.id)
            return await owner._recover_checkpoint_review(
                current,
                latest,
                owner._delivery_tracking(parse_tracking(latest)),
                gate,
            )
        candidate = await asyncio.to_thread(
            _candidate_observation, publication, path, issue, EVIDENCE)
        current = await owner._publication_current_issue(issue)
        latest = await owner._publication_comments(issue.id)
        if (
            current.state != issue.state
            or publication.scope(current) != SCOPE_SHA256
            or publication.human_context(latest) != publication.human_context(comments)
            or owner._delivery_tracking(parse_tracking(latest)) != tracking
            or not _original_matches(publication, current, latest, original)
            or issue.id in owner.running
            or issue.id in owner.claimed
            or (owner._tasks.get(issue.id) is not None and not owner._tasks[issue.id].done())
            or owner._pending_gates.get(issue.id) != GATE
        ):
            return False
        _archive_pinned(
            publication, path, Path("settlement.json"), SETTLEMENT_ARCHIVE, SETTLEMENT_SHA256)
        _archive_pinned(
            publication, path, publication.BINDING, REVIEW_ARCHIVE, REVIEW_BINDING_SHA256)
        proof = {
            "candidate": candidate,
            "current_receiving_run": RUN,
            "human_context_sha256": publication.human_context(latest),
            "linear_state": current.state,
            "native_stage_custody_contract": owner._native_stage_custody_contract(current, STAGE),
            "original_gate_id": GATE_COMMENT,
            "original_report_id": REPORT_COMMENT,
            "original_report_sha256": REPORT_COMMENT_SHA256,
            "original_result_run": RUN,
            "original_review_id": REVIEW_COMMENT,
            "original_review_sha256": REVIEW_COMMENT_SHA256,
            "original_settlement_sha256": _json_digest(original),
            "original_settlement_raw_sha256": SETTLEMENT_SHA256,
            "purpose": RECEIVING_PURPOSE,
        }
        return owner._begin_checkpoint_receiving(
            current, original, GATE, STAGE, RUN, proof)

    async def settle(owner, issue, attempt):
        record = attempt.settlement_record
        proof = record.get("receiving") if isinstance(record, dict) else None
        if issue.id != ISSUE_ID or not isinstance(proof, dict) or proof.get("purpose") != RECEIVING_PURPOSE:
            return await native_settle(owner, issue, attempt)
        if (
            owner.running.get(issue.id) is not attempt
            or owner._tasks.get(issue.id) is not asyncio.current_task()
            or issue.id not in owner.claimed
            or record.get("state") != STAGE
            or record.get("run") != RUN
            or record.get("origin_gate") != GATE
            or record.get("original_settlement", {}).get("session_id") != SESSION_ID
        ):
            raise RuntimeError("UIF-93 receiving custody changed")
        token = receiving.set(ReceivingAuthority(owner, attempt, asyncio.current_task()))
        try:
            result = await native_settle(owner, issue, attempt)
        finally:
            receiving.reset(token)
        current = await owner._publication_current_issue(issue)
        comments = await owner._publication_comments(issue.id)
        if (
            current.state != owner.cfg.linear_states.active
            or owner.running.get(issue.id) is not attempt
            or record.get("receiving_state_readback") != owner.cfg.linear_states.active
            or proof.get("candidate") != _candidate_observation(
                publication, owner._settlement_path(issue), current, EVIDENCE)
            or publication.human_context(comments) != proof.get("human_context_sha256")
        ):
            raise RuntimeError("UIF-93 receiving readback changed before retry admission")
        record["uif93_retry"] = {
            "attempt": ATTEMPT,
            "candidate": CANDIDATE,
            "phase": "admitted",
            "prior_review_binding_sha256": REVIEW_BINDING_SHA256,
            "schema": RETRY_SCHEMA,
            "source_sha256": WORKING_SOURCE_SHA256,
        }
        owner._save_settlement(issue, record)
        return result

    def delivery_authority(owner, role):
        proof = receiving.get()
        if (
            role is None
            and proof is not None
            and proof.owner is owner
            and proof.task is asyncio.current_task()
            and owner.running.get(ISSUE_ID) is proof.attempt
            and proof.attempt.settlement_record.get("receiving", {}).get("purpose") == RECEIVING_PURPOSE
        ):
            return {**owner.cfg.delivery, "_native_retry_purpose": RECEIVING_PURPOSE}
        return native_authority(owner, role)

    def receiving_candidate(path, issue, run, authority, relative):
        if authority.get("_native_retry_purpose") != RECEIVING_PURPOSE:
            return native_candidate(path, issue, run, authority, relative)
        if run != RUN or authority.get("repo") != REPOSITORY or authority.get("base") != BASE:
            raise ValueError("UIF-93 receiving authority changed")
        return _candidate_observation(publication, path, issue, relative)

    def is_eligible(owner, issue, *, retry_entry=None):
        if issue.id == ISSUE_ID:
            record = _retry_record(publication, owner, issue)
            if record is not None:
                phase = record["uif93_retry"].get("phase")
                if phase == "admitted":
                    return native_is_eligible(owner, issue, retry_entry=retry_entry)
                if phase == "launch-started":
                    return False
        return native_is_eligible(owner, issue, retry_entry=retry_entry)

    def dispatch(owner, issue, attempt_num=None):
        if issue.id != ISSUE_ID:
            return native_dispatch(owner, issue, attempt_num=attempt_num)
        record = _retry_record(publication, owner, issue)
        if record is None:
            return native_dispatch(owner, issue, attempt_num=attempt_num)
        retry = record["uif93_retry"]
        if retry.get("phase") != "admitted" or attempt_num not in (None, ATTEMPT):
            owner._release_slot(issue.id)
            return None
        if (
            owner.project_name != "OffMenu"
            or owner._issue_current_state.get(issue.id) != STAGE
            or owner._issue_state_runs.get(issue.id) != RUN
            or issue.state != owner.cfg.linear_states.active
            or issue.id not in owner._slot_held
            or issue.id in owner.running
            or issue.id in owner.claimed
            or owner._pending_gates.get(issue.id) is not None
        ):
            owner._release_slot(issue.id)
            raise RuntimeError("UIF-93 retry dispatch custody changed")
        try:
            _candidate_observation(
                publication, owner._settlement_path(issue), issue, EVIDENCE)
            retry["phase"] = "launch-started"
            owner._save_settlement(issue, record)
        except Exception:
            owner._release_slot(issue.id)
            raise
        native_dispatch(owner, issue, attempt_num=ATTEMPT)
        attempt = owner.running.get(issue.id)
        if attempt is None or attempt.attempt != ATTEMPT or owner._tasks.get(issue.id) is None:
            owner._release_slot(issue.id)
            raise RuntimeError("UIF-93 retry launch outcome requires reconciliation")
        logger.info(
            "Registered approved UIF-93 run 16 writable retry attempt=1",
            extra={"linked_to": ISSUE},
        )
        return None

    def schedule_retry(owner, issue, attempt_num, delay_ms, error=None):
        if issue.id == ISSUE_ID:
            record = _retry_record(publication, owner, issue)
            if (
                record is not None
                and record["uif93_retry"].get("phase") == "launch-started"
                and attempt_num == ATTEMPT + 1
                and owner._issue_current_state.get(issue.id) == STAGE
                and owner._issue_state_runs.get(issue.id) == RUN
                and issue.id in owner.claimed
                and issue.id not in owner.running
                and (
                    owner._tasks.get(issue.id) is None
                    or owner._tasks[issue.id].done()
                )
            ):
                owner.claimed.discard(issue.id)
                logger.warning(
                    "UIF-93 approved retry ended without accepted settlement; no automatic replay",
                    extra={"linked_to": ISSUE},
                )
                return None
        return native_schedule_retry(owner, issue, attempt_num, delay_ms, error=error)

    def save_settlement(owner, issue, record):
        proof = launched_settlement.get()
        if (
            proof is not None
            and proof[0] is owner
            and proof[1] is owner.running.get(issue.id)
            and issue.id == ISSUE_ID
            and record.get("kind") == "worker"
            and record.get("state") == STAGE
            and record.get("run") == RUN
            and record.get("attempt") == ATTEMPT
        ):
            record["uif93_retry_launch"] = proof[2]
        return native_save_settlement(owner, issue, record)

    def new_settlement(owner, issue, attempt, event=None, kind="worker"):
        record = _retry_record(publication, owner, issue) if issue.id == ISSUE_ID else None
        if (
            record is None
            or record["uif93_retry"].get("phase") != "launch-started"
            or kind != "worker"
            or attempt.attempt != ATTEMPT
            or attempt.state_name != STAGE
            or owner._issue_state_runs.get(issue.id) != RUN
            or owner.running.get(issue.id) is not attempt
            or owner._tasks.get(issue.id) is not asyncio.current_task()
            or issue.id not in owner.claimed
        ):
            return native_new_settlement(owner, issue, attempt, event, kind)
        receipt = {
            **record["uif93_retry"],
            "receiving_readback": record.get("receiving_readback"),
        }
        token = launched_settlement.set((owner, attempt, receipt))
        try:
            return native_new_settlement(owner, issue, attempt, event, kind)
        finally:
            launched_settlement.reset(token)

    @wraps(native_prepare)
    async def prepare(owner, path, issue, comments):
        writable.set(None)
        attempt = owner.running.get(issue.id)
        task = asyncio.current_task()
        if not _owns_retry(owner, issue, attempt, task):
            return await native_prepare(owner, path, issue, comments)
        record = _retry_record(publication, owner, issue)
        if record is None or record["uif93_retry"].get("phase") != "launch-started":
            raise RuntimeError("UIF-93 retry admission receipt unavailable")
        current = await owner._publication_current_issue(issue)
        latest = await owner._publication_comments(issue.id)
        if not _receiver_matches(publication, parse_tracking, owner, current, latest, record):
            raise RuntimeError("UIF-93 retry current receiving readback changed")
        prior = [comment for comment in latest if comment.get("createdAt", "") <= REWORK_CREATED_AT]
        if (
            _comment(prior, REWORK_COMMENT, REWORK_COMMENT_SHA256) is None
            or publication.human_context(prior)
            != _source_records(publication, path)[0]["human_context_sha256"]
        ):
            raise RuntimeError("UIF-93 retry historical rework input changed")
        prepared = await native_prepare(owner, path, issue, prior)
        source, _ = _source_records(publication, path)
        if (
            prepared != source
            or _candidate_observation(publication, path, current, EVIDENCE)["candidate"]
            != CANDIDATE
        ):
            raise RuntimeError("UIF-93 retry preparation changed the reviewed candidate")
        directory = _directory_identity(path)
        if directory is None:
            raise RuntimeError("UIF-93 retry workspace identity unavailable")
        writable.set(WritableTurn(owner, attempt, task, path, source, directory))
        return prepared

    @wraps(native_run)
    async def run_turn(runner_type, claude_cfg, hooks_cfg, prompt, workspace_path, issue,
                       attempt, on_event=None, on_pid=None, env=None):
        proof = writable.get()
        writable.set(None)
        if proof is not None:
            if (
                issue.id != ISSUE_ID
                or issue.identifier != ISSUE
                or attempt.attempt != ATTEMPT
                or attempt.state_name != STAGE
                or proof.owner._issue_state_runs.get(issue.id) != RUN
                or proof.owner.running.get(issue.id) is not attempt
                or proof.attempt is not attempt
                or proof.task is not asyncio.current_task()
                or proof.workspace != workspace_path
                or proof.directory != _directory_identity(workspace_path)
                or runner_type != "codex"
                or claude_cfg.permission_mode != "plan"
                or hooks_cfg.before_run
                or not _owns_retry(proof.owner, issue, attempt, proof.task)
            ):
                raise RuntimeError("UIF-93 retry cannot enter writable mode")
            current = await proof.owner._publication_current_issue(issue)
            comments = await proof.owner._publication_comments(issue.id)
            record = _retry_record(publication, proof.owner, current)
            if (
                record is None
                or record["uif93_retry"].get("phase") != "launch-started"
                or not _receiver_matches(publication, parse_tracking, proof.owner, current, comments, record)
                or publication._read_working_source(workspace_path) != proof.record
                or _candidate_observation(publication, workspace_path, current, EVIDENCE)["candidate"] != CANDIDATE
            ):
                raise RuntimeError("UIF-93 retry writable boundary changed")
            claude_cfg = replace(claude_cfg, permission_mode="auto")
            logger.info(
                "Approved UIF-93 run 16 attempt=1 using workspace-write",
                extra={"linked_to": ISSUE},
            )
        return await native_run(
            runner_type,
            claude_cfg,
            hooks_cfg,
            prompt,
            workspace_path,
            issue,
            attempt,
            on_event=on_event,
            on_pid=on_pid,
            env=env,
        )

    orchestrator_type._recover_checkpoint_review = recover
    orchestrator_type._settle_checkpoint_receiving = settle
    orchestrator_type._delivery_authority = delivery_authority
    publication.checkpoint_receiving_candidate = receiving_candidate
    orchestrator_type._is_eligible = is_eligible
    orchestrator_type._dispatch = dispatch
    orchestrator_type._schedule_retry = schedule_retry
    orchestrator_type._save_settlement = save_settlement
    orchestrator_type._new_settlement = new_settlement
    orchestrator_type._prepare_working_source = prepare
    orchestrator.run_turn = run_turn
