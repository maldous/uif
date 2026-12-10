import asyncio
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS

from unittest import TestCase

from uif.stokowski_native_assess_recovery import bind_native_assess_original_recovery


class RetainedAssessRecoveryTests(TestCase):
    def test_retained_original_only(self):
        for outcome in ("completed", "absent", "wrong", "custody-changed", "save-failed"):
            with self.subTest(outcome=outcome):
                _check_retained_original(outcome)

    def test_openai_terminal_failure_recovers_only_original_without_success_or_replay(self):
        for correlated in (True, False):
            with self.subTest(correlated=correlated):
                _check_openai_terminal_failure(correlated)


def _check_retained_original(outcome):
    signals = []
    issue = NS(id="issue-uuid", identifier="UIF-1")
    grant = NS(scope_sha256="scope")
    claim = NS(attempt_id="claim-id", lease=NS(expires_at=2**53))
    pair = grant, claim
    attempt = NS(attempt=0, workspace_path="/workspace", session_id=None)
    route = dict(route_id="workers", model="test", client="workers-ai", provider="cloudflare")
    binding = dict(route_id="workers", model="test", client="workers-ai", invocation="op",
                   role="assess", selected_route=route)
    record = dict(issue_id=issue.id, kind="worker", phase="report-unknown", state="assess",
                  run=1, scope_sha256=grant.scope_sha256, provider_intent=binding)
    attempt.settlement_record = record

    class Owner:
        project_name = "UIF"
        running = {issue.id: attempt}
        _issue_state_runs = {issue.id: 1}

        def _save_settlement(self, current_issue, current_record):
            assert current_issue is issue and current_record is record
            if outcome == "save-failed" and "provider_receipt" in record:
                raise OSError("simulated local write error")
            signals.append("save")

        async def _resume_settlement(self, current_issue, current_attempt):
            assert current_issue is issue and current_attempt is attempt
            assert record["provider_receipt"] == dict(binding, session_id="receipt")
            assert attempt.result_text == "done"
            signals.append("existing-settlement")
            return True

    remote = NS(read_claim=lambda *_: claim, clock=lambda: datetime.now(timezone.utc))
    composition = NS(bound_assess_only=lambda *_: pair, remote=remote,
                     current_no_write=lambda _: True,
                     verify_workspace=lambda *_: Path(attempt.workspace_path),
                     settlement_context=lambda *_: nullcontext(pair))
    orchestration = NS(Orchestrator=Owner, logger=NS(warning=lambda *_: None))

    async def observe(**locator):
        assert locator == {"operation": "op", "original": "a" * 64}
        signals.append("read-only")
        if outcome == "absent":
            return None
        if outcome == "custody-changed":
            composition.current_no_write = lambda _: False
        digest = "b" * 64 if outcome == "wrong" else "a" * 64
        return dict(status="completed", original=digest, receipt="receipt", text="done")

    bind_native_assess_original_recovery(orchestration, composition, workers=observe)
    owner = Owner()

    async def exercise():
        await owner._uif_assess_retain_for_recovery(
            issue, attempt, record, dict(schema="uif.workers-free-assess.original/1",
                                        operation="op", original="a" * 64),
        )
        assert record["session_id"] == attempt.session_id == claim.attempt_id
        return await owner._resume_settlement(issue, attempt)

    assert asyncio.run(exercise()) is (outcome == "completed")
    if outcome == "completed":
        assert signals == ["save", "read-only", "save", "existing-settlement"]
    else:
        assert signals == ["save", "read-only"]
        assert "provider_receipt" not in record
        assert record["phase"] == "report-unknown"


def _check_openai_terminal_failure(correlated):
    from uif.native_model_adapter import OpenAIAssessTerminalFailure

    issue = NS(id="issue-uuid", identifier="UIF-1")
    grant = NS(scope_sha256="scope")
    claim = NS(attempt_id="claim-id", lease=NS(expires_at=2**53))
    pair = grant, claim
    signals = []
    route = dict(route_id="openai", model="model", client="responses", provider="openai-responses-capped")
    binding = dict(route_id="openai", model="model", client="responses", invocation="op",
                   role="assess", selected_route=route)
    locator = dict(schema="uif.openai-metered-assess.original/1", operation="op",
                   attempt_key="a" * 64, original="b" * 64, model="model", max_output_tokens=64)
    record = dict(issue_id=issue.id, kind="worker", phase="report-unknown", state="assess",
                  run=1, scope_sha256=grant.scope_sha256, provider_intent=binding,
                  assess_only=True, session_id=claim.attempt_id, assess_original=locator, assess_attempt=0)
    attempt = NS(attempt=0, workspace_path="/workspace", session_id=claim.attempt_id,
                 settlement_record=record)

    class Owner:
        project_name = "UIF"
        running = {issue.id: attempt}
        _issue_state_runs = {issue.id: 1}

        def _save_settlement(self, current_issue, current_record):
            assert current_issue is issue and current_record is record
            signals.append("retain-failure")

        async def _resume_settlement(self, current_issue, current_attempt):
            assert current_issue is issue and current_attempt is attempt
            assert record["original_status"] == "failed"
            assert "provider_receipt" not in record
            assert "assessment_result_sha256" not in record
            assert "result_text" not in record
            assert record["assessment_terminal_failure"] == dict(
                provider="openai-responses-capped", operation="op", model="model", attempt_key="a" * 64,
                original="b" * 64, http_status=429, response_sha256="c" * 64, reason="http-error",
            )
            signals.append("exact-settlement")
            return True

    remote = NS(read_claim=lambda *_: claim, clock=lambda: datetime.now(timezone.utc))
    composition = NS(bound_assess_only=lambda *_: pair, remote=remote,
                     current_no_write=lambda _: True,
                     verify_workspace=lambda *_: Path(attempt.workspace_path),
                     settlement_context=lambda *_: nullcontext(pair))
    orchestration = NS(Orchestrator=Owner, logger=NS(warning=lambda *_: None))

    async def observe(*, locator, turn):
        signals.append("read-only")
        return OpenAIAssessTerminalFailure(turn,
            locator["attempt_key"], locator["original"] if correlated else "d" * 64, 429, "c" * 64, "http-error")

    bind_native_assess_original_recovery(orchestration, composition, openai=observe)
    owner = Owner()
    assert asyncio.run(owner._resume_settlement(issue, attempt)) is correlated
    if correlated:
        assert asyncio.run(owner._resume_settlement(issue, attempt)) is True
        assert signals == ["read-only", "retain-failure", "exact-settlement", "exact-settlement"]
    else:
        assert signals == ["read-only"]
        assert "assessment_terminal_failure" not in record
