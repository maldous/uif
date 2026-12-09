"""Bounded wire translation for the ordinary OpenRouter author relay.

Only translate a complete in-memory completion returned by the exact
journalled request. This module cannot retrieve, journal, send, verify billing
or recover missing output. A caller must hold an original if translation
fails after upstream submission, not retry the request or infer a result.
"""
import json
from math import isfinite
import re


_MAX_BYTES = 512 * 1024
_MAX_TOOLS = 64
_OPENROUTER_ID = re.compile(r"gen-[A-Za-z0-9-]{1,140}")
_CALL_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_FINISH = {"stop", "tool_calls", "length", "content_filter"}


class SSEProtocolError(ValueError):
    """Unsupported or unconfirmed SSE wire shape, without payload in errors."""


def _require(value):
    if not value:
        raise SSEProtocolError("Ordinary author SSE wire is not confirmed")


def _encode(value):
    try:
        return json.dumps(value, ensure_ascii=True, allow_nan=False,
                          separators=(",", ":")).encode("ascii")
    except (TypeError, ValueError, RecursionError):
        raise SSEProtocolError("Ordinary author SSE wire is not confirmed") from None


def negotiate_streaming_request(body):
    """Return upstream non-streaming JSON and downstream usage preference.

    Do not widen the journal's wire field allowlist. The journal independently
    checks the returned body and binds the provider's model and price.
    """
    _require(type(body) is dict and body.get("stream") is True)
    options = body.get("stream_options", {})
    _require(type(options) is dict and options.keys() <= {"include_usage"})
    include_usage = options.get("include_usage", False)
    _require(type(include_usage) is bool and len(_encode(body)) <= _MAX_BYTES)
    return {key: value for key, value in body.items()
            if key not in {"stream", "stream_options"}}, include_usage


def _json_object_no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _invalid_constant(value):
    raise SSEProtocolError("Ordinary author tool arguments are not confirmed")


def _finite_float(value):
    result = float(value)
    _require(isfinite(result))
    return result


def _tool_deltas(calls):
    _require(type(calls) is list and len(calls) <= _MAX_TOOLS)
    seen = set()
    indexed = []
    for index, call in enumerate(calls):
        _require(type(call) is dict and call.keys() <= {"index", "id", "type", "function"}
                 and call.get("type") == "function"
                 and type(call.get("id")) is str and _CALL_ID.fullmatch(call["id"])
                 and call["id"] not in seen)
        if "index" in call:
            _require(type(call["index"]) is int and call["index"] == index)
        fn = call.get("function")
        _require(type(fn) is dict and fn.keys() == {"name", "arguments"}
                 and type(fn["name"]) is str and _NAME.fullmatch(fn["name"])
                 and type(fn["arguments"]) is str)
        try:
            arguments = json.loads(fn["arguments"], object_pairs_hook=_json_object_no_duplicates,
                                   parse_constant=_invalid_constant, parse_float=_finite_float)
        except (ValueError, RecursionError):
            raise SSEProtocolError("Ordinary author tool arguments are not confirmed") from None
        _require(type(arguments) is dict)
        seen.add(call["id"])
        indexed.append({"index": index, "id": call["id"], "type": "function",
                        "function": {"name": fn["name"], "arguments": fn["arguments"]}})
    return indexed


def render_completion_sse(response, *, expected_model, expected_generation, include_usage=False):
    """Translate one checked provider completion into complete SSE bytes.

    Expected identifiers must be from the pinned provider offer and the
    exact captured journal record, not an untrusted request. This function
    validates all fields and constructs all frames before returning bytes.
    """
    _require(type(response) is dict and len(_encode(response)) <= _MAX_BYTES
             and response.get("object", "chat.completion") == "chat.completion"
             and type(expected_model) is str and 0 < len(expected_model) <= 256
             and type(expected_generation) is str and _OPENROUTER_ID.fullmatch(expected_generation)
             and type(response.get("model")) is str and response["model"] == expected_model
             and type(response.get("id")) is str and response["id"] == expected_generation
             and type(include_usage) is bool)
    created = response.get("created")
    _require(type(created) is int and 0 < created <= 2**53 - 1)
    choices = response.get("choices")
    _require(type(choices) is list and len(choices) == 1 and type(choices[0]) is dict)
    choice = choices[0]
    _require(type(choice.get("index")) is int and choice["index"] == 0
             and type(choice.get("finish_reason")) is str and choice["finish_reason"] in _FINISH)
    msg = choice.get("message")
    _require(type(msg) is dict and msg.get("role") == "assistant"
             and msg.get("refusal") is None and msg.get("function_call") is None
             and msg.get("audio") is None
             and msg.get("reasoning_details") in (None, [])
             and msg.get("annotations") in (None, []))
    content = msg.get("content")
    _require(content is None or type(content) is str)
    reasoning = msg.get("reasoning_content")
    alias = msg.get("reasoning")
    _require((reasoning is None or type(reasoning) is str)
             and (alias is None or type(alias) is str)
             and (reasoning is None or alias is None or reasoning == alias))
    if reasoning is None:
        reasoning = alias
    raw_calls = msg.get("tool_calls")
    calls = _tool_deltas([] if raw_calls is None else raw_calls)
    finish = choice["finish_reason"]
    _require(bool(calls) == (finish == "tool_calls"))
    _require(finish != "stop" or type(content) is str)

    envelope = {"object": "chat.completion.chunk", "id": expected_generation,
                "model": expected_model, "created": created}

    def frame(delta, finish_reason=None):
        return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]}

    frames = [frame({"role": "assistant"})]
    if reasoning is not None:
        frames.append(frame({"reasoning_content": reasoning}))
    if content is not None:
        frames.append(frame({"content": content}))
    if calls:
        frames.append(frame({"tool_calls": calls}))
    frames.append(frame({}, finish))
    if include_usage:
        usage = response.get("usage")
        fields = ("prompt_tokens", "completion_tokens", "total_tokens")
        _require(type(usage) is dict and all(type(usage.get(k)) is int and 0 <= usage[k] <= 2**53 - 1
                                             for k in fields))
        frames.append({"choices": [], "usage": {k: usage[k] for k in fields}})
    result = b"".join(b"data: " + _encode(envelope | data) + b"\n\n" for data in frames)
    result += b"data: [DONE]\n\n"
    _require(len(result) <= _MAX_BYTES)
    return result
