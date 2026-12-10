"""One Responses request under the existing included-credit reservation."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
from typing import TYPE_CHECKING, AsyncContextManager, Awaitable, Callable

from .native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from .openai_quota_admission import ApiCreditEvidence, ApiRoute, allows_openai_api

if TYPE_CHECKING:
    from .stokowski_native_provider_runner import ModelCall


RUNNER = "responses"
ENDPOINT = "https://api.openai.com/v1/responses"
ROLES = {"assess": "assess", "investigate": "author", "independent-review": "review"}
_MAX_BYTES = 1024 * 1024


@dataclass(frozen=True)
class ResponsesRequest:
    turn: TurnKey
    route: ApiRoute
    deadline: datetime
    body: bytes
    method = "POST"
    endpoint = ENDPOINT


@dataclass(frozen=True)
class ResponsesReply:
    """Transport attestation for one exact HTTP exchange, before parsing."""

    request: ResponsesRequest
    http_status: int
    body: bytes


@dataclass(frozen=True)
class ResponsesReservation:
    """Atomic custody of the authenticated, same-credential one-shot transport.

    The existing owner must reserve the bound request's worst-case spend and
    journal its original outcome. The transport permits no redirects, retries,
    credential substitution or auxiliary sends. Cancellation after entry does
    not release an unresolved liability.
    """

    request: ResponsesRequest
    evidence: ApiCreditEvidence
    intent: str
    unsettled_upper_microusd: int
    request_upper_microusd: int
    send_once: Callable[[ResponsesRequest], Awaitable[ResponsesReply]]


@dataclass(frozen=True)
class OpenAIResponsesSender:
    route: ApiRoute
    role: str
    max_output_tokens: int
    deadline: datetime
    reserve: Callable[[ResponsesRequest], AsyncContextManager[ResponsesReservation]]
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    async def __call__(self, call: ModelCall) -> ModelResult:
        stage, turn = call.stage, call.turn
        if (
            type(self.route) is not ApiRoute or self.route.operation != "responses.create"
            or self.role not in ROLES.values() or stage.role != self.role
            or ROLES.get(stage.stage, stage.role) != self.role
            or stage.permission_mode != "plan"
            or (turn.issue_id, turn.stage, turn.run, turn.attempt)
            != (stage.issue_id, stage.stage, stage.run, stage.attempt)
            or not turn.invocation or (turn.runner, turn.model) != (RUNNER, self.route.model)
            or type(self.max_output_tokens) is not int or self.max_output_tokens <= 0
            or type(call.prompt) is not str or not call.prompt.strip()
            or len(call.prompt) > _MAX_BYTES or call.assert_current is None
        ):
            raise Unavailable("Inputs do not identify an enrolled Responses turn")

        body = json.dumps({
            "model": self.route.model,
            "input": call.prompt,
            "max_output_tokens": self.max_output_tokens,
            "store": False,
            "stream": False,
        }).encode("ascii")
        if len(body) > _MAX_BYTES:
            raise Unavailable("Responses request exceeds its byte limit")

        request = ResponsesRequest(turn, self.route, self.deadline, body)
        await call.assert_current()
        entered = False
        result = None
        try:
            async with self.reserve(request) as reservation:
                await call.assert_current()
                now = self.now()
                if (
                    type(reservation) is not ResponsesReservation or reservation.request != request
                    or not allows_openai_api(
                        self.route, reservation.evidence, intent=reservation.intent,
                        now=now, deadline=self.deadline,
                        unsettled_upper_microusd=reservation.unsettled_upper_microusd,
                        request_upper_microusd=reservation.request_upper_microusd,
                    )
                ):
                    raise Unavailable("Exact Responses reservation is unavailable")
                entered = True
                async with asyncio.timeout((self.deadline - now).total_seconds()):
                    reply = await reservation.send_once(request)
                receipt, text = _completed_response(request, reply, self.max_output_tokens)
                await call.assert_current()
                result = ModelResult(turn, receipt, text)
            if result is None:
                raise Unavailable("Responses reservation returned no result")
            return result
        except asyncio.CancelledError:
            raise
        except Exception:
            if entered:
                raise UnconfirmedTurn("Original Responses request outcome is unconfirmed") from None
            raise


def _completed_response(request, reply, max_output_tokens):
    if (
        type(reply) is not ResponsesReply or reply.request != request
        or type(reply.http_status) is not int or reply.http_status != 200
        or type(reply.body) is not bytes or not 0 < len(reply.body) <= _MAX_BYTES
    ):
        raise ValueError("Unbound or unsuccessful Responses exchange")

    result = json.loads(reply.body)
    receipt, usage = result.get("id"), result.get("usage")
    if (
        result.get("object") != "response" or result.get("model") != request.route.model
        or result.get("status") != "completed" or result.get("error") is not None
        or result.get("incomplete_details") is not None
        or type(receipt) is not str or re.fullmatch(r"resp_[A-Za-z0-9_-]{1,200}", receipt) is None
        or type(usage) is not dict or type(usage.get("output_tokens")) is not int
        or not 0 < usage["output_tokens"] <= max_output_tokens
        or type(result.get("output")) is not list
    ):
        raise ValueError("Responses exchange lacks an exact bounded completion")

    messages = []
    for output in result["output"]:
        if output.get("type") == "reasoning":
            continue
        if (
            output.get("type") != "message" or output.get("role") != "assistant"
            or output.get("status") != "completed" or type(output.get("content")) is not list
        ):
            raise ValueError("Responses exchange returned an unsupported output")
        for content in output["content"]:
            if content.get("type") != "output_text" or type(content.get("text")) is not str:
                raise ValueError("Responses exchange returned a non-text result")
            messages.append(content["text"])
    text = "\n".join(messages)
    if not text.strip():
        raise ValueError("Responses exchange returned an empty result")
    return receipt, text
