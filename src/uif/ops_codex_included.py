"""One isolated Codex app-server turn on ordinary ChatGPT capacity.

The owner explicitly names candidate models. Nothing here reads login files,
buys credits, consumes reset credits or starts a delivery operation.
"""

from contextlib import contextmanager
from datetime import UTC, datetime
import json
import os
import re
import selectors
import signal
import subprocess
import tempfile
import time

from .ops_chat import Admission, Answer, Rejected, Route, _UnexpectedBilling
from .ops_codex_chat import _COMMAND, _MODEL, _check, _messages, _models, _quotas
from .worker import _unique

ACCOUNT = "codex_included"
PROVIDER = "Codex/ChatGPT"
_WINDOW = 8192  # local conservative prompt budget, not a provider context claim
_FRESH = 60


def valid_models(models):
    return (
        type(models) is list
        and 1 <= len(models) <= 4
        and all(isinstance(name, str) and _MODEL.fullmatch(name) for name in models)
        and len(set(models)) == len(models)
    )


def _require(ok):
    if not ok:
        raise ValueError("Unverified Codex response")


def _allowance(reply):
    groups = reply.get("rateLimitsByLimitId")
    bucket = reply["rateLimits"] if groups is None else groups["codex"]
    legacy = reply.get("rateLimits")
    if legacy is not None and legacy.get("limitId") == "codex":
        # Never select the more permissive of conflicting account views.
        _require(legacy == bucket)
    credits = bucket["credits"]
    if (
        bucket["limitId"] != "codex"
        or bucket["planType"] not in ("pro", "plus")
        or credits["hasCredits"] is not False
        or credits["unlimited"] is not False
        or not isinstance(credits.get("balance"), str)
        or not re.fullmatch(r"0(?:\.0+)?", credits["balance"])
        or bucket["spendControlReached"] is not False
        or bucket["rateLimitReachedType"] is not None
    ):
        raise Rejected("ineligible")
    if reply["ordinaryUsageAllowed"] is not True:
        raise Rejected(
            "exhausted" if reply["ordinaryUsageAllowed"] is False else "unknown"
        )
    for key in ("primary", "secondary"):
        window = bucket.get(key)
        if key == "secondary" and window is None:
            continue
        used = window["usedPercent"]
        _require(type(used) is int and 0 <= used <= 100)
        _require(type(window["resetsAt"]) is int and window["resetsAt"] > time.time())
        if used >= 100:
            raise Rejected("exhausted")
    identity = reply["accountId"]
    _require(isinstance(identity, str) and 0 < len(identity) <= 256)
    return identity


def _catalogue(response, models):
    rows = response["data"]
    _require(isinstance(rows, list) and len(rows) <= 32)
    entries = {row["model"]: row for row in _models(response)}
    for model in models:
        matches = [r for r in rows if r.get("model") == model]
        if len(matches) != 1 or model not in entries:
            continue
        inputs = matches[0].get("inputModalities")
        if (
            isinstance(inputs, list)
            and "text" in inputs
            and "low" in entries[model].get("reasoning_levels", ())
        ):
            yield model


class _Rerouted(Exception):
    """The model that answered can no longer be verified."""


