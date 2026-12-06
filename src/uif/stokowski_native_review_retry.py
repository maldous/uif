"""Carry a certified no-fork review to Core's next ordinary retry."""

import asyncio
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from functools import wraps
from hashlib import sha256
import os

from .effect_authority import pinned_sha
from .handoff_store import decode, digest
from .native_model_adapter import Unavailable, UnconfirmedTurn


RETRY_READY = "guarded-review-retry-ready"
_SCHEMA = "uif.guarded-native-review-retry/1"
_FIELD = "guarded_review_retry"
_RECEIPT = "guarded_review_no_fork_sha256"
_PROLOGUE = ContextVar("native_review_retry_prologue", default=None)
_COMMIT = ContextVar("native_review_retry_commit", default=None)


@dataclass
class _RetryPrologue:
    owner: object
    issue_id: str
    attempt: object
    task: asyncio.Task
    record: dict
    committed: bool = False


def _original(record):
    try:
        request = record["guarded_review_request"]
        turn = request["turn"]
        intent = record["provider_intent"]
        attempt = 0 if record["attempt"] is None else record["attempt"]
        identity = (record["issue_id"], record["state"], record["run"], attempt, record["scope_sha256"])
        if (
            record["kind"] != "worker" or record["state"] != "independent-review"
            or type(attempt) is not int or attempt < 0
            or identity != (turn["issue_id"], turn["stage"], turn["run"], turn["attempt"], request["scope_sha256"])
            or (intent["invocation"], intent["role"]) != (turn["invocation"], "review")
            or record.get("report_posted") is True or "expected_report_body" in record
        ):
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise UnconfirmedTurn("Certified review retry differs from its native original") from None
    return request, attempt


def read_native_review_retry(record, stage=None):
    """Read the durable retry marker, optionally pinning the exact successor stage."""
    if type(record) is not dict or record.get("phase") != RETRY_READY:
        return None
    request, attempt = _original(record)
    try:
        pinned_sha(record[_RECEIPT])
        expected = {"schema": _SCHEMA, "next_attempt": attempt + 1, "request_sha256": digest(request)}
        if (
            record.get(_FIELD) != expected or record.get("original_status") != "failed"
            or record.get("provider_outcome") != "not-invoked"
            or stage is not None and (
                stage.issue_id, stage.issue_identifier, stage.stage, stage.role, stage.run,
                stage.attempt, stage.scope_sha256, stage.permission_mode,
            ) != (
                record["issue_id"], record["identifier"], record["state"], "review", record["run"],
                expected["next_attempt"], record["scope_sha256"], "plan",
            )
        ):
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise UnconfirmedTurn("Certified review retry does not match the next native attempt") from None
    return expected


def _owns(owner, issue, attempt, record):
    return (
        owner.project_name == "UIF" and owner.running.get(issue.id) is attempt
        and owner._tasks.get(issue.id) is asyncio.current_task() and issue.id in owner.claimed
        and attempt.settlement_record is record and issue.id not in owner._pending_gates
        and (issue.id, issue.identifier, attempt.state_name, attempt.attempt)
        == (record["issue_id"], record["identifier"], record["state"], record["attempt"])
        and (owner._issue_current_state.get(issue.id), owner._issue_state_runs.get(issue.id))
        == (record["state"], record["run"])
        and not (owner.pool and owner.pool.is_paused(owner.project_name))
    )


def _save_attempt_record(owner, issue, attempt, original, updated, publication, workspace):
    from .stokowski_native_provider_runner import _protected_review_records

    # Core accepts only the record currently held by its registered attempt.
    # This synchronous call cannot expose the tentative reference to another
    # Core task. On failure, recognize only an exact durable readback.
    attempt.settlement_record = updated
    approval = _COMMIT.set(updated)
    try:
        try:
            owner._save_settlement(issue, updated)
        except Exception:
            try:
                _, raw = _protected_review_records(publication, workspace)
                durable = decode(raw, limit=1024 * 1024)
            except (OSError, ValueError, Unavailable, UnconfirmedTurn):
                raise UnconfirmedTurn("Certified review reservation write requires reconciliation") from None
            if durable != updated:
                raise UnconfirmedTurn("Certified review reservation write requires reconciliation") from None
        original.update(updated)
    finally:
        _COMMIT.reset(approval)
        attempt.settlement_record = original


def retain_native_review_retry(owner, issue, attempt, request, receipt, *, publication):
    """Persist the already-authenticated no-fork outcome before releasing Core bookkeeping."""
    record = attempt.settlement_record
    original, number = _original(record)
    if not _owns(owner, issue, attempt, record) or original != asdict(request):
        raise UnconfirmedTurn("Certified review retry lost current native custody")
    pinned_sha(receipt)
    if record.get("phase") == RETRY_READY:
        read_native_review_retry(record)
        if record[_RECEIPT] != receipt:
            raise UnconfirmedTurn("Certified review no-fork receipt changed")
        return
    if record.get("phase") != "report-unknown":
        raise UnconfirmedTurn("Certified review is not awaiting original reconciliation")
    updated = {
        **record,
        "phase": RETRY_READY,
        "original_status": "failed",
        "provider_outcome": "not-invoked",
        _RECEIPT: receipt,
        _FIELD: {"schema": _SCHEMA, "next_attempt": number + 1, "request_sha256": digest(original)},
    }
    _save_attempt_record(owner, issue, attempt, record, updated, publication, owner._settlement_path(issue))


