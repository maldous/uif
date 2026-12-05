"""Route the one approved fresh source assessment through the hosted sender."""

from dataclasses import replace
import json
import re

from .native_model_adapter import Unavailable, UnconfirmedTurn
from .stokowski_native_provider_runner import NativeRunner, ReservedSender
from .stokowski_hosted_readonly import HostedReadOnlySender


def bind_trial_assessment(release):
    """Leave source selection and its authenticated confirmation with Core."""
    commit = release.assessment_source_commit
    if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Trial assessment requires an exact approved source revision")
    sender = release.assessment_sender
    run = release.assessment_run
    if type(sender) is not HostedReadOnlySender or sender.role != "assess" or type(run) is not int or run <= 6:
        raise ValueError("Trial assessment requires a distinct enrolled hosted attempt")
    source = {"repo": "maldous/uif", "ref": "refs/heads/develop", "commit": commit}

    async def reserve(stage):
        if stage.issue_id != release.issue_id:
            return NativeRunner.CONFIGURED
        if (
            commit is None
            or (stage.stage, stage.role, stage.permission_mode, stage.run)
            != ("assess", "assess", "plan", run)
            or type(stage.attempt) is not int or stage.attempt < 0
            or stage.scope_sha256 != release.scope_sha256
            or stage.workspace != release.opencode.workspace
        ):
            return None
        selection = await release.reserve_other_role(stage)
        if (
            type(selection) is not ReservedSender or selection.stage != stage
            or (selection.route_id, selection.client, selection.model)
            != (sender.route.route_id, sender.route.client, sender.model)
            or selection.selected_route != sender.route
            or selection.invoke is not sender
        ):
            return None
        operation = selection.invocation

        async def invoke(call):
            if call.stage != stage or call.turn.invocation != operation or not callable(call.assert_current):
                raise Unavailable("Trial assessment does not own the native attempt")
            await call.assert_current()
            prompt = (
                call.prompt + "\n\nFor this read-only assessment, the verified owner-selected "
                "working edition is " + json.dumps(source, sort_keys=True) +
                ". If the native assessment qualifies, use that exact routing.working_source "
                "and return one complete, compact JSON report with only the required fields. "
                "State only decisive evidence. Do not repeat the prompt or include reasoning prose. "
                "If an input remains "
                "unavailable, report blocked without choosing a substitute edition."
            )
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

        return replace(selection, invoke=invoke)

    return reserve