class _Client:
    def __init__(self, process, directory, approved, deadline):
        self.process = process
        self.directory = directory
        self.approved = approved
        self.deadline = deadline
        self.messages = _messages(process.stdout, deadline)
        self.sent = False
        self.quota_changed = False
        self.sequence = 0

    def receive(self):
        message = next(self.messages)
        if self.sent and message.get("method") == "account/rateLimits/updated":
            self.quota_changed = True
            return message
        if message.get("method") == "model/rerouted":
            raise _Rerouted()
        if message.get("method") == "error" or (
            self.sequence > 2
            and message.get("method")
            in ("account/updated", "account/rateLimits/updated")
        ):
            raise ValueError("Codex binding changed")
        return message

    def request(self, method, **params):
        frame = {"method": method, "params": params}
        if method != "initialized":
            self.sequence += 1
            frame["id"] = self.sequence
        raw = memoryview(json.dumps(frame, ensure_ascii=False).encode() + b"\n")
        _require(len(raw) <= 32768)
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdin, selectors.EVENT_WRITE)
            while raw:
                _check(self.approved, self.deadline)
                wait = self.deadline - time.monotonic()
                if wait <= 0 or not selector.select(wait):
                    raise TimeoutError
                _check(self.approved, self.deadline)
                if method == "turn/start":
                    self.sent = True
                raw = raw[os.write(self.process.stdin.fileno(), raw) :]
        if "id" not in frame:
            return
        while True:
            message = self.receive()
            if "id" not in message and "method" in message:
                _require(
                    not self.sent
                    or message["method"] not in ("item/completed", "turn/completed")
                )
                continue
            _require(
                type(message.get("id")) is int
                and message["id"] == self.sequence
                and "method" not in message
                and "error" not in message
                and isinstance(message.get("result"), dict)
            )
            return message["result"]

    def inventory(self, models):
        self.request(
            "initialize",
            clientInfo={"name": "uif_operations", "version": "1"},
            capabilities={"experimentalApi": True},
        )
        self.request("initialized")
        login = self.request("account/read", refreshToken=False)
        if (
            login.get("requiresOpenaiAuth") is not True
            or (login.get("account") or {}).get("type") != "chatgpt"
        ):
            raise Rejected("unauthenticated")
        limits = self.request("account/rateLimits/read")
        identity = _allowance(limits)
        available = self.request(
            "model/list", modelProvider="openai", includeHidden=False, limit=32
        )
        return identity, tuple(_catalogue(available, models)), _quotas(limits)

    def isolate(self, model, instructions):
        result = self.request(
            "thread/start",
            model=model,
            modelProvider="openai",
            cwd=self.directory,
            ephemeral=True,
            isolatedDynamicTools=True,
            dynamicTools=[],
            environments=[],
            allowProviderModelFallback=False,
            approvalPolicy="never",
            sandbox="read-only",
            baseInstructions=instructions,
            developerInstructions="Return only the requested JSON. Use at most 120 words. Never use tools.",
            config={
                "web_search": "disabled",
                "model_reasoning_effort": "low",
                "model_reasoning_summary": "none",
            },
            serviceTier="default",
        )
        thread = result["thread"]
        _require(
            result["isolatedDynamicTools"] is True
            and result["instructionSources"] == []
            and thread["ephemeral"] is True
            and thread["environments"] == []
            and thread["turns"] == []
            and thread.get("path") is None
            and result["model"] == thread["model"] == model
            and result["modelProvider"] == thread["modelProvider"] == "openai"
            and result["serviceTier"] == "default"
            and result["reasoningEffort"] == "low"
            and result["approvalPolicy"] == "never"
            and result["sandbox"]["type"] == "readOnly"
            and result["sandbox"]["networkAccess"] is False
            and isinstance(thread["id"], str)
            and bool(thread["id"])
        )
        return thread["id"]

    def turn(self, thread, content, refs):
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["answer", "references"],
            "properties": {
                "answer": {"type": "string", "maxLength": 1800},
                "references": {
                    "type": "array",
                    "items": {"type": "string", "enum": refs},
                    "minItems": 1,
                    "maxItems": len(refs),
                },
            },
        }
        reply = self.request(
            "turn/start",
            threadId=thread,
            input=[{"type": "text", "text": content}],
            outputSchema=schema,
            effort="low",
            summary="none",
            serviceTierForTurn="default",
            environments=[],
        )
        turn = reply["turn"]["id"]
        _require(isinstance(turn, str) and turn)
        final = None
        counts = {}
        while True:
            event = self.receive()
            _require("id" not in event)
            method = event["method"]
            params = event.get("params", {})
            if method not in (
                "item/started",
                "item/completed",
                "turn/completed",
                "thread/tokenUsage/updated",
            ):
                continue
            _require(params["threadId"] == thread)
            if method == "turn/completed":
                record = params["turn"]
                _require(
                    record["id"] == turn
                    and record["status"] == "completed"
                    and record.get("error") is None
                )
                break
            _require(params["turnId"] == turn)
            if method == "thread/tokenUsage/updated":
                usage = params["tokenUsage"]
                totals = usage.get("total", usage.get("last", {}))
                for source, name in (
                    ("inputTokens", "prompt_tokens"),
                    ("outputTokens", "completion_tokens"),
                    ("totalTokens", "total_tokens"),
                ):
                    value = totals.get(source)
                    if type(value) is int and 0 <= value <= 2**53 - 1:
                        counts[name] = value
                continue
            item = params["item"]
            _require(item["type"] in ("userMessage", "reasoning", "agentMessage"))
            if method == "item/completed" and item["type"] == "agentMessage":
                _require(final is None and item["phase"] == "final_answer")
                final = item["text"]
        _require(isinstance(final, str) and len(final.encode()) <= 8192)
        data = json.loads(final, object_pairs_hook=_unique)
        _require(
            set(data) == {"answer", "references"}
            and isinstance(data["answer"], str)
            and 0 < len(data["answer"].strip())
            and len(data["answer"]) <= 1800
            and isinstance(data["references"], list)
            and 1 <= len(data["references"]) <= len(refs)
            and all(ref in refs for ref in data["references"])
        )
        return Answer(data["answer"], tuple(data["references"])), counts


