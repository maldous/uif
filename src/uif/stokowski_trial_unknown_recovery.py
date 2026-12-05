"""Preserve the exact held UIF-1374 assessment under current Core custody."""

import asyncio
import base64
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import re


ISSUE_ID = "1c3c18ec-c9e6-4797-a9e5-a124f8c32432"
SCOPE_SHA256 = "6320064e1fffb283ac96080d0445fad46126432becca22bc8dc7338631ab28e3"
OPERATION = "80974647567642778e4dfa6ff4739b53"


RUN_STATE_COMMENT = "36f59426-c28e-4766-b581-da91899bcf29"


@dataclass(frozen=True)
class RecoveryOriginal:
    run: int
    operation: str
    marker: str
    receipt: tuple[tuple[str, str | int], ...] = ()


RUN6 = RecoveryOriginal(6, OPERATION, RUN_STATE_COMMENT)
RUN7 = RecoveryOriginal(
    7, "727620e3870599561fd09b4e0c26c0e7", "a76fb229-c0bb-4e47-95c1-43f402825190",
    (("generation", "gen-1796442361-JMp6mRRXY5T7WNhrmDrD"),
     ("model", "baidu/ernie-5.5-flash-preview-20261110:free"), ("provider", "Baidu"),
     ("cost", 0), ("finish", "length"), ("windmill_receipt", "01a24456-684a-eef5-ea3f-657654b0b001")),
)


RUN8 = RecoveryOriginal(
    8, "49d939a4915394ab03f8f0ef82f47269", "aff41cd0-dd22-4dfa-840a-46cb4e4dbccf",
    (("generation", "gen-1796443874-l1uwsXXbDVQVKe4JzOsm"),
     ("model", "baidu/ernie-5.5-flash-preview-20261110:free"), ("provider", "Baidu"),
     ("cost", 0), ("finish", "stop"), ("windmill_receipt", "01a24466-ffcd-6239-3252-1cd0802dd7c6")),
)


RUN9 = RecoveryOriginal(
    9, "9f2d98544968a1997526e4fa51937af3", "ff82cc70-a3ac-4e31-9202-b64bf236b583",
    (("generation", "gen-1796445524-dGZ2WOfNtuMktSOJWiqQ"),
     ("model", "baidu/ernie-5.5-flash-preview-20261110:free"), ("provider", "Baidu"),
     ("cost", 0), ("finish", "stop"), ("windmill_receipt", "01a24483-c07c-e884-812b-b18001078959")),
)
RUN9_ORIGINAL = "fbc4bd2b7910631e245a7b9116fe35b52863f5159f4df576702e326394abf797"
_RUN9_RECEIPT_DIR = Path("/opt/uif-stokowski/uif1374-run9-openrouter-evidence")
_RUN9_RECEIPT_SHA = "52181468d5abe35048f502616235a4476f1960c23fb0395db2abdbe0b0ec53c3"
_RUN9_MANIFEST_SHA = "9f7a8c913512f3e596ec5ec09c1d74c6de168fc0d825a2f5b3da2f75e089b7ad"


RUN10 = RecoveryOriginal(
    10, "e3dd989395617fb87193687f479aaff8", "94fe8203-3c5a-4b27-b818-d74e5525b9ef",
    (("generation", "gen-1796446985-GzwPRXBeztY1hvwrI3cT"),
     ("model", "baidu/ernie-5.5-flash-preview-20261110:free"), ("provider", "Baidu"),
     ("cost", 0), ("finish", "stop"), ("windmill_receipt", "01a24497-bf08-1bac-bbfb-2d7ef5955a16")),
)
RUN10_ORIGINAL = "9d8ee88e86881095023d9b90e081c0e2aac87eb035a750822b23105e0407d0a8"
_RUN10_RECEIPT_DIR = Path("/opt/uif-stokowski/uif1374-run10-openrouter-evidence")
_RUN10_RECEIPT_SHA = "b8f487392399292a1b06526ac6a3fb17c52a740d9b0fde1a2611abfb43468795"
_RUN10_MANIFEST_SHA = "c8740e10df4fa8d461d0353950122bfc89c82a8236065959531564cb7e02d039"


