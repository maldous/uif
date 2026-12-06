"""Recover a stock-authored candidate's original hosted review through Native Core."""

import asyncio
from dataclasses import asdict
from functools import wraps
from hashlib import sha256
import json
from pathlib import Path

from .handoff_store import require
from .native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from .provider_pool import IncludedResponsesRequest, PoolRequest, ProviderRoute, RouteAvailability
from .quota_handoff import LinearKey
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _retain_handoff_original, _retained_handoff_bytes,
)
from .stokowski_local_candidate_review import LocalCandidateReview
from .stokowski_native_provider_runner import (
    ModelCall, NativeIssueObservation, NativeReviewReservation, NativeStage, _canonical_json,
    _protected_review_records,
)
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_uif1359_composition import native_review_context

_FIELD = "ordinary_hosted_review_request"
_STARTED = "ordinary_hosted_review_report_started"
_SCHEMA = "uif.ordinary-hosted-review-original/1"
_AUTHOR_LIMIT = 1024 * 1024


def _pin(raw):
    return sha256(raw).hexdigest()


def _route_fields(route):
    return {**asdict(route), "roles": sorted(route.roles)}


def _author_directory(workspace):
    directory = workspace / ".stokowski" / "ordinary-hosted-review"
    require(directory.resolve() == directory, "native_hosted_review_author_custody")
    return directory


def _hosted_review_original(call, review, *, reviewer, observation, author_port, prompt):
    require(type(call) is ModelCall and type(review) is NativeReviewReservation and call.stage == review.stage
            and type(observation) is RouteAvailability
            and observation.route == reviewer.route and observation.responses_grant is None
            and observation.request.operation_id == call.turn.invocation
            and type(observation.openrouter_offer) is ExactOpenRouterOffer
            and 0 < len(prompt.encode()) <= reviewer.max_prompt_bytes,
            "native_hosted_review_original")
    request = asdict(observation.request)
    request["route_ids"] = list(observation.request.route_ids)
    if observation.request.original_route is not None:
        request["original_route"] = _route_fields(observation.request.original_route)
    author = review.author_settlement_json
    pin = _pin(author)
    return {
        "schema": _SCHEMA, "turn": asdict(call.turn), "scope": call.stage.scope_sha256,
        "route": _route_fields(reviewer.route), "enrollment_sha256": reviewer.enrollment.source_sha256,
        "author_route": _route_fields(author_port.route), "author_sha256": pin,
        "checkpoint_sha256": _pin(review.checkpoint_json), "authority_sha256": _pin(review.authority_json),
        "comments_sha256": _pin(review.comments_json), "prompt_sha256": _pin(prompt.encode()),
        "offer": asdict(observation.openrouter_offer), "request": request,
        "observation": {key: getattr(observation, key) for key in (
            "classification", "observed_at", "expires_at", "receipt_sha256",
            "included_only", "fallback_disabled", "can_reserve",
        )},
    }


def retain_ordinary_hosted_review(call, review, *, reviewer, observation, author_port, prompt):
    """Bind the original just after the live candidate/author/prompt checks, before transport."""
    require(callable(call.retain_hosted_review_request), "native_hosted_review_original")
    call.retain_hosted_review_request(_hosted_review_original(
        call, review, reviewer=reviewer, observation=observation, author_port=author_port, prompt=prompt,
    ))


def _provider_intent(route, turn, offer):
    return {"route_id": route.route_id, "client": route.client, "model": route.model,
            "role": "review", "invocation": turn.invocation, "selected_route": _route_fields(route),
            "openrouter_offer": asdict(offer)}


