"""One direct Workers AI request through an already admitted free-route port.

This module deliberately has no credential lookup, network implementation, or
Gateway configuration.  The existing trusted reservation port owns all three
at the physical send boundary.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from typing import TYPE_CHECKING, AsyncContextManager, Awaitable, Callable

from .native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from .stokowski_cloudflare.account_admission import (
    AccountUsageEvidence,
    FreeRoute,
    allows_request,
)
from .stokowski_cloudflare.client import MAX_OUTPUT_TOKENS, MODEL_RESERVATIONS

if TYPE_CHECKING:
    from .stokowski_native_provider_runner import ModelCall


RUNNER = "workers-ai"
ROLES = {"assess": "assess", "investigate": "author", "independent-review": "review"}
_MAX_BYTES = 1024 * 1024
_RECEIPT = re.compile(r"[A-Za-z0-9_-]{1,256}")


@dataclass(frozen=True)
class WorkersAIRequest:
    """The exact request that the trusted direct port must reserve and send."""

    turn: TurnKey
    route: FreeRoute
    deadline: datetime
    body: bytes
    request_sha256: str


@dataclass(frozen=True)
class WorkersAIReply:
    """Typed, port-normalized terminal response for one exact request."""

    request: WorkersAIRequest
    receipt: str
    model: str
    text: str
    output_tokens: int


@dataclass(frozen=True)
class WorkersAIReservation:
    """Atomic no-overage reservation plus one direct trusted send.

    ``send_once`` is supplied by the existing account-bound port. It must retain
    an uncertain original outcome rather than retrying or switching accounts.
    """

    request: WorkersAIRequest
    evidence: AccountUsageEvidence
    outstanding_local: int
    request_maximum: int
    send_once: Callable[[WorkersAIRequest], Awaitable[WorkersAIReply]]


@dataclass(frozen=True)
class WorkersAISender:
    route: FreeRoute
    role: str
    deadline: datetime
    reserve: Callable[[WorkersAIRequest], AsyncContextManager[WorkersAIReservation]]
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    async def __call__(self, call: ModelCall) -> ModelResult:
        stage, turn = call.stage, call.turn
        if (
            type(self.route) is not FreeRoute
            or self.route.gateway_id is not None
            or self.route.model not in MODEL_RESERVATIONS
            or self.role not in ROLES.values() or stage.role != self.role
            or ROLES.get(stage.stage, stage.role) != self.role
            or stage.permission_mode != "plan"
            or (turn.issue_id, turn.stage, turn.run, turn.attempt)
            != (stage.issue_id, stage.stage, stage.run, stage.attempt)
            or not turn.invocation or (turn.runner, turn.model) != (RUNNER, self.route.model)
            or not _valid_prompt(call)
        ):
            raise Unavailable("Inputs do not identify an enrolled direct Workers AI turn")

        request = _direct_request(call, self.route, self.deadline)
        return await _send_direct(call, request, self.reserve, self.now)


def _valid_prompt(call):
    return (type(call.prompt) is str and bool(call.prompt.strip())
            and len(call.prompt.encode()) <= _MAX_BYTES and callable(call.assert_current))


def _direct_request(call, route, deadline):
    body = json.dumps({
        "model": route.model,
        "messages": [{"role": "user", "content": call.prompt}],
        "max_tokens": MAX_OUTPUT_TOKENS,
        "stream": False,
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(body) > _MAX_BYTES:
        raise Unavailable("Workers AI request exceeds its byte limit")
    return WorkersAIRequest(
        call.turn, route, deadline, body, sha256(body).hexdigest(),
    )


async def _send_direct(call, request, reserve, clock):
    # Recheck custody at both sides of the existing account reservation port.
    await call.assert_current()
    started = False
    result = None
    try:
        async with reserve(request) as reservation:
            await call.assert_current()
            now = clock()
            maximum = MODEL_RESERVATIONS[request.route.model]
            if (
                type(reservation) is not WorkersAIReservation
                or reservation.request != request or reservation.request_maximum != maximum
                or not allows_request(
                    request.route, reservation.evidence, now=now,
                    request_not_after=request.deadline,
                    outstanding_local=reservation.outstanding_local,
                    request_maximum=reservation.request_maximum,
                )
            ):
                raise Unavailable("Exact direct Workers AI reservation is unavailable")
            async with asyncio.timeout((request.deadline - now).total_seconds()):
                started = True
                reply = await reservation.send_once(request)
            receipt, text = _completed_reply(request, reply)
            await call.assert_current()
            result = ModelResult(request.turn, receipt, text)
    except asyncio.CancelledError:
        raise
    except Exception:
        if started:
            raise UnconfirmedTurn("Original direct Workers AI request outcome is unconfirmed") from None
        raise
    if result is None:
        if started:
            raise UnconfirmedTurn("Original direct Workers AI request outcome is unconfirmed")
        raise Unavailable("Exact direct Workers AI reservation is unavailable")
    return result


def _completed_reply(request: WorkersAIRequest, reply: object) -> tuple[str, str]:
    if (
        type(reply) is not WorkersAIReply or reply.request != request
        or reply.model != request.route.model
        or type(reply.receipt) is not str or _RECEIPT.fullmatch(reply.receipt) is None
        or type(reply.text) is not str or not reply.text.strip()
        or type(reply.output_tokens) is not int
        or not 0 < reply.output_tokens <= MAX_OUTPUT_TOKENS
    ):
        raise ValueError("Direct Workers AI reply is not an exact bounded completion")
    return reply.receipt, reply.text
