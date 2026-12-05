"""Preserve the exact held UIF-1374 assessment under current Core custody."""

import base64
from hashlib import sha256
import json
import os
import re


ISSUE_ID = "1c3c18ec-c9e6-4797-a9e5-a124f8c32432"
SCOPE_SHA256 = "6320064e1fffb283ac96080d0445fad46126432becca22bc8dc7338631ab28e3"
OPERATION = "80974647567642778e4dfa6ff4739b53"


def retain_unknown_trial_assessment(publication, workspace, expected_sha256, assert_owner):
    """Archive immutable evidence only; the caller retains the native claim.

    Core must supply its current same-attempt owner assertion. The existing
    content-addressed stage store makes interruption and duplicate archive
    requests harmless. This function never changes the settlement pointer,
    retires a claim, publishes a report, or authorizes a successor.
    """
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("Expected the exact original settlement digest")
    assert_owner()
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
    assert_owner()
    retained = publication.retain_stage_evidence(
        workspace, None, "", [], state="assess", run=6,
        context={"disposition": "report-unknown", "invocation": OPERATION,
                 "settlement_sha256": expected_sha256,
                 "settlement_base64": base64.b64encode(raw).decode("ascii")},
    )
    assert_owner()
    return retained
