"""One bounded, read-only completion against an already selected local server."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import socket
from typing import TYPE_CHECKING

from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn

if TYPE_CHECKING:
    from .stokowski_native_provider_runner import ModelCall


RUNNER = "llama.cpp"
READ_ONLY_STAGES = {
    "assess": "assess",
    "investigate": "author",
    "independent-review": "review",
}
_MAX_HEADER_BYTES = 16 * 1024
_MAX_PROMPT_BYTES = 1024 * 1024
_MAX_RESPONSE_BYTES = 1024 * 1024


@dataclass(frozen=True)
class LlamaCppSender:
    """Bind a single model and plan-mode role to a numeric loopback endpoint."""

    host: str
    port: int
    model: str
    role: str
    max_tokens: int
    timeout_seconds: float

    async def __call__(self, call: ModelCall) -> ModelResult:
        stage, turn = call.stage, call.turn
        if (
            self.host not in ("127.0.0.1", "::1")
            or type(self.port) is not int or not 1 <= self.port <= 65535
            or type(self.model) is not str or not self.model.strip()
            or type(self.max_tokens) is not int or not 1 <= self.max_tokens <= 4096
            or type(self.timeout_seconds) not in (int, float)
            or not 0 < self.timeout_seconds <= 300
            or stage.permission_mode != "plan" or stage.role != self.role
            or stage.stage not in READ_ONLY_STAGES
            or READ_ONLY_STAGES[stage.stage] != self.role
            or (turn.issue_id, turn.stage, turn.run, turn.attempt)
            != (stage.issue_id, stage.stage, stage.run, stage.attempt)
            or not turn.invocation or (turn.runner, turn.model) != (RUNNER, self.model)
            or type(call.prompt) is not str or not call.prompt.strip()
            or len(call.prompt) > _MAX_PROMPT_BYTES
        ):
            raise Unavailable("Inputs do not identify a bounded local llama.cpp turn")

        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "user", "content": call.prompt}],
            "max_tokens": self.max_tokens,
            "stream": False,
        }).encode("ascii")
        if len(body) > _MAX_PROMPT_BYTES:
            raise Unavailable("Local llama.cpp request exceeds its byte limit")

        authority = f"[{self.host}]" if self.host == "::1" else self.host
        headers = (
            "POST /v1/chat/completions HTTP/1.1\r\n"
            f"Host: {authority}:{self.port}\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")

        writer = None
        try:
            async with asyncio.timeout(self.timeout_seconds):
                reader, writer = await asyncio.open_connection(
                    self.host, self.port, flags=socket.AI_NUMERICHOST, limit=_MAX_HEADER_BYTES,
                )
                writer.write(headers + body)
                await writer.drain()
                result = await _read_completion(reader)
        except (OSError, TimeoutError, ValueError, EOFError, RecursionError, asyncio.LimitOverrunError):
            if writer is None:
                raise Unavailable("Local llama.cpp connection was not established") from None
            raise UnconfirmedTurn("Local llama.cpp request outcome is unconfirmed") from None
        finally:
            if writer is not None:
                writer.close()

        if type(result) is not dict or result.get("model") != self.model:
            raise UnconfirmedTurn("Local llama.cpp response model does not match its selection")
        response_id, choices = result.get("id"), result.get("choices")
        if (
            type(response_id) is not str or not response_id.strip()
            or type(choices) is not list or len(choices) != 1 or type(choices[0]) is not dict
        ):
            raise UnconfirmedTurn("Local llama.cpp response lacks a correlated completion")
        choice = choices[0]
        message = choice.get("message")
        if (
            choice.get("finish_reason") != "stop" or type(message) is not dict
            or message.get("role") != "assistant" or message.get("tool_calls")
            or message.get("function_call")
            or type(message.get("content")) is not str or not message["content"].strip()
        ):
            raise UnconfirmedTurn("Local llama.cpp did not return a terminal text result")
        return ModelResult(turn, response_id, message["content"])


async def _read_completion(reader: asyncio.StreamReader):
    headers = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n")
    status = headers[0].split(maxsplit=2)
    if len(status) < 2 or status[:2] not in ([b"HTTP/1.0", b"200"], [b"HTTP/1.1", b"200"]):
        raise UnconfirmedTurn("Local llama.cpp returned a non-success HTTP response")

    lengths = []
    for header in headers[1:-2]:
        name, delimiter, value = header.partition(b":")
        if not delimiter or not name or name != name.strip():
            raise UnconfirmedTurn("Local llama.cpp sent malformed HTTP response headers")
        if name.lower() == b"transfer-encoding":
            raise UnconfirmedTurn("Local llama.cpp response was not a fixed-length completion")
        if name.lower() == b"content-length":
            lengths.append(value.strip())

    if len(lengths) != 1 or not lengths[0].isdigit():
        raise UnconfirmedTurn("Local llama.cpp response lacks a fixed byte length")
    length = int(lengths[0])
    if not 0 < length <= _MAX_RESPONSE_BYTES:
        raise UnconfirmedTurn("Local llama.cpp response exceeds its byte limit")
    return json.loads(await reader.readexactly(length))