async def resume_native_review_retry(owner, issue, attempt, request):
    """Let normal Core worker exit own the retry timer and exact attempt increment."""
    record = attempt.settlement_record
    marker = read_native_review_retry(record)
    if marker is None or record["guarded_review_request"] != asdict(request):
        return False
    if issue.id in owner.retry_attempts or not _owns(owner, issue, attempt, record):
        return False
    attempt.status = "failed"
    attempt.error = "Guard certified that the original review never started"
    await owner._on_worker_exit(issue, attempt)
    return True


def new_native_review_retry_intent(owner, issue, attempt, stage, publication, binding, *,
                                   retained_author, expected_record):
    """Prepare a successor intent in memory until the exact guarded request exists."""
    from .stokowski_native_provider_runner import _owns_stage, _protected_review_records

    _, raw = _protected_review_records(publication, stage.workspace)
    record = decode(raw, limit=1024 * 1024)
    marker = read_native_review_retry(record, stage)
    if (
        marker is None or record != expected_record
        or not _owns_stage(owner, issue, attempt, asyncio.current_task())
        or (owner._issue_current_state.get(issue.id), owner._issue_state_runs.get(issue.id))
        != (stage.stage, stage.run)
        or (issue.id, issue.identifier, attempt.state_name, attempt.attempt)
        != (stage.issue_id, stage.issue_identifier, stage.stage, stage.attempt)
        or binding.get("role") != "review"
        or binding.get("invocation") == record["provider_intent"]["invocation"]
        or {**binding, "invocation": record["provider_intent"]["invocation"]} != record["provider_intent"]
        or type(retained_author) is not bytes
        or sha256(retained_author).hexdigest() != record["guarded_review_request"]["author_settlement_sha256"]
    ):
        raise UnconfirmedTurn("Certified retry cannot reserve a different native attempt")
    return dict(
        issue_id=issue.id, identifier=issue.identifier, state=stage.stage,
        run=stage.run, attempt=attempt.attempt, kind="worker", phase="report-unknown",
        original_status=attempt.status, scope_sha256=stage.scope_sha256,
        report=attempt.report, result_text=attempt.result_text, report_posted=attempt.report_posted,
        publication_event=attempt.publication_event, assessed_input=getattr(attempt, "assessed_input", None),
        event=None, target=None, session_id=attempt.session_id, provider_intent=binding,
        metrics={name: getattr(attempt, name, 0) for name in record["metrics"]},
        guarded_review_predecessor={**marker, "no_fork_sha256": record[_RECEIPT]},
    )


def retain_native_review_retry_request(owner, issue, attempt, stage, publication, intent, request, *,
                                       expected_record, expected_checkpoint):
    """Atomically supersede the marker with one fully bound guarded successor."""
    from .stokowski_native_provider_runner import _owns_stage, _protected_review_records

    marker = read_native_review_retry(expected_record, stage)
    if (
        marker is None or type(request) is not dict or attempt.settlement_record is not intent
        or not _owns_stage(owner, issue, attempt, asyncio.current_task())
        or (owner._issue_current_state.get(issue.id), owner._issue_state_runs.get(issue.id))
        != (stage.stage, stage.run)
        or intent.get("phase") != "report-unknown" or type(expected_checkpoint) is not bytes
    ):
        raise UnconfirmedTurn("Certified review successor lost its current reservation")
    prior = expected_record["guarded_review_request"]
    turn = {**prior["turn"], "attempt": stage.attempt, "invocation": intent["provider_intent"]["invocation"]}
    prompt = pinned_sha(request.get("prompt_sha256"))
    if request != {
        **prior, "turn": turn, "checkpoint_sha256": sha256(expected_checkpoint).hexdigest(),
        "prompt_sha256": prompt,
    }:
        raise UnconfirmedTurn("Certified review successor differs from the retained review")
    checkpoint, raw = _protected_review_records(publication, stage.workspace)
    if checkpoint != expected_checkpoint:
        raise UnconfirmedTurn("Certified review successor checkpoint changed before reservation")
    current = decode(raw, limit=1024 * 1024)
    updated = {**intent, "guarded_review_request": request}
    if current == updated:
        intent.update(updated)
    else:
        if current != expected_record:
            raise UnconfirmedTurn("Certified review retry marker changed before successor reservation")
        _save_attempt_record(owner, issue, attempt, intent, updated, publication, stage.workspace)
    active = _PROLOGUE.get()
    if active is not None and active.attempt is attempt and active.task is asyncio.current_task():
        active.committed = True