RUN11 = RecoveryOriginal(
    11, "0ed5d0c636c96372bc9594983771ef73", "212b7307-6d6e-4e1e-b7f2-b032e738e1a4",
    (("generation", "gen-1796448923-cJVsSp4Hnd8QlXRXGd7N"),
     ("model", "baidu/ernie-5.5-flash-preview-20261110:free"), ("provider", "Baidu"),
     ("cost", 0), ("finish", "length"), ("windmill_receipt", "01a244ba-74f8-7ad0-c93e-2dfa73fbeba0")),
)
RUN11_ORIGINAL = "e60b86fde89973f5db14b53259e5408a0967c237c63dcf411f0c8973bade8434"
_RUN11_RECEIPT_DIR = Path("/opt/uif-stokowski/uif1374-run11-openrouter-evidence")
_RUN11_RECEIPT_SHA = "8c5b550f996f212607f887ab374dfa156f2fc3dd232ed7b16cfedcb4b3efbdde"
_RUN11_MANIFEST_SHA = "7c2d1da2ccd988d265232bca2852e789302dc92df48a62dd3d9899be454f1c11"
_RUN11_CAPTURE_SHA = "51cf542f29870bc5c97dc200ac854ec3483aebec6163060a4dee2329678fd2c4"


RUN7_RECEIPT_PATH = Path("/opt/uif-stokowski/uif1374-run7-openrouter-evidence/generation.json")
RUN7_RECEIPT_SHA256 = "ce392aa5265d652d9bd321f050eab2310376c14c554d3138aaac64345a7f9849"


RUN8_RECEIPT_PATH = Path("/opt/uif-stokowski/uif1374-run8-openrouter-evidence/generation.json")
RUN8_RECEIPT_SHA256 = "0e70f7fee56f99e6d2dfaf029b7f1f69f300ef7a6f06ed320516dd1c69e7c5a1"


def _read_run7_receipt():
    return _read_receipt(RUN7_RECEIPT_PATH)