def assert_retained_ordinary_hosted_review(publication, call, review, *, reviewer, observation, author_port, prompt):
    """Read back the exact active original after the worker's metadata reads."""
    original = _hosted_review_original(call, review, reviewer=reviewer, observation=observation,
                                       author_port=author_port, prompt=prompt)
    stage = call.stage
    checkpoint, settlement = _protected_review_records(publication, stage.workspace)
    record = json.loads(settlement)
    require(type(record) is dict and checkpoint == review.checkpoint_json
            and (record.get("issue_id"), record.get("identifier"), record.get("state"), record.get("run"),
                 record.get("attempt") or 0, record.get("scope_sha256"), record.get("kind"), record.get("phase"))
            == (stage.issue_id, stage.issue_identifier, stage.stage, stage.run, stage.attempt,
                stage.scope_sha256, "worker", "report-unknown")
            and record.get("report_posted") is not True
            and not {"provider_receipt", "provider_outcome", _STARTED, "expected_report_body"}.intersection(record)
            and record.get("provider_intent") == _provider_intent(reviewer.route, call.turn, observation.openrouter_offer)
            and record.get(_FIELD) == original, "native_hosted_review_current_original")
    with _handoff_directory(_author_directory(stage.workspace)) as fd:
        writer = _retained_handoff_bytes(fd, original["author_sha256"] + ".json", _AUTHOR_LIMIT)
    require(writer == review.author_settlement_json, "native_hosted_review_current_author")


def retain_hosted_review_author(workspace, request, review):
    """Copy Core's actual author bytes inside the live settlement owner's fenced write."""
    raw = review.author_settlement_json
    pin = _pin(raw)
    require(request.get("author_sha256") == pin
            and request.get("checkpoint_sha256") == _pin(review.checkpoint_json)
            and request.get("comments_sha256") == _pin(review.comments_json)
            and request.get("authority_sha256") == _pin(review.authority_json),
            "native_hosted_review_evidence")
    _retain_handoff_original(_author_directory(workspace), pin + ".json", raw, _AUTHOR_LIMIT)


def _stored_observation(original, route, offer):
    stored = original["request"]
    original_route = stored["original_route"]
    if original_route is not None:
        original_route = ProviderRoute(**{**original_route, "roles": frozenset(original_route["roles"])})
    responses = stored["responses"]
    request = PoolRequest(**{**stored, "key": LinearKey(**stored["key"]), "original_route": original_route,
                             "responses": IncludedResponsesRequest(**responses) if responses is not None else None,
                             "route_ids": tuple(stored["route_ids"])})
    return RouteAvailability(route, request, **original["observation"], openrouter_offer=offer)


async def _read_original(owner, issue, attempt, record, *, publication, reviewer, author_port):
    from .stokowski_trial_hosted_site import ordinary_endpoint
    from .stokowski_trial_hosted_transport import bind_ordinary_completion_readback

    original = record[_FIELD]
    require(type(original) is dict, "native_hosted_review_original")
    route = reviewer.route
    turn = TurnKey(**original["turn"])
    scope = original["scope"]
    offer = ExactOpenRouterOffer(**original["offer"])
    selected = _route_fields(route)
    expected_intent = _provider_intent(route, turn, offer)
    require(original["schema"] == _SCHEMA and original["route"] == selected
            and original["enrollment_sha256"] == reviewer.enrollment.source_sha256
            and original["author_route"] == _route_fields(author_port.route)
            and record["provider_intent"] == expected_intent and record["scope_sha256"] == scope
            and (turn.issue_id, turn.stage, turn.run, turn.attempt, turn.runner, turn.model)
            == (issue.id, "independent-review", record["run"], record.get("attempt") or 0, route.client, route.model)
            and (record["issue_id"], record["identifier"], record["state"], attempt.state_name, attempt.attempt or 0)
            == (issue.id, issue.identifier, turn.stage, turn.stage, turn.attempt)
            and (offer.role, offer.model) == ("review", route.model), "native_hosted_review_original")
    workspace = owner._settlement_path(issue)
    require(isinstance(workspace, Path) and workspace.is_absolute()
            and attempt.workspace_path in (None, str(workspace)), "native_hosted_review_workspace")
    stage = NativeStage(issue.id, issue.identifier, turn.stage, "review", turn.run, turn.attempt, scope, "plan", workspace)
    observation = _stored_observation(original, route, offer)
    require(observation.request.operation_id == turn.invocation, "native_hosted_review_operation")
    task = asyncio.current_task()

    def active():
        return (owner.project_name == "UIF" and owner.running.get(issue.id) is attempt
                and owner._tasks.get(issue.id) is task and issue.id in owner.claimed
                and attempt.settlement_record is record and issue.id not in owner._pending_gates
                and owner._issue_state_runs.get(issue.id) == turn.run
                and owner._issue_current_state.get(issue.id) == turn.stage
                and not (owner.pool and owner.pool.is_paused(owner.project_name)))

    async def current():
        require(active(), "native_hosted_review_claim")
        latest = await owner._publication_current_issue(issue)
        comments = await owner._publication_comments(issue.id)
        authority = owner._delivery_authority(owner._states_for(latest)[turn.stage].publication)
        checkpoint, settlement = _protected_review_records(publication, workspace)
        meta = _canonical_json(authority, "review authority")
        history = _canonical_json(comments, "review comments")
        require(active() and (latest.id, latest.identifier, latest.state) == (issue.id, issue.identifier, issue.state)
                and publication.scope(latest) == scope and authority.get("role") == "review"
                and _pin(checkpoint) == original["checkpoint_sha256"] and json.loads(settlement) == record
                and _pin(history) == original["comments_sha256"] and _pin(meta) == original["authority_sha256"],
                "native_hosted_review_current")
        return latest, checkpoint, meta, history, publication.human_context(comments)

    latest, checkpoint, authority, comments, human = await current()
    author_pin = original["author_sha256"]
    require(type(author_pin) is str and len(author_pin) == 64
            and all(ch in "0123456789abcdef" for ch in author_pin), "native_hosted_review_author_pin")
    with _handoff_directory(_author_directory(workspace)) as fd:
        author = _retained_handoff_bytes(fd, author_pin + ".json", _AUTHOR_LIMIT)
    require(_pin(author) == author_pin, "native_hosted_review_author_pin")
    issue_view = NativeIssueObservation(latest.id, latest.identifier, latest.state, latest.title, latest.description)
    review = NativeReviewReservation(stage, issue_view, checkpoint, comments, authority, author, human, current)
    call = ModelCall(turn, stage, "", None, None, current)

    async def context(candidate):
        return await native_review_context(publication, candidate, review, observation, author_port)

    async def observe(candidate):
        require(_pin(candidate.prompt.encode()) == original["prompt_sha256"], "native_hosted_review_prompt")
        return await reader(candidate)

    reader = bind_ordinary_completion_readback(ordinary_endpoint("review"), route, "review",
                                               ordinary_offer=offer, enrollment=reviewer.enrollment)
    result = await LocalCandidateReview(publication, context, observe, reviewer.max_prompt_bytes)(call)
    await current()
    return workspace, result


