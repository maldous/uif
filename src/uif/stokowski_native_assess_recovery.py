"""Read an exact retained Assess-only original; never invoke a model."""
import asyncio
from copy import deepcopy
from functools import wraps
from hashlib import sha256
from pathlib import Path
import re

from .native_model_adapter import ModelResult, OpenAIAssessTerminalFailure, TurnKey, UnconfirmedTurn

_SHA = re.compile(r"[a-f0-9]{64}")
_WORKERS = "uif.workers-free-assess.original/1"
_OPENAI = "uif.openai-metered-assess.original/1"
_MAX_RESULT = 256 * 1024


def validate_locator(value, binding):
    if type(value) is not dict or type(binding) is not dict:
        raise ValueError("Invalid retained Assess locator")
    operation = value.get("operation")
    if (binding.get("role") != "assess" or type(operation) is not str
            or not 0 < len(operation) <= 256 or operation != binding.get("invocation")
            or type(value.get("original")) is not str or not _SHA.fullmatch(value["original"])):
        raise ValueError("Assess locator differs from selected original")
    route = binding.get("selected_route")
    if type(route) is not dict or any(route.get(k) != binding.get(k) for k in ("route_id", "client", "model")):
        raise ValueError("Assess locator has no exact provider binding")
    schema = value.get("schema")
    fields = {"schema", "operation", "original"}
    if (schema == _WORKERS and value.keys() == fields
            and (route.get("provider"), route.get("client")) == ("cloudflare", "workers-ai")):
        return dict(value)
    if (schema == _OPENAI and value.keys() == fields | {"attempt_key", "model", "max_output_tokens"}
            and (route.get("provider"), route.get("client")) == ("openai-responses-capped", "responses")
            and type(value["attempt_key"]) is str and _SHA.fullmatch(value["attempt_key"])
            and type(value["model"]) is str and value["model"] == binding.get("model")
            and type(value["max_output_tokens"]) is int and 0 < value["max_output_tokens"] <= 2**31-1):
        return dict(value)
    raise ValueError("Unsupported retained Assess locator")


async def read_result(locator, turn, *, workers=None, openai=None):
    if locator["schema"] == _WORKERS and workers is not None:
        value = await workers(operation=locator["operation"], original=locator["original"])
        if (type(value) is dict and value.keys() == {"status", "original", "receipt", "text"}
                and value["status"] == "completed" and value["original"] == locator["original"]):
            return ModelResult(turn, value["receipt"], value["text"])
    if locator["schema"] == _OPENAI and openai is not None:
        return await openai(locator=locator, turn=turn)
    return None


def validate_terminal_failure(failure, locator, turn):
    if (locator["schema"] != _OPENAI or type(failure) is not OpenAIAssessTerminalFailure
            or (failure.turn, failure.attempt_key, failure.original)
            != (turn, locator["attempt_key"], locator["original"])
            or type(failure.response_sha256) is not str or not _SHA.fullmatch(failure.response_sha256)
            or type(failure.http_status) is not int
            or not ((failure.reason == "http-error" and 300 <= failure.http_status <= 599)
                    or (failure.reason in {"provider-failed", "provider-incomplete"}
                        and failure.http_status == 200))):
        raise ValueError("Retained Assess failure does not identify the exact OpenAI original")
    return {"provider": "openai-responses-capped", "operation": turn.invocation, "model": turn.model,
            "attempt_key": failure.attempt_key, "original": failure.original,
            "http_status": failure.http_status, "response_sha256": failure.response_sha256,
            "reason": failure.reason}


def _save(owner, issue, record, updated):
    # Native's saver authenticates the record by object identity.
    before = dict(record)
    record.update(updated)
    try:
        owner._save_settlement(issue, record)
    except Exception:
        record.clear()
        record.update(before)
        raise


