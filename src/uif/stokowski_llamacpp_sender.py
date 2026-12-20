"""Bounded model turns against an already selected local server."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
import os
import socket
import stat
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
_AUTHOR_STAGE = "investigate"
_AUTHOR_ROLE = "author"
_MAX_HEADER_BYTES = 16 * 1024
_MAX_PROMPT_BYTES = 1024 * 1024
_MAX_RESPONSE_BYTES = 1024 * 1024
_MAX_ARTIFACT_BYTES = 1024 * 1024


@dataclass(frozen=True)
class _WorkspacePin:
    path: Path
    device: int
    inode: int
    metadata_device: int
    metadata_inode: int


@dataclass(frozen=True)
class LlamaCppSender:
    """Bind one model to loopback; writes require an enrolled author binding."""

    host: str
    port: int
    model: str
    role: str
    max_tokens: int
    timeout_seconds: float
    author_artifact_path: str | None = None
    author_scope_sha256: str | None = None

    async def __call__(self, call: ModelCall) -> ModelResult:
        stage, turn = call.stage, call.turn
        if (
            self.host not in ("127.0.0.1", "::1")
            or type(self.port) is not int or not 1 <= self.port <= 65535
            or type(self.model) is not str or not self.model.strip()
            or type(self.max_tokens) is not int or not 1 <= self.max_tokens <= 4096
            or type(self.timeout_seconds) not in (int, float)
            or not 0 < self.timeout_seconds <= 300
            or stage.role != self.role
            or stage.stage not in READ_ONLY_STAGES
            or READ_ONLY_STAGES[stage.stage] != self.role
            or (turn.issue_id, turn.stage, turn.run, turn.attempt)
            != (stage.issue_id, stage.stage, stage.run, stage.attempt)
            or not turn.invocation or (turn.runner, turn.model) != (RUNNER, self.model)
            or type(call.prompt) is not str or not call.prompt.strip()
            or len(call.prompt) > _MAX_PROMPT_BYTES
        ):
            raise Unavailable("Inputs do not identify a bounded local llama.cpp turn")

        author = stage.stage == _AUTHOR_STAGE and stage.role == _AUTHOR_ROLE
        writable_author = author and stage.permission_mode == "auto"
        if not author and stage.permission_mode != "plan":
            raise Unavailable("Inputs do not identify a bounded local llama.cpp turn")
        if author and stage.permission_mode not in {"plan", "auto"}:
            raise Unavailable("Inputs do not identify a bounded local llama.cpp turn")
        pin = None
        if writable_author:
            try:
                if call.assert_current is None:
                    raise ValueError("Author has no current-stage callback")
                pin = _pin_author_workspace(stage, turn, self.author_artifact_path, self.author_scope_sha256)
                await call.assert_current()
            except Exception as exc:
                raise Unavailable("Local llama.cpp author workspace is unavailable before invocation") from exc
        body_value = {
            "model": self.model,
            "messages": [{"role": "user", "content": call.prompt}],
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        if writable_author:
            body_value.update(tools=[_author_tool(self.author_artifact_path)], tool_choice={
                "type": "function", "function": {"name": "save_artifact"},
            })
        body = json.dumps(body_value, separators=(",", ":")).encode("ascii")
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
        if writable_author:
            return await _author_result(result, call, pin, self.author_artifact_path)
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


def _author_tool(path):
    return {"type": "function", "function": {
        "name": "save_artifact", "description": "Save one bounded candidate artifact in the current workspace.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "const": path}, "content": {"type": "string"},
        }, "required": ["path", "content"], "additionalProperties": False},
    }}


async def _author_result(result, model_call, pin, artifact_path):
    """Persist precisely one model-returned candidate, or leave the turn uncertain."""
    turn = model_call.turn
    response_id, choices = result.get("id"), result.get("choices")
    if (
        not isinstance(response_id, str) or not response_id.strip()
        or not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict)
    ):
        raise UnconfirmedTurn("Local llama.cpp author lacks a correlated completion")
    choice = choices[0]
    message = choice.get("message")
    calls = message.get("tool_calls") if isinstance(message, dict) else None
    if (
        choice.get("finish_reason") not in {"stop", "tool_calls"}
        or not isinstance(message, dict) or message.get("role") != "assistant"
        or message.get("function_call") or not isinstance(calls, list) or len(calls) != 1
    ):
        raise UnconfirmedTurn("Local llama.cpp author did not return one terminal artifact call")
    call = calls[0]
    function = call.get("function") if isinstance(call, dict) else None
    if (
        not isinstance(call, dict) or set(call) != {"id", "type", "function"}
        or call.get("type") != "function" or not isinstance(call.get("id"), str) or not call["id"].strip()
        or not isinstance(function, dict) or set(function) != {"name", "arguments"}
        or function.get("name") != "save_artifact" or not isinstance(function.get("arguments"), str)
    ):
        raise UnconfirmedTurn("Local llama.cpp author artifact call is malformed")
    try:
        arguments = json.loads(function["arguments"])
    except (TypeError, ValueError):
        raise UnconfirmedTurn("Local llama.cpp author artifact arguments are malformed") from None
    if (
        type(arguments) is not dict or set(arguments) != {"path", "content"}
        or arguments.get("path") != artifact_path or not isinstance(arguments.get("content"), str)
    ):
        raise UnconfirmedTurn("Local llama.cpp author requested an unauthorized artifact")
    content = arguments["content"].encode("utf-8")
    if not 0 < len(content) <= _MAX_ARTIFACT_BYTES:
        raise UnconfirmedTurn("Local llama.cpp author artifact exceeds its bound")
    try:
        await model_call.assert_current()
        receipt = _write_author_artifact(pin, model_call.stage, model_call.turn, artifact_path,
                                          response_id, call["id"], content)
    except Exception as exc:
        raise UnconfirmedTurn("Local llama.cpp author artifact outcome is unconfirmed") from exc
    return ModelResult(turn, response_id, json.dumps(receipt, sort_keys=True, separators=(",", ":")))


def _write_author_artifact(pin, stage, turn, artifact_path, response_id, tool_call_id, content):
    """Create fixed workspace files atomically without overwriting a prior effect."""
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    _same_workspace(pin)
    directory = os.open(pin.path, directory_flags)
    try:
        _same_open_workspace(directory, pin)
        metadata = _open_metadata(directory)
        try:
            _same_open_metadata(metadata, pin)
            _same_workspace(pin)
        except Exception:
            os.close(metadata)
            raise
        for name in (artifact_path,):
            try:
                os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise FileExistsError(name)
        artifact_sha256 = sha256(content).hexdigest()
        token = sha256((turn.invocation + artifact_path).encode()).hexdigest()[:24]
        _atomic_new_file(directory, artifact_path, content, f".{token}.artifact.tmp")
        receipt = {
            "schema": "uif.local-llama-author-artifact/1",
            "scope_sha256": stage.scope_sha256,
            "turn": {"issue_id": turn.issue_id, "stage": turn.stage, "run": turn.run,
                     "attempt": turn.attempt, "invocation": turn.invocation,
                     "runner": turn.runner, "model": turn.model},
            "artifact": {"path": artifact_path, "sha256": artifact_sha256,
                         "size_bytes": len(content)},
            "model_response": {"id": response_id, "tool_call_id": tool_call_id},
        }
        try:
            raw_receipt = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode("ascii")
            receipt_path = _receipt_path(turn, artifact_path)
            _atomic_new_file(metadata, receipt_path, raw_receipt, f".{token}.receipt.tmp")
            observed_receipt = _read_exact_file(metadata, receipt_path)
            report = _author_report(stage, turn, artifact_path, artifact_sha256, receipt_path)
            raw_report = json.dumps(report, sort_keys=True, separators=(",", ":")).encode("ascii")
            _atomic_new_file(metadata, "report.json", raw_report, f".{token}.report.tmp")
            observed_report = _read_exact_file(metadata, "report.json")
        finally:
            os.close(metadata)
        observed = _read_exact_file(directory, artifact_path)
        if (observed != content or sha256(observed).hexdigest() != artifact_sha256
                or observed_receipt != raw_receipt or observed_report != raw_report):
            raise ValueError("Author artifact readback differs")
        return receipt
    finally:
        os.close(directory)


def _pin_author_workspace(stage, turn, artifact_path, scope_sha256):
    if stage.scope_sha256 != scope_sha256 or not _is_sha256(scope_sha256) or not _valid_leaf(artifact_path):
        raise ValueError("Author binding lacks exact scope or relative leaf")
    root = stage.workspace.absolute()
    details = root.stat(follow_symlinks=False)
    if not stat.S_ISDIR(details.st_mode):
        raise ValueError("Author workspace is not a directory")
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(root, directory_flags)
    try:
        for name in (artifact_path,):
            try:
                os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise FileExistsError(name)
        metadata = _open_metadata(directory)
        try:
            for name in ("report.json", _receipt_path(turn, artifact_path)):
                try:
                    os.stat(name, dir_fd=metadata, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                raise FileExistsError(name)
            metadata_details = os.fstat(metadata)
        finally:
            os.close(metadata)
    finally:
        os.close(directory)
    return _WorkspacePin(root, details.st_dev, details.st_ino,
                         metadata_details.st_dev, metadata_details.st_ino)


def _open_metadata(workspace):
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    metadata = os.open(".stokowski", flags, dir_fd=workspace)
    details = os.fstat(metadata)
    if not stat.S_ISDIR(details.st_mode):
        os.close(metadata)
        raise ValueError("Native metadata is not a directory")
    return metadata


def _same_workspace(pin):
    details = pin.path.stat(follow_symlinks=False)
    if not stat.S_ISDIR(details.st_mode) or (details.st_dev, details.st_ino) != (pin.device, pin.inode):
        raise ValueError("Author workspace identity changed")


def _same_open_workspace(directory, pin):
    details = os.fstat(directory)
    if not stat.S_ISDIR(details.st_mode) or (details.st_dev, details.st_ino) != (pin.device, pin.inode):
        raise ValueError("Opened author workspace identity changed")


def _same_open_metadata(metadata, pin):
    details = os.fstat(metadata)
    if not stat.S_ISDIR(details.st_mode) or (details.st_dev, details.st_ino) != (pin.metadata_device, pin.metadata_inode):
        raise ValueError("Opened native metadata identity changed")


def _atomic_new_file(directory, name, content, temporary):
    """Publish a fully written new file by link; never replace an existing effect."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(temporary, flags, 0o600, dir_fd=directory)
    try:
        view = memoryview(content)
        while view:
            count = os.write(fd, view)
            if count <= 0:
                raise OSError("short artifact write")
            view = view[count:]
        os.fsync(fd)
    except Exception:
        try:
            os.unlink(temporary, dir_fd=directory)
        except OSError:
            pass
        raise
    finally:
        os.close(fd)
    try:
        os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except OSError:
            pass