def restore_native_review_retry_pending(attempt, record):
    """Reattach the original if the successor never retained its guarded request."""
    marker = read_native_review_retry(record)
    tentative = getattr(attempt, "settlement_record", None)
    if (
        marker is None or (attempt.state_name, attempt.attempt) != (record["state"], marker["next_attempt"])
        or type(tentative) is dict and "guarded_review_request" in tentative and tentative != record
    ):
        raise UnconfirmedTurn("Certified review retry marker unavailable before reservation")
    attempt.attempt = record["attempt"]
    attempt.status = "settling"
    attempt.session_id = record.get("session_id")
    attempt.settlement_record = record


def install_native_review_retry_prologue(orchestrator, publication):
    """Protect a certified retry until its guarded successor is atomically retained."""
    from .stokowski_native_provider_runner import NativeStage, _owns_stage

    core = orchestrator.Orchestrator
    methods = ("_run_worker", "_save_settlement", "_publish_run_report",
               "_on_worker_exit", "_hold_prelaunch_input")
    if not all(callable(getattr(core, method, None)) for method in methods):
        return False
    native_worker, native_save, native_report, native_exit, native_hold = (
        getattr(core, method) for method in methods
    )
    if getattr(native_worker, "_certified_review_prologue", False):
        return True

    def pending(owner, issue, attempt=None):
        active = _PROLOGUE.get()
        if (active is not None and not active.committed and active.owner is owner
                and active.issue_id == issue.id and (attempt is None or active.attempt is attempt)):
            return active
        return None

    def reattach(active):
        if (active.task is not asyncio.current_task()
                or active.owner.running.get(active.issue_id) is not active.attempt
                or active.owner._tasks.get(active.issue_id) is not active.task):
            return
        attempt, record = active.attempt, active.record
        attempt.attempt = record["attempt"]
        attempt.status = "settling"
        attempt.session_id = record.get("session_id")
        attempt.report = record.get("report")
        attempt.report_posted = record.get("report_posted", False)
        attempt.result_text = record.get("result_text", "")
        attempt.publication_event = record.get("publication_event")
        attempt.settlement_record = record

    @wraps(native_worker)
    async def worker(owner, issue, attempt):
        task = asyncio.current_task()
        if (owner.project_name != "UIF" or attempt.state_name != "independent-review"
                or type(attempt.attempt) is not int or attempt.attempt <= 0
                or not _owns_stage(owner, issue, attempt, task)):
            return await native_worker(owner, issue, attempt)
        path = owner._settlement_path(issue)
        try:
            # A missing or invalid checkpoint is a prologue failure the
            # marker must protect, so inspect only the retained settlement.
            directory = publication._open_scoped_directory(path, (".stokowski",))
            try:
                raw = publication._read_regular_bytes("settlement.json", max_bytes=1024 * 1024,
                                                      dir_fd=directory)
            finally:
                os.close(directory)
        except FileNotFoundError:
            return await native_worker(owner, issue, attempt)
        record = decode(raw, limit=1024 * 1024)
        if record.get("phase") != RETRY_READY:
            return await native_worker(owner, issue, attempt)
        if record.get("issue_id") != issue.id:
            attempt.status = "input-held"
            attempt.error = "Certified review retry belongs to a different issue"
            return await native_exit(owner, issue, attempt)
        stage = NativeStage(
            issue.id, issue.identifier, attempt.state_name, "review", owner._issue_state_runs.get(issue.id),
            attempt.attempt, publication.scope(issue), "plan", path,
        )
        active = _RetryPrologue(owner, issue.id, attempt, task, record)
        try:
            read_native_review_retry(record, stage)
        except UnconfirmedTurn:
            reattach(active)
            return
        token = _PROLOGUE.set(active)
        try:
            attempt.settlement_record = record
            return await native_worker(owner, issue, attempt)
        finally:
            if not active.committed:
                reattach(active)
            _PROLOGUE.reset(token)

    @wraps(native_save)
    def save(owner, issue, record):
        active = pending(owner, issue)
        if active is None:
            return native_save(owner, issue, record)
        if _COMMIT.get() is record:
            if (active.task is not asyncio.current_task()
                    or not _owns_stage(owner, issue, active.attempt, active.task)):
                raise UnconfirmedTurn("Certified review successor lost its worker before reservation")
            return native_save(owner, issue, record)
        reattach(active)

    @wraps(native_report)
    async def report(owner, issue, attempt, workspace_path, state_name):
        if pending(owner, issue, attempt) is None:
            return await native_report(owner, issue, attempt, workspace_path, state_name)

    @wraps(native_exit)
    async def exit_worker(owner, issue, attempt):
        active = pending(owner, issue, attempt)
        if active is None:
            return await native_exit(owner, issue, attempt)
        reattach(active)

    @wraps(native_hold)
    async def hold(owner, issue, hold):
        if pending(owner, issue) is None:
            return await native_hold(owner, issue, hold)

    worker._certified_review_prologue = True
    core._run_worker, core._save_settlement, core._publish_run_report = worker, save, report
    core._on_worker_exit, core._hold_prelaunch_input = exit_worker, hold
    return True
