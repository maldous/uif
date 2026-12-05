"""Preserve the exact held UIF-1374 assessment under current Core custody."""

import asyncio
import base64
from hashlib import sha256
import json
import os
import re


ISSUE_ID = "1c3c18ec-c9e6-4797-a9e5-a124f8c32432"
SCOPE_SHA256 = "6320064e1fffb283ac96080d0445fad46126432becca22bc8dc7338631ab28e3"
OPERATION = "80974647567642778e4dfa6ff4739b53"


async def retain_unknown_trial_assessment(publication, workspace, expected_sha256, assert_owner):
    """Archive immutable evidence only; the caller retains the native claim.

    Core must supply its current same-attempt owner assertion. The existing
    content-addressed stage store makes interruption and duplicate archive
    requests harmless. This function never changes the settlement pointer,
    retires a claim, publishes a report, or authorizes a successor.
    """
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("Expected the exact original settlement digest")
    await assert_owner()
    directory = publication._open_scoped_directory(workspace, (".stokowski",))
    try:
        raw = publication._read_regular_bytes(
            "settlement.json", dir_fd=directory, max_bytes=1024 * 1024,
        )
    finally:
        os.close(directory)
    if sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("Original UIF-1374 settlement digest changed")
    original = json.loads(raw)
    if type(original) is not dict or (
        original.get("issue_id"), original.get("scope_sha256"), original.get("run"),
        original.get("state"), original.get("phase"),
    ) != (ISSUE_ID, SCOPE_SHA256, 6, "assess", "report-unknown"):
        raise ValueError("Settlement is outside the held assessment")
    intent = original.get("provider_intent")
    if (
        type(intent) is not dict or intent.get("invocation") != OPERATION
        or original.get("report_posted") is not False
        or any(original.get(field) for field in (
            "report", "result_text", "expected_report_body", "post_disposition", "session_id",
        ))
    ):
        raise ValueError("Original outcome now requires normal receipt reconciliation")
    await assert_owner()
    retained = publication.retain_stage_evidence(
        workspace, None, "", [], state="assess", run=6,
        context={"disposition": "report-unknown", "invocation": OPERATION,
                 "settlement_sha256": expected_sha256,
                 "settlement_base64": base64.b64encode(raw).decode("ascii")},
    )
    await assert_owner()
    return retained


async def reconcile_unknown_trial_assessment(owner, issue, publication, expected_sha256,
                                              assert_original_fenced):
    """Prepare Core's existing gate-only settlement under its one issue task.

    The caller must supply authenticated evidence that the old assessment can
    no longer publish or act. This helper does not register a caller, qualify
    a fence, or admit a successor. Native gate settlement owns tracker writes
    and slot release. A later normal rework can create the distinct fresh run.
    """
    task = asyncio.current_task()
    attempt = owner.running.get(issue.id)
    if attempt is None:
        return False

    async def bound_owner():
        await assert_original_fenced()
        if (
            owner.project_name != "UIF" or issue.id != ISSUE_ID
            or publication.scope(issue) != SCOPE_SHA256
            or owner.running.get(issue.id) is not attempt
            or owner._tasks.get(issue.id) is not task or issue.id not in owner.claimed
            or owner._issue_state_runs.get(issue.id) != 6
            or owner._issue_current_state.get(issue.id) not in {"assess", "delivery-exception"}
        ):
            raise RuntimeError("Original UIF-1374 Core owner changed")

    await bound_owner()
    record = attempt.settlement_record
    recovery = record.get("unknown_assessment_recovery")
    if recovery is not None:
        if (
            record.get("kind") != "gate-only" or record.get("state") != "delivery-exception"
            or record.get("run") != 6 or recovery.get("invocation") != OPERATION
            or recovery.get("settlement_sha256") != expected_sha256
        ):
            raise RuntimeError("Existing UIF-1374 recovery differs from the original")
        return await owner._resume_settlement(issue, attempt)

    workspace = owner._settlement_path(issue)
    retained = await retain_unknown_trial_assessment(publication, workspace, expected_sha256, bound_owner)
    await bound_owner()
    if attempt.settlement_record is not record:
        raise RuntimeError("Original UIF-1374 settlement changed")
    replacement = {
        "kind": "gate-only", "phase": "transition", "issue_id": ISSUE_ID,
        "identifier": issue.identifier, "scope_sha256": SCOPE_SHA256, "run": 6,
        "state": "delivery-exception", "target": "assess",
        "original_status": "controller-settled", "report_posted": False,
        "assessed_input": record.get("assessed_input"), "metrics": {},
        "unknown_assessment_recovery": {
            "invocation": OPERATION, "disposition": "report-unknown",
            "settlement_sha256": expected_sha256, "retained_evidence": retained,
        },
    }
    # The record swap and Core's atomic save execute without yielding the issue task.
    attempt.settlement_record = replacement
    owner._save_settlement(issue, replacement)
    return await owner._resume_settlement(issue, attempt)