def _read_exact_file(directory, name):
    fd = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=directory)
    try:
        details = os.fstat(fd)
        if not stat.S_ISREG(details.st_mode) or details.st_size > _MAX_ARTIFACT_BYTES:
            raise ValueError("Artifact readback is not a bounded regular file")
        return os.read(fd, details.st_size + 1)
    finally:
        os.close(fd)


def _is_sha256(value):
    return type(value) is str and len(value) == 64 and all(character in "0123456789abcdef" for character in value)


def _valid_leaf(value):
    return (type(value) is str and 0 < len(value) <= 128 and value not in {".", ".."}
            and "/" not in value and "\\" not in value and "\x00" not in value)


def _receipt_path(turn, artifact_path):
    token = sha256((turn.invocation + artifact_path).encode()).hexdigest()[:24]
    return f"{token}.author-receipt.json"


def _author_report(stage, turn, artifact_path, artifact_sha256, receipt_path):
    return {
        "summary": "Bounded local author saved the configured candidate artifact.",
        "verdict": "complete",
        "claims": [{"claim": "Configured author artifact persisted", "evidence": artifact_sha256,
                    "source": f".stokowski/{receipt_path}"}],
        "verification": [{"check": "author artifact receipt", "result": "pass",
                          "detail": f"{artifact_path} sha256={artifact_sha256}"}],
        "routing": {"issue": stage.issue_identifier, "state": stage.stage, "run": stage.run},
    }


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