def _read_receipt(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o222:
            raise ValueError("Hosted generation receipt custody differs")
        return stream.read(4097)


def _verified_run9_receipt():
    raw = _read_receipt(_RUN9_RECEIPT_DIR / "generation.json")
    manifest = _read_receipt(_RUN9_RECEIPT_DIR / "terminal-recovery-proof.json")
    if sha256(raw).hexdigest() != _RUN9_RECEIPT_SHA or sha256(manifest).hexdigest() != _RUN9_MANIFEST_SHA:
        raise ValueError("Run-9 protected evidence digest differs")
    generation, proved = json.loads(raw), json.loads(manifest)
    expected = dict(RUN9.receipt)
    if (
        (generation.get("generation"), generation.get("model"), generation.get("provider"),
         generation.get("cost"), generation.get("same_generation_valid"), generation.get("core_event"))
        != (expected["generation"], expected["model"], expected["provider"], 0, True, "report-blocked")
        or (proved.get("issue"), proved.get("run"), proved.get("operation"), proved.get("generation"))
        != ("UIF-1374", RUN9.run, RUN9.operation, expected["generation"])
        or proved["originals"]["settlement"]["sha256"] != RUN9_ORIGINAL
        or proved["originals"]["generation"]["sha256"] != _RUN9_RECEIPT_SHA
    ):
        raise ValueError("Run-9 terminal blocked evidence differs")
    return {"provider_receipt": {
        "windmill_receipt": expected["windmill_receipt"], "sha256": _RUN9_RECEIPT_SHA,
        "receipt_base64": base64.b64encode(raw).decode("ascii"),
        "protected_original_manifest": proved, "manifest_sha256": _RUN9_MANIFEST_SHA,
    }}


def _verified_run10_receipt():
    raw = _read_receipt(_RUN10_RECEIPT_DIR / "generation.json")
    manifest = _read_receipt(_RUN10_RECEIPT_DIR / "terminal-recovery-proof.json")
    if sha256(raw).hexdigest() != _RUN10_RECEIPT_SHA or sha256(manifest).hexdigest() != _RUN10_MANIFEST_SHA:
        raise ValueError("Run-10 protected evidence digest differs")
    generation, proved = json.loads(raw), json.loads(manifest)
    expected = dict(RUN10.receipt)
    if (
        (generation.get("generation"), generation.get("finish"), generation.get("total_cost"),
         generation.get("same_generation_valid"), generation.get("core_parsed"), generation.get("core_event"))
        != (expected["generation"], "stop", 0, True, False, "report-blocked")
        or (proved.get("issue"), proved.get("run"), proved.get("operation"), proved.get("generation"))
        != ("UIF-1374", RUN10.run, RUN10.operation, expected["generation"])
        or proved["originals"]["settlement"]["sha256"] != RUN10_ORIGINAL
        or proved["originals"]["generation"]["sha256"] != _RUN10_RECEIPT_SHA
        or proved["originals"]["completion"]["sha256"] != generation.get("sha256")
    ):
        raise ValueError("Run-10 terminal non-report evidence differs")
    return {"provider_receipt": {
        "windmill_receipt": expected["windmill_receipt"], "sha256": _RUN10_RECEIPT_SHA,
        "receipt_base64": base64.b64encode(raw).decode("ascii"),
        "protected_original_manifest": proved, "manifest_sha256": _RUN10_MANIFEST_SHA,
    }}


def _verified_run11_receipt():
    raw = _read_receipt(_RUN11_RECEIPT_DIR / "generation.json")
    manifest = _read_receipt(_RUN11_RECEIPT_DIR / "terminal-recovery-proof.json")
    if sha256(raw).hexdigest() != _RUN11_RECEIPT_SHA or sha256(manifest).hexdigest() != _RUN11_MANIFEST_SHA:
        raise ValueError("Run-11 protected evidence digest differs")
    generation, proved = json.loads(raw), json.loads(manifest)
    expected = dict(RUN11.receipt)
    if (
        (generation.get("generation"), generation.get("finish"), generation.get("total_cost"),
         generation.get("same_generation_valid"), generation.get("provider"))
        != (expected["generation"], "length", 0, True, expected["provider"])
        or (proved.get("issue"), proved.get("run"), proved.get("operation"),
            proved.get("generation"), proved.get("core_event"))
        != ("UIF-1374", RUN11.run, RUN11.operation, expected["generation"], "report-blocked")
        or proved["originals"]["settlement"]["sha256"] != RUN11_ORIGINAL
        or proved["originals"]["generation"]["sha256"] != _RUN11_RECEIPT_SHA
        or proved["originals"]["completion"]["sha256"] != _RUN11_CAPTURE_SHA
    ):
        raise ValueError("Run-11 terminal assessment evidence differs")
    return {"provider_receipt": {
        "windmill_receipt": expected["windmill_receipt"], "sha256": _RUN11_RECEIPT_SHA,
        "receipt_base64": base64.b64encode(raw).decode("ascii"),
        "protected_original_manifest": proved, "manifest_sha256": _RUN11_MANIFEST_SHA,
    }}


def verified_provider_receipt(original_spec):
    if not original_spec.receipt:
        return {}
    if original_spec == RUN11:
        return _verified_run11_receipt()
    if original_spec == RUN10:
        return _verified_run10_receipt()
    if original_spec == RUN9:
        return _verified_run9_receipt()
    if original_spec == RUN7:
        raw, expected_sha = _read_run7_receipt(), RUN7_RECEIPT_SHA256
    elif original_spec == RUN8:
        raw, expected_sha = _read_receipt(RUN8_RECEIPT_PATH), RUN8_RECEIPT_SHA256
    else:
        raise ValueError("No protected receipt for this original")
    if len(raw) > 4096 or sha256(raw).hexdigest() != expected_sha:
        raise ValueError("Hosted generation receipt digest differs")
    row = json.loads(raw)
    expected = dict(original_spec.receipt)
    if (
        (row.get("id"), row.get("model"), row.get("provider_name"), row.get("finish_reason"))
        != (expected["generation"], expected["model"], expected["provider"], expected["finish"])
        or type(row.get("total_cost")) not in (int, float) or row["total_cost"] != expected["cost"]
        or row.get("same_key") is not True or row.get("response_content_available") is not False
    ):
        raise ValueError("Hosted generation receipt facts differ")
    return {"provider_receipt": {
        "windmill_receipt": expected["windmill_receipt"], "sha256": expected_sha,
        "receipt_base64": base64.b64encode(raw).decode("ascii"),
    }}


async def retain_unknown_trial_assessment(publication, workspace, expected_sha256, assert_owner, *, original_spec=RUN6):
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
    ) != (ISSUE_ID, SCOPE_SHA256, original_spec.run, "assess", "report-unknown"):
        raise ValueError("Settlement is outside the held assessment")
    intent = original.get("provider_intent")
    if (
        type(intent) is not dict or intent.get("invocation") != original_spec.operation
        or original.get("report_posted") is not False
        or any(original.get(field) for field in (
            "report", "result_text", "expected_report_body", "post_disposition", "session_id",
        ))
    ):
        raise ValueError("Original outcome now requires normal receipt reconciliation")
    if original_spec.receipt and (
        original.get("kind") != "worker" or intent.get("role") != "assess"
        or intent.get("model") != dict(original_spec.receipt)["model"]
    ):
        raise ValueError("Original hosted assessment does not bind the verified generation")
    receipt = verified_provider_receipt(original_spec)
    await assert_owner()
    retained = publication.retain_stage_evidence(
        workspace, None, "", [], state="assess", run=original_spec.run,
        context={**receipt,
                 "disposition": "report-unknown", "invocation": original_spec.operation,
                 "settlement_sha256": expected_sha256,
                 "settlement_base64": base64.b64encode(raw).decode("ascii")},
    )
    await assert_owner()
    return retained


