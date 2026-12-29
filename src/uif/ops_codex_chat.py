"""Owner-enabled Codex metadata only. Never initiate a thread or a turn."""

import json
import os
import re
import selectors
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime

from .ops_chat import Route
from .worker import _unique

_COMMAND = ("/bin/codex", "app-server", "--stdio", "--forced-login-method", "chatgpt")
_MAX_BYTES = 512 * 1024
_MODELS = 32
_TTL = 60
_BUDGET = 2.5  # Leave room for shutdown within the three-second request budget.
_MODEL = re.compile(r"(?:gpt-|codex-|o[0-9])[a-z0-9.-]{0,79}")
_EFFORT = ("none", "minimal", "low", "medium", "high", "xhigh")


def _messages(stdout, deadline):
    """Bound both unsolicited notifications and replies under one deadline."""
    remaining = _MAX_BYTES
    pending = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(stdout, selectors.EVENT_READ)
        while remaining:
            wait = deadline - time.monotonic()
            if wait <= 0 or not selector.select(wait):
                raise TimeoutError
            chunk = os.read(stdout.fileno(), min(16384, remaining))
            if not chunk:
                raise EOFError
            remaining -= len(chunk)
            pending.extend(chunk)
            while b"\n" in pending:
                line, _, pending = pending.partition(b"\n")
                message = json.loads(line, object_pairs_hook=_unique)
                if not isinstance(message, dict) or time.monotonic() >= deadline:
                    raise ValueError
                yield message
    raise ValueError


def _quotas(response):
    # Percentages belong to the account bucket. They are not token counts,
    # per-model limits, or permission to spend.
    buckets = response.get("rateLimitsByLimitId")
    if isinstance(buckets, dict):
        bucket = buckets.get("codex")
    else:
        bucket = response.get("rateLimits")
    if not isinstance(bucket, dict) or bucket.get("limitId") != "codex":
        return None
    quotas = []
    for name in ("primary", "secondary"):
        window = bucket.get(name)
        if not isinstance(window, dict):
            continue
        used = window.get("usedPercent")
        if type(used) is not int or not 0 <= used <= 100:
            continue
        row = {"unit": "percent", "window": name, "used": used, "limit": 100}
        reset = window.get("resetsAt")
        if type(reset) is int and 0 < reset <= 253402300799:
            row["reset_at"] = datetime.fromtimestamp(reset, UTC).isoformat()
        quotas.append(row)
    return quotas or None


def _models(response):
    rows = response.get("data")
    if not isinstance(rows, list) or len(rows) > _MODELS:
        return
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("hidden") is not False:
            continue
        model = row.get("model")
        if not isinstance(model, str) or not _MODEL.fullmatch(model) or model in seen:
            continue
        seen.add(model)
        observation = {"model": model}
        efforts = row.get("supportedReasoningEfforts")
        if isinstance(efforts, list):
            observation["reasoning_levels"] = [
                entry["reasoningEffort"]
                for entry in efforts[:8]
                if isinstance(entry, dict) and entry.get("reasoningEffort") in _EFFORT
            ]
        yield observation


class _Discard(Exception):
    """Account identity or owner approval changed during discovery."""


def _check(approved, deadline):
    if approved is not None:
        try:
            granted = approved()
        except Exception as error:
            raise _Discard from error
        if granted is not True:
            raise _Discard
    if time.monotonic() >= deadline:
        raise TimeoutError


def _read(process, deadline, account, approved):
    messages = _messages(process.stdout, deadline)

    def request(sequence, method, **params):
        message = {"method": method}
        if params:
            message["params"] = params
        if sequence:
            message["id"] = sequence
        _check(approved, deadline)
        process.stdin.write(json.dumps(message).encode() + b"\n")
        if not sequence:
            return
        for response in messages:
            if "id" not in response and "method" in response:
                if sequence > 2 and response["method"] == "account/updated":
                    # Do not join observations across a change in login.
                    raise _Discard
                continue
            if (
                type(response.get("id")) is not int
                or response["id"] != sequence
                or "method" in response
            ):
                raise ValueError
            if "error" in response or not isinstance(response.get("result"), dict):
                raise ValueError
            return response["result"]
        raise EOFError

    try:
        request(1, "initialize", clientInfo={"name": "uif_capacity", "version": "1"})
        request(None, "initialized")
        identity = request(2, "account/read", refreshToken=False)
        login = identity.get("account")
        if "account" in identity and login is None:
            account.update(state="unauthenticated", authenticated=False)
            return []
        if (
            not isinstance(login, dict)
            or login.get("type") != "chatgpt"
            or identity.get("requiresOpenaiAuth") is not True
        ):
            return []
        account.update(state="ineligible", configured=True)
        limits = request(3, "account/rateLimits/read")
        if not isinstance(limits.get("rateLimits"), dict):
            return []
        account["authenticated"] = True
        account["quotas"] = _quotas(limits)
        allowed = limits.get("ordinaryUsageAllowed")
        if type(allowed) is bool:
            account["ordinary_usage_allowed"] = allowed
        catalog = request(
            4, "model/list", modelProvider="openai", includeHidden=False, limit=_MODELS
        )
        return list(_models(catalog))
    finally:
        messages.close()


def _lookup(deadline, account, approved):
    # Never pass service credentials, the project directory or any prompt.
    env = {key: os.environ[key] for key in ("HOME", "CODEX_HOME") if key in os.environ}
    _check(approved, deadline)
    process = subprocess.Popen(
        _COMMAND,
        cwd="/",
        env={**env, "PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
        start_new_session=True,
    )
    try:
        return _read(process, deadline, account, approved)
    except _Discard:
        # A cleanup failure must not expose a superseded partial observation.
        account.clear()
        raise
    finally:
        process.stdin.close()
        process.stdout.close()
        try:
            process.wait(timeout=0.12)
        except subprocess.TimeoutExpired:
            # The installed CLI can be a launcher with a native child.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=0.16)


class CodexChat:
    """Cache a bounded account snapshot from the installed ChatGPT client.

    A metadata grant never permits model turns. Separately approved
    included-capacity inference lives in ops_codex_included.
    """

    def __init__(
        self, *, enabled: bool = False, approved: Callable[[], bool] | None = None
    ):
        """An optional nonblocking local grant check must explicitly return True."""
        self._approved = approved
        self._enabled = enabled is True
        self._lock = threading.Lock()
        self._snapshot = (0.0, [])

    def discover(self, project: str) -> tuple[Route, ...]:
        if not self._enabled or not project or not self._lock.acquire(blocking=False):
            return ()
        try:
            start = time.monotonic()
            if start < self._snapshot[0]:
                return ()
            common = {
                "name": "Codex/ChatGPT",
                "account_label": "codex_local",
                "eligible": False,
                "observed_at": datetime.now(UTC).isoformat(),
            }
            account = {**common, "state": "unknown"}
            try:
                models = _lookup(start + _BUDGET, account, self._approved)
            except _Discard:
                self._snapshot = (start + _TTL, [])
                return ()
            except (
                OSError,
                EOFError,
                ValueError,
                RecursionError,
                subprocess.SubprocessError,
            ):
                models = []
            rows = [account] if account else []
            rows.extend({**common, "state": "ineligible", **model} for model in models)
            self._snapshot = (start + _TTL, rows)
            return ()
        finally:
            self._lock.release()

    def observations(self) -> list[dict]:
        """Never start discovery from a monitoring request or wait for a child."""
        expires, rows = self._snapshot
        return deepcopy(rows) if time.monotonic() < expires else []