def install_ordinary_hosted_review_recovery(orchestrator, publication, *, reviewers, author_port):
    """Extend Core's settlement observation only for an enrolled ordinary hosted original."""
    native_resume = orchestrator.Orchestrator._resume_settlement

    @wraps(native_resume)
    async def resume(owner, issue, attempt):
        record = getattr(attempt, "settlement_record", None)
        if (type(record) is not dict or _FIELD not in record or record.get("kind") != "worker"
                or record.get("phase") != "report-unknown" or "expected_report_body" in record
                or record.get("report_posted") is True):
            return await native_resume(owner, issue, attempt)
        if _STARTED in record or "guarded_review_request" in record:
            return False
        try:
            selected = record["provider_intent"]["selected_route"]
            port = next((p for p in reviewers if _route_fields(p.route) == selected), None)
            if port is None or "provider_outcome" in record:
                return False
            workspace, result = await _read_original(owner, issue, attempt, record, publication=publication,
                                                      reviewer=port, author_port=author_port)
            receipt = {**record["provider_intent"], "session_id": result.session_id}
            require(record.get("provider_receipt", receipt) == receipt
                    and record.get("session_id") in (None, result.session_id)
                    and record.get("result_text") in (None, "", result.text),
                    "native_hosted_review_conflicting_result")
            record.update({_STARTED: True, "original_status": "succeeded",
                           "provider_receipt": receipt,
                           "result_text": result.text, "session_id": result.session_id})
            owner._save_settlement(issue, record)
            _, saved = _protected_review_records(publication, workspace)
            require(json.loads(saved) == record, "native_hosted_review_report_marker")
            attempt.session_id, attempt.result_text = result.session_id, result.text
            attempt.error, attempt.publication_event = None, None
            await owner._publish_run_report(issue, attempt, workspace, record["state"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, Unavailable, UnconfirmedTurn):
            return False
        return await native_resume(owner, issue, attempt)

    orchestrator.Orchestrator._resume_settlement = resume
