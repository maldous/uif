"""Receive UIF-1361's approved publication original through native settlement."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path


ISSUE = "UIF-1361"
ISSUE_ID = "a3df3215-cdae-498f-83f1-25bff74de105"
OPERATION = "03218eca22cd497a8f322908be7a82cd"
COMMIT = "28e7a883eed165c8eced50dac58e83ec9270c695"
BASELINE = "414fd1d9ecfa880f5efffa2fcdc4e4fe1c3c4892"
SCOPE = "51d01f7255299fbf849b84de3268fb7fc433af7054e7efb630fdac23842fc54f"
BRANCH = "stokowski/uif-1361/35bb8620f3034eae8341e9593b2fd7d9"
GATE = "delivery-exception"
GATE_ID = "6aaf198e-54e9-4a91-9726-adb6c1d6bd7c"
REVIEW_ID = "09ebfc28-2c33-40cc-9195-fdf8d1a31f09"
REPORT_ID = "d98dd649-9db4-4213-bb33-771e570b6297"
INTENT_ID = "6779fff5-4f52-4d4b-882b-4c75eff7ba59"
ORIGINAL_SHA256 = "349151921cc02c13a0e8993c445b5071383b54fcc2781417cc5d7c70039d4029"
SETTLEMENT = Path(".stokowski/settlement.json")
REVIEW_ARCHIVE = Path(".stokowski/retained-reports/fa913de1d3c733bbc86bd5a9a10d0531e9b2448c7a78243293e6854db3772408/evidence.json")
ORIGINAL_RECEIPT = Path(f"{ISSUE}-{OPERATION}-original-settlement.json")
CANDIDATE = {"archive": str(REVIEW_ARCHIVE), "run": 1, "commit": COMMIT}


def _sha256(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()


def _original_digest(record: dict) -> str:
    return _sha256(json.dumps(record, sort_keys=True, separators=(",", ":")))


def _comment(comments: list[dict], identifier: str) -> dict:
    matches = [comment for comment in comments if comment.get("id") == identifier]
    if len(matches) != 1:
        raise ValueError("Exact original Linear comment is unavailable")
    return matches[0]


def _original_comments(publication, comments, original, record):
    gate = _comment(comments, GATE_ID)
    review = _comment(comments, REVIEW_ID)
    report = _comment(comments, REPORT_ID)
    intent = _comment(comments, INTENT_ID)
    if (
        gate["body"] != original["gate_body"]
        or _sha256(gate["body"]) != original["gate_readback"]["sha256"]
        or report["body"] != original["expected_report_body"]
        or not publication.tracked_acceptance(record, [review])
        or publication.tracked_intent(record, [intent]) != record["publication_intent"]
        or publication.tracked_intent(record, comments) != record["publication_intent"]
        or publication.human_context(comments) != record["binding"]["human_context_sha256"]
    ):
        raise ValueError("Original publication, review or settlement changed")
    return {"original_report_id": REPORT_ID,
            "original_report_sha256": _sha256(report["body"]),
            "original_review_id": REVIEW_ID, "original_review_sha256": _sha256(review["body"])}


def _exact_record(publication, path, issue, authority):
    record = publication.accepted(path, issue, 1, authority)
    binding = record["binding"]
    expected = dict(issue=ISSUE, issue_id=ISSUE_ID, candidate=COMMIT, base="develop", repo="maldous/uif",
                    branch=BRANCH, integration_baseline=BASELINE, run=1, scope_sha256=SCOPE,
                    state="independent-review", kind="git")
    if (any(binding.get(key) != value for key, value in expected.items())
            or record.get("acceptance_kind") is not None
            or record.get("publication_intent") != {"binding": binding, "operation": OPERATION}
            or publication.read(path, publication.BINDING) != binding):
        raise ValueError("Recovery requires the exact approved publication original")
    return record


def _candidate_observation(publication, path, issue, authority):
    record = _exact_record(publication, path, issue, authority)
    review = publication.verified_stage_evidence(path, REVIEW_ARCHIVE, max_bytes=4 * 1024 * 1024)
    if (review.get("binding") != record["binding"] or review.get("report") != record["accepted_review"]
            or review.get("state") != "independent-review" or review.get("run") != 1
            or not review.get("context", {}).get("session_id")):
        raise ValueError("Original independent review archive changed")
    if (publication.git(path, "rev-parse", f"{COMMIT}^") != BASELINE
            or publication.git(path, "diff-tree", "--no-commit-id", "--name-only", "-r", COMMIT)
            != "docs/operations/business-as-usual.md"):
        raise ValueError("Original reviewed candidate scope changed")
    origin = "https://github.com/maldous/uif.git"
    if (publication.git(path, "remote", "get-url", "--all", "origin") != origin
            or publication.git(path, "remote", "get-url", "--push", "--all", "origin") != origin):
        raise ValueError("Original GitHub publisher destination changed")
    outcome = publication.observe(path, record)
    if outcome not in {"absent", "branch-present", "open", "merged"}:
        raise ValueError("Original GitHub publication outcome is unavailable")
    if outcome != "merged":
        ref = json.loads(publication.command(path, "gh", "api", "repos/maldous/uif/git/ref/heads/develop"))
        if ref.get("ref") != "refs/heads/develop" or ref.get("object", {}).get("sha") != BASELINE:
            raise ValueError("GitHub develop moved since the exact independent review")
    return record


def _idle_origin(controller, issue, original, tracking, parse_tracking) -> bool:
    task = controller._tasks.get(ISSUE_ID)
    return (issue.id == ISSUE_ID and issue.identifier == ISSUE and issue.state == "Blocked" and not issue.blocked_by
            and controller.project_name == "UIF" and controller._workflow_name_for(issue) == "docs-candidate"
            and controller._issue_state_runs.get(ISSUE_ID) == 1
            and controller._issue_current_state.get(ISSUE_ID) == GATE
            and controller._pending_gates.get(ISSUE_ID) == GATE
            and ISSUE_ID not in controller.running and ISSUE_ID not in controller.claimed
            and ISSUE_ID not in controller.retry_attempts and ISSUE_ID not in controller._slot_held
            and (task is None or task.done()) and controller._has_slot()[0]
            and _original_digest(original) == ORIGINAL_SHA256
            and tracking == parse_tracking([{"body": original["gate_body"]}]))


def install_publication_recovery(orchestrator, publication, parse_tracking) -> None:
    """Use the existing checkpoint receiver and ordinary native publish dispatch."""
    native_recover = orchestrator._recover_checkpoint_review
    native_candidate = publication.checkpoint_receiving_candidate
    native_preflight = orchestrator._publication_preflight
    native_announce = orchestrator._announce_state
    native_receiving_current = orchestrator._checkpoint_receiving_current

    async def recover(controller, issue, comments, tracking, gate, *, revalidate=False):
        if issue.id != ISSUE_ID or gate != GATE:
            return await native_recover(controller, issue, comments, tracking, gate, revalidate=revalidate)
        path = controller._settlement_path(issue)
        original = publication.read(path, SETTLEMENT)
        if not _idle_origin(controller, issue, original, tracking, parse_tracking):
            return False
        authority = controller._delivery_authority(controller._states_for(issue)["publish"].publication)
        record = await asyncio.to_thread(_candidate_observation, publication, path, issue, authority)
        current = await controller._publication_current_issue(issue)
        latest = await controller._publication_comments(issue.id)
        tracking = parse_tracking(latest)
        if (not _idle_origin(controller, current, publication.read(path, SETTLEMENT),
                             tracking, parse_tracking)
                or tracking.get("context") != controller._management_context(current, latest)
                or publication.scope(current) != SCOPE or publication.read(path, publication.RECORD) != record):
            return False
        proof = _original_comments(publication, latest, original, record)
        archive = controller.ledger.path.parent
        if (archive / ORIGINAL_RECEIPT).exists():
            if publication.read(archive, ORIGINAL_RECEIPT) != original:
                raise ValueError("Archived original settlement differs")
        else:
            publication.save(archive, ORIGINAL_RECEIPT, original)
        proof.update(publication_operation=OPERATION, candidate=CANDIDATE, linear_state=current.state,
                     human_context_sha256=record["binding"]["human_context_sha256"],
                     native_stage_custody_contract=controller._native_stage_custody_contract(issue, "publish"))
        return controller._begin_checkpoint_receiving(current, original, gate, "publish", 1, proof)

    def receiving_candidate(path, issue, run, authority, archive):
        if issue.id != ISSUE_ID or authority.get("role") != "publish":
            return native_candidate(path, issue, run, authority, archive)
        settlement = publication.read(path, SETTLEMENT)
        if (run != 1 or archive != REVIEW_ARCHIVE or settlement.get("state") != "publish"
                or settlement.get("kind") != "checkpoint-receiving"
                or settlement.get("receiving", {}).get("publication_operation") != OPERATION
                or _original_digest(settlement.get("original_settlement", {})) != ORIGINAL_SHA256):
            raise ValueError("Exact publication receiving is unavailable")
        _candidate_observation(publication, path, issue, authority)
        return CANDIDATE

    async def announce(controller, issue, state, run, *, dependency_change=None):
        if issue.id == ISSUE_ID and state == "publish" and run == 1 and dependency_change is None:
            path = controller._settlement_path(issue)
            receipt = publication.read(path, SETTLEMENT) if (path / SETTLEMENT).is_file() else {}
            if (receipt.get("phase") == "complete"
                    and receipt.get("receiving_state_readback") == controller.cfg.linear_states.active
                    and receipt.get("receiving", {}).get("publication_operation") == OPERATION
                    and _original_digest(receipt.get("original_settlement", {})) == ORIGINAL_SHA256):
                # The durable receiving marker already announces this stage and run.
                return
        return await native_announce(controller, issue, state, run, dependency_change=dependency_change)

    async def receiving_current(controller, issue, attempt):
        current, comments = await native_receiving_current(controller, issue, attempt)
        proof = attempt.settlement_record.get("receiving", {})
        if issue.id == ISSUE_ID and proof.get("publication_operation") == OPERATION:
            if current.blocked_by or (controller.pool is not None and controller.pool.is_paused("UIF")):
                raise ValueError("Current native publication hold changed")
        return current, comments

    async def preflight(controller, path, issue, run, authority):
        if issue.id != ISSUE_ID or run != 1:
            return await native_preflight(controller, path, issue, run, authority)
        original = publication.read(controller.ledger.path.parent, ORIGINAL_RECEIPT)
        if _original_digest(original) != ORIGINAL_SHA256:
            raise ValueError("Archived publication original changed")
        receipt = publication.read(path, SETTLEMENT)
        if (receipt.get("phase") != "complete" or receipt.get("receiving_state_readback") != controller.cfg.linear_states.active
                or receipt.get("receiving", {}).get("publication_operation") != OPERATION
                or _original_digest(receipt.get("original_settlement", {})) != ORIGINAL_SHA256):
            raise ValueError("Exact publication receiving receipt is unavailable")
        attempt = controller.running.get(ISSUE_ID)
        async def current_custody():
            current = await controller._publication_current_issue(issue)
            comments = await controller._publication_comments(issue.id)
            readback = receipt["receiving_readback"]
            marker = _comment(comments, readback["id"])
            if (current.state != controller.cfg.linear_states.active or publication.scope(current) != SCOPE
                    or current.blocked_by
                    or attempt is None or attempt.state_name != "publish"
                    or controller.running.get(ISSUE_ID) is not attempt or ISSUE_ID not in controller.claimed
                    or controller._tasks.get(ISSUE_ID) is not asyncio.current_task()
                    or controller._pending_gates.get(ISSUE_ID) is not None
                    or (controller.pool is not None and controller.pool.is_paused("UIF"))
                    or marker["body"] != receipt["rework_body"] or _sha256(marker["body"]) != readback["sha256"]
                    or parse_tracking(comments) != parse_tracking([marker])):
                raise ValueError("Current native publication custody changed")
            return current, comments

        current, _ = await current_custody()
        record = await asyncio.to_thread(_candidate_observation, publication, path, current, authority)
        _, comments = await current_custody()
        _original_comments(publication, comments, original, record)
        publication_receipt = await native_preflight(controller, path, issue, run, authority)
        _, comments = await current_custody()
        _original_comments(publication, comments, original, record)
        return publication_receipt

    publication.checkpoint_receiving_candidate = receiving_candidate
    orchestrator._recover_checkpoint_review = recover
    orchestrator._publication_preflight = preflight
    orchestrator._announce_state = announce
    orchestrator._checkpoint_receiving_current = receiving_current