def bind_native_assess_original_recovery(orchestration, composition, *, workers=None, openai=None):
    """Mount after enrolled composition; reuse its existing terminal settlement."""
    owner_type = orchestration.Orchestrator
    resume = owner_type._resume_settlement
    if hasattr(owner_type, "_uif_assess_retain_for_recovery"):
        raise ValueError("Native Assess original recovery is already bound")

    def local_current(owner, issue, attempt, record, pair):
        grant, _ = pair
        return (
            owner.running.get(issue.id) is attempt and attempt.settlement_record is record
            and record.get("run") == owner._issue_state_runs.get(issue.id, 1)
            and record.get("scope_sha256") == grant.scope_sha256
        )

    def protected_current(owner, issue, attempt, pair):
        grant, original = pair
        return (
            composition.bound_assess_only(owner, issue, attempt) == pair
            and composition.remote.read_claim(owner.project_name, original.attempt_id, True) == original
            and composition.remote.clock().timestamp() < original.lease.expires_at
            and composition.current_no_write(original) is True
            and composition.verify_workspace(owner, issue, grant) == Path(attempt.workspace_path)
        )

    async def scoped_current(owner, issue, attempt, record, pair, *, recover=False):
        def check():
            if recover:
                with composition.settlement_context(owner, issue, attempt) as latest:
                    return latest == pair and protected_current(owner, issue, attempt, pair)
            return protected_current(owner, issue, attempt, pair)

        return (local_current(owner, issue, attempt, record, pair)
                and await asyncio.to_thread(check)
                and local_current(owner, issue, attempt, record, pair))

    def recover_pair(owner, issue, attempt):
        # Enter/exit on the same worker thread; ContextVar tokens cannot
        # cross threads. The provider observation itself needs no grant context.
        with composition.settlement_context(owner, issue, attempt) as pair:
            return pair

    async def retain(owner, issue, attempt, record, locator):
        pair = await asyncio.to_thread(composition.bound_assess_only, owner, issue, attempt)
        if pair is None:
            return
        try:
            value = validate_locator(locator, record["provider_intent"])
            if (not await scoped_current(owner, issue, attempt, record, pair)
                    or record.get("phase") != "report-unknown" or record.get("provider_receipt") is not None
                    or record.get("assess_original", value) != value):
                raise ValueError("Assess original no longer has exact current custody")
            session = pair[1].attempt_id
            updated = dict(record, assess_only=True, session_id=session, assess_original=value,
                           assess_attempt=attempt.attempt or 0)
            _save(owner, issue, record, updated)
        except Exception as exc:
            raise UnconfirmedTurn("Could not retain exact Assess original before provider entry") from exc
        attempt.session_id = session

    @wraps(resume)
    async def recover(owner, issue, attempt):
        record = getattr(attempt, "settlement_record", None)
        if not (type(record) is dict and record.get("assess_only") is True and "assess_original" in record
                and record.get("phase") == "report-unknown"
                and record.get("assessment_result_sha256") is None
                and "assessment_terminal_failure" not in record):
            return await resume(owner, issue, attempt)
        try:
            pair = await asyncio.to_thread(recover_pair, owner, issue, attempt)
            if (not await scoped_current(owner, issue, attempt, record, pair, recover=True)
                    or record.get("kind") != "worker" or record.get("state") != "assess"
                    or record.get("session_id") != pair[1].attempt_id
                    or record.get("issue_id") != issue.id
                    or record.get("provider_receipt") is not None
                    or record.get("report_posted") or record.get("attempted")
                    or record.get("expected_report_body") is not None or record.get("publication_event")
                    or type(record.get("assess_attempt")) is not int or record["assess_attempt"] < 0):
                return False
            binding = record["provider_intent"]
            locator = validate_locator(record["assess_original"], binding)
            original = deepcopy(record)
            turn = TurnKey(issue.id, "assess", record["run"], record["assess_attempt"],
                           binding["invocation"], binding["client"], binding["model"])
            result = await read_result(locator, turn, workers=workers, openai=openai)
            if (record != original or not await scoped_current(owner, issue, attempt, record, pair, recover=True)
                    or record != original):
                return False
            if type(result) is OpenAIAssessTerminalFailure:
                failure = validate_terminal_failure(result, locator, turn)
                _save(owner, issue, record, dict(record, assessment_terminal_failure=failure,
                                                 original_status="failed", report_posted=False))
            else:
                if (type(result) is not ModelResult or result.turn != turn
                        or type(result.session_id) is not str or not 0 < len(result.session_id) <= 256
                        or not result.session_id.strip()
                        or type(result.text) is not str or not result.text.strip() or result.author_receipt is not None
                        or result.stock_author_proof is not None):
                    return False
                raw = result.text.encode("utf-8")
                if (not 0 < len(raw) <= _MAX_RESULT or record != original):
                    return False
                receipt = dict(binding, session_id=result.session_id)
                updated = dict(record, provider_receipt=receipt, result_text=result.text,
                               assessment_result_sha256=sha256(raw).hexdigest(),
                               original_status="succeeded", report_posted=False)
                _save(owner, issue, record, updated)
                attempt.result_text = result.text
                attempt.native_provider_receipt = receipt
        except Exception:
            # The original may still have run; unknown never permits replay.
            orchestration.logger.warning("Exact Assess original remains held for %s", issue.identifier)
            return False
        return await resume(owner, issue, attempt)

    owner_type._uif_assess_retain_for_recovery = retain
    owner_type._resume_settlement = recover