async def reconcile_unknown_trial_assessment(owner, issue, publication, expected_sha256,
                                              assert_original_fenced, *, original_spec=RUN6):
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
            or owner._issue_state_runs.get(issue.id) != original_spec.run
            or owner._issue_current_state.get(issue.id) not in {"assess", "delivery-exception"}
        ):
            raise RuntimeError("Original UIF-1374 Core owner changed")

    await bound_owner()
    record = attempt.settlement_record
    recovery = record.get("unknown_assessment_recovery")
    if recovery is not None:
        if (
            record.get("kind") != "gate-only" or record.get("state") != "delivery-exception"
            or record.get("run") != original_spec.run or recovery.get("invocation") != original_spec.operation
            or recovery.get("settlement_sha256") != expected_sha256
        ):
            raise RuntimeError("Existing UIF-1374 recovery differs from the original")
        return await owner._resume_settlement(issue, attempt)

    workspace = owner._settlement_path(issue)
    retained = await retain_unknown_trial_assessment(publication, workspace, expected_sha256, bound_owner, original_spec=original_spec)
    await bound_owner()
    if attempt.settlement_record is not record:
        raise RuntimeError("Original UIF-1374 settlement changed")
    replacement = {
        "kind": "gate-only", "phase": "transition", "issue_id": ISSUE_ID,
        "identifier": issue.identifier, "scope_sha256": SCOPE_SHA256, "run": original_spec.run,
        "state": "delivery-exception", "target": "assess",
        "original_status": "controller-settled", "report_posted": False,
        "assessed_input": record.get("assessed_input"), "metrics": {},
        "unknown_assessment_recovery": {
            "invocation": original_spec.operation, "disposition": "report-unknown",
            "settlement_sha256": expected_sha256, "retained_evidence": retained,
        },
    }
    # The record swap and Core's atomic save execute without yielding the issue task.
    attempt.settlement_record = replacement
    owner._save_settlement(issue, replacement)
    return await owner._resume_settlement(issue, attempt)


