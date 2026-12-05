"""Route the one approved fresh source assessment through the local sender."""

from dataclasses import replace
import json
import re
from uuid import uuid4

from .native_model_adapter import Unavailable, UnconfirmedTurn
from .stokowski_native_provider_runner import NativeRunner, ReservedSender


def bind_trial_assessment(release, reviewer_ready):
    """Leave source selection and its authenticated confirmation with Core."""
    commit = release.assessment_source_commit
    if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Trial assessment requires an exact approved source revision")
    sender = replace(release.ports.reviewer.sender, role="assess")
    source = {"repo": "maldous/uif", "ref": "refs/heads/develop", "commit": commit}

    async def reserve(stage):
        if stage.issue_id != release.issue_id:
            return NativeRunner.CONFIGURED
        if (
            commit is None
            or (stage.stage, stage.role, stage.permission_mode, stage.run, stage.attempt)
            != ("assess", "assess", "plan", 6, 0)
            or stage.scope_sha256 != release.scope_sha256
            or stage.workspace != release.opencode.workspace
            or not await reviewer_ready()
        ):
            return None
        operation = uuid4().hex

        async def invoke(call):
            if call.stage != stage or call.turn.invocation != operation or not callable(call.assert_current):
                raise Unavailable("Trial assessment does not own the native attempt")
            await call.assert_current()
            prompt = (
                call.prompt + "\n\nFor this read-only assessment, the verified owner-selected "
                "working edition is " + json.dumps(source, sort_keys=True) +
                ". If the native assessment qualifies, use that exact routing.working_source "
                "and return the full Core report as one JSON object. If an input remains "
                "unavailable, report blocked without choosing a substitute edition."
            )
            if not await reviewer_ready():
                raise Unavailable("Pinned Qwen has insufficient runtime for this assessment")
            result = await sender(replace(call, prompt=prompt))
            await call.assert_current()
            text = result.text.strip()
            if text.startswith("```json\n") and text.endswith("\n```"):
                text = text[8:-4]
            try:
                report = json.loads(text)
                if type(report) is not dict or not (
                    isinstance(report.get("summary"), str) and report["summary"].strip()
                    or isinstance(report.get("claims"), list) and report["claims"]
                ):
                    raise ValueError("Trial assessment report has no Core-readable evidence")
                routing = report.get("routing")
                if type(routing) is not dict or (
                    routing.get("issue"), routing.get("state"), routing.get("run")
                ) != (stage.issue_identifier, stage.stage, stage.run):
                    raise ValueError("Trial assessment report differs from the native attempt")
                if report.get("verdict") in ("approve", "complete") and routing.get("working_source") != source:
                    raise ValueError()
            except (ValueError, TypeError):
                raise UnconfirmedTurn("Trial assessment report is not bound to the exact native attempt and source") from None
            return replace(result, text="```json\n" + json.dumps(report) + "\n```")

        return ReservedSender(stage, "uif1374-qwen-assess", "llama.cpp", sender.model, operation, invoke)

    return reserve