@contextmanager
def _host(approved, seconds):
    deadline = time.monotonic() + seconds
    env = {key: os.environ[key] for key in ("HOME", "CODEX_HOME") if key in os.environ}
    with tempfile.TemporaryDirectory(prefix="uif-chat-") as temp:
        _check(approved, deadline)
        proc = subprocess.Popen(
            [*_COMMAND, "--log-dir", temp],
            cwd=temp,
            env={**env, "PATH": "/usr/bin:/bin"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            bufsize=0,
        )
        try:
            os.set_blocking(proc.stdin.fileno(), False)
            yield _Client(proc, temp, approved, deadline)
        finally:
            proc.stdin.close()
            proc.stdout.close()
            try:
                proc.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=0.5)


class CodexIncluded:
    def __init__(self, *, models, approved):
        if not valid_models(models) or not callable(approved):
            raise ValueError("Explicit Codex approval required")
        self.held = False
        self.models = tuple(models)
        self.approved = lambda: not self.held and approved() is True
        self.snapshot = (0, [])

    def observations(self):
        from copy import deepcopy

        expires, rows = self.snapshot
        return deepcopy(rows) if time.monotonic() < expires else []

    def observe(self, state, models=(), **metrics):
        row = dict(
            name=PROVIDER,
            account_label=ACCOUNT,
            configured=True,
            state=state,
            observed_at=datetime.now(UTC).isoformat(),
            **metrics,
        )
        if state in ("eligible", "available"):
            row.update(
                authenticated=True,
                reachable=True,
                eligible=True,
                supported=True,
                ordinary_usage_allowed=True,
            )
        if state == "available":
            row.update(available=True)
        self.snapshot = (
            time.monotonic() + _FRESH,
            [dict(row, model=model) for model in models] or [row],
        )

    def discover(self, project):
        if self.held:
            return ()
        try:
            with _host(self.approved, 8) as host:
                identity, models, quotas = host.inventory(self.models)
            self.observe("eligible" if models else "ineligible", models, quotas=quotas)
            return tuple(self.route(project, identity, model) for model in models)
        except Rejected as exc:
            self.observe(exc.state)
        except Exception:
            self.observe("unknown")
        return ()

    def route(self, project, identity, model):
        def approve(actor, scope, prompt):
            return (
                scope == project
                and bool(actor)
                and self.approved() is True
                and bool(prompt.sources)
                and all(s.visibility == "public" for s in prompt.sources)
                and prompt.required_context() <= _WINDOW
            )

        def verify(window):
            if window > _WINDOW or self.approved() is not True:
                return Admission("ineligible")
            return Admission(
                "available",
                False,
                _WINDOW,
                frozenset({"text", "bounded_json"}),
                included_usage=True,
            )

        def complete(prompt):
            host = None
            started = time.monotonic()
            try:
                public, user = prompt.messages()
                _require(
                    all(s.visibility == "public" for s in prompt.sources)
                    and prompt.required_context() <= _WINDOW
                )
                with _host(self.approved, 35) as host:
                    account, models, quotas = host.inventory(self.models)
                    _require(account == identity and model in models)
                    thread = host.isolate(model, public["content"])
                    latest = host.request("account/rateLimits/read")
                    _require(_allowance(latest) == identity)
                    answer, counts = host.turn(
                        thread, user["content"], [s.reference for s in prompt.sources]
                    )
                    # Dollar usage is separately reported, if available.
                    # A missing estimate is never converted into a zero receipt.
                    try:
                        bill = host.request("account/usage/read", threadId=thread).get(
                            "threadUsage"
                        )
                        if bill and bill.get("threadId") == thread:
                            amount = bill.get("nativeUsageUsdMicros")
                            if type(amount) is int and amount > 0:
                                self.held = True
                                self.observe("disabled")
                                raise _UnexpectedBilling()
                            if type(amount) is int and amount == 0:
                                counts.update(cost=0, currency="USD")
                    except (_Rerouted, _UnexpectedBilling):
                        raise
                    except Exception:
                        # A changed login or failed optional read cannot undo a
                        # settled answer, but the earlier quota may now be stale.
                        self.observe("unknown")
                        return answer
                if host.quota_changed:
                    self.observe("unknown", [model], **counts)
                    return answer
                self.observe(
                    "available",
                    [model],
                    quotas=_quotas(latest),
                    latency_ms=round((time.monotonic() - started) * 1000),
                    **counts,
                )
                return answer
            except _UnexpectedBilling:
                raise
            except Exception as exc:
                if host is not None and host.sent:
                    self.observe("unknown")
                    raise RuntimeError("Unconfirmed Codex turn") from None
                state = exc.state if isinstance(exc, Rejected) else "unknown"
                self.observe(state)
                raise Rejected(state) from None

        return Route(
            "codex-" + model,
            PROVIDER,
            model,
            ACCOUNT,
            frozenset({project}),
            approve,
            verify,
            complete,
        )