async def _read_recovery_tracking(owner, issue, publication, parse_tracking, *, original_spec=RUN6):
    current = await owner._ensure_linear_client().fetch_issue(issue.id, owner.cfg.tracker.project_slug)
    if current is None or current.id != ISSUE_ID or publication.scope(current) != SCOPE_SHA256:
        return None, "linear-scope-changed"
    if current.state != issue.state:
        return None, "linear-state-changed"
    comments = await owner._publication_comments(issue.id)
    tracking = parse_tracking(comments)
    if (
        not isinstance(tracking, dict)
        or (tracking.get("type"), tracking.get("state"), tracking.get("run")) != ("state", "assess", original_spec.run)
    ):
        return None, "linear-tracking-changed"
    markers = [index for index, comment in enumerate(comments)
               if comment.get("id") == original_spec.marker]
    if len(markers) != 1 or parse_tracking([comments[markers[0]]]) != tracking:
        return None, "linear-marker-mismatch"
    if any(comment.get("body", "").lstrip().startswith("<!-- stokowski:report")
           for comment in comments[markers[0] + 1:]):
        return None, "later-report-present"
    return current, None


async def inspect_trial_recovery(owner, issue, publication, parse_tracking, *, original_spec=RUN6):
    """Read the exact pre-fence checks without changing native custody."""
    old = owner._tasks.get(issue.id)
    attempt = owner.running.get(issue.id)
    if owner.project_name != "UIF" or issue.id != ISSUE_ID or publication.scope(issue) != SCOPE_SHA256:
        return None, "owner-scope-mismatch"
    if attempt is None or old is None or issue.id not in owner.claimed:
        return None, "original-owner-missing"
    if not old.done():
        return None, "original-task-still-running"
    record = attempt.settlement_record
    if (
        record.get("phase") != "report-unknown" or record.get("run") != original_spec.run
        or record.get("provider_intent", {}).get("invocation") != original_spec.operation
    ):
        return None, "in-memory-original-mismatch"
    current, reason = await _read_recovery_tracking(owner, issue, publication, parse_tracking, original_spec=original_spec)
    if reason is not None:
        return None, reason
    if (
        owner._tasks.get(issue.id) is not old or owner.running.get(issue.id) is not attempt
        or attempt.settlement_record is not record or not old.done() or issue.id not in owner.claimed
        or owner._issue_state_runs.get(issue.id) != original_spec.run
    ):
        return None, "owner-changed-during-read"
    return (current, old), None


async def issue_trial_recovery_fence(owner, issue, publication, expected_sha256, parse_tracking, *, original_spec=RUN6):
    """Transfer the exact completed native task to a scoped recovery task."""
    context, reason = await inspect_trial_recovery(owner, issue, publication, parse_tracking, original_spec=original_spec)
    if reason is not None:
        return False
    current, old = context

    async def recover():
        async def assert_fenced():
            if (await _read_recovery_tracking(owner, issue, publication, parse_tracking, original_spec=original_spec))[1] is not None:
                raise RuntimeError("Original UIF-1374 Linear state or report changed")
            if not old.done() or owner._tasks.get(issue.id) is not asyncio.current_task():
                raise RuntimeError("Original Core task fence changed")
        return await reconcile_unknown_trial_assessment(
            owner, current, publication, expected_sha256, assert_fenced, original_spec=original_spec,
        )

    # Install the successor task in the native registry before yielding.
    recovery = asyncio.create_task(recover())
    owner._tasks[issue.id] = recovery
    return await recovery


def bind_trial_unknown_owner_action(owner, publication, expected_sha256, parse_tracking,
                                    authenticate_owner, *, original_spec=RUN6):
    """Bind the fixed operation to the existing protected owner's ingress.

    The transport supplies its enrolled caller check. The action accepts no
    caller-selected issue, path, digest, run, or mutation. It must be mounted
    in the live Core process by the existing protected owner.
    """
    if (
        owner.project_name != "UIF" or not callable(authenticate_owner)
        or not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)
    ):
        raise ValueError("Trial recovery action lacks its exact owner binding")

    async def recover(operation):
        if operation != original_spec.operation or await authenticate_owner(operation, expected_sha256) is not True:
            return False
        issue = await owner._ensure_linear_client().fetch_issue(ISSUE_ID, owner.cfg.tracker.project_slug)
        if issue is None or issue.id != ISSUE_ID or publication.scope(issue) != SCOPE_SHA256:
            return False
        return await issue_trial_recovery_fence(owner, issue, publication, expected_sha256, parse_tracking, original_spec=original_spec)

    return recover
