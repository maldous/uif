"""Transport-independent adapter admission and structured tool envelopes."""

import re


def tool_message(message, finish):
    """Normalize only unambiguous, complete function envelopes, never prose."""
    if "function_call" in message and message["function_call"] is not None:
        if finish != "function_call" or message.get("tool_calls") is not None:
            return None, finish
        return [{"function": message["function_call"]}], "tool_calls"
    calls = message.get("tool_calls")
    if isinstance(calls, dict) and calls.get("type") == "function" and "function" in calls:
        calls = [calls]
    return calls, finish


def lookup_identity(result, model, provider):
    ref = result.get("id")
    if (result.get("usage") is None and "error" not in result and provider
            and result.get("model") == model and result.get("provider") == provider
            and isinstance(ref, str) and re.fullmatch(r"gen-[A-Za-z0-9_-]{8,120}", ref)):
        return {"reference": ref, "provider": provider}


def confirm_generation(client, pending):
    """Only an authenticated read of the exact generation can discharge missing usage."""
    from .worker import _zero, UnexpectedBilling, CapacityError, _Unavailable

    evidence = pending.get("lookup")
    if (pending["outcome"] != "inference_uncertain" or not evidence
            or not re.fullmatch(r"gen-[A-Za-z0-9_-]{8,120}", evidence["reference"])):
        return False
    client._require_billing_clear()
    try:
        client._check_policy((pending["model"], pending.get("endpoint")))
        response = client._request("generation?id=" + evidence["reference"])
        data = response.get("data")
    except (_Unavailable, CapacityError):
        return False
    if not isinstance(data, dict) or data.get("id") != evidence["reference"]:
        return False
    if (("is_byok" in data and data["is_byok"] is not False)
            or any(k in data and not _zero(data[k]) for k in ("total_cost", "usage"))):
        client.report_billing_hold()
        raise UnexpectedBilling("conflicting generation cost")
    return ("error" not in response and "error" not in data
            and data.get("model") == pending["model"] and data.get("provider_name") == evidence["provider"]
            and all(k in data for k in ("is_byok", "total_cost", "usage"))
            and data.get("cancelled") is False and data.get("finish_reason") in
            ("stop", "length", "tool_calls", "function_call", "content_filter"))


class EnrolledAdapters:
    """Owner-supplied factories only. No plugin discovery from a task or checkout."""

    def __init__(self, factories):
        self.factories = tuple(factories)

    def clients(self, record):
        from .worker import CapacityError

        clients = []
        for factory in self.factories:
            try:
                clients.append(factory(record))
            except CapacityError as error:
                if not error.allow_fallback:
                    raise
        if not clients:
            raise CapacityError("no authorized delivery adapter")
        return clients
