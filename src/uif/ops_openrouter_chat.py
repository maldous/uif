"""On-demand public text routes on the existing, shared OpenRouter Free account."""

import json
import re
import time
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from itertools import islice
from threading import Lock

from .ops_chat import (
    _OUTPUT_TOKENS,
    Admission,
    Prompt,
    Rejected,
    Route,
    _label,
    _UnexpectedBilling,
    _zero_cost,
    openrouter_free_route,
)
from .worker import (
    _ACCOUNT,
    CapacityError,
    OpenRouter,
    WorkerError,
    _suitable,
    _Unavailable,
    _unique,
    require_authority,
)

_INVENTORY_SECONDS = 2.5
_COMPLETION_SECONDS = 6
_MAX_MODELS = 4
_MODEL = re.compile(r"[\w.-]+/[\w.-]+:free", re.ASCII)
_TAG = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
_INVALID = (LookupError, AttributeError, TypeError, ValueError, RecursionError)


@contextmanager
def _reservation():
    if not _ACCOUNT.acquire(blocking=False):
        raise Rejected("busy")
    try:
        yield
    finally:
        _ACCOUNT.release()


@dataclass(frozen=True)
class _Endpoint:
    model: str
    tag: str
    provider: str
    context: int

    @property
    def identity(self):
        return self.model, self.tag, self.provider


def _distinct(rows, field):
    if not isinstance(rows, list):
        raise Rejected("unknown")
    valid = [r for r in rows if isinstance(r, dict) and _label(r.get(field))]
    counts = Counter(row[field] for row in valid)
    return (row for row in valid if counts[row[field]] == 1)


def _models(client, rows, window):
    allowlist = client._route_allowlist
    approved_models = None if allowlist is None else {model for model, _ in allowlist}
    for row in _distinct(rows, "id"):
        model = row["id"]
        architecture = row.get("architecture")
        if not isinstance(architecture, dict):
            continue
        outputs = architecture.get("output_modalities")
        inputs = architecture.get("input_modalities")
        if (
            _MODEL.fullmatch(model)
            and (approved_models is None or model in approved_models)
            and not {".", ".."}.intersection(model.removesuffix(":free").split("/"))
            and model not in client.deferred
            and model.removesuffix(":free") not in client.deferred
            and row.get("canonical_slug") not in client.deferred
            and isinstance(outputs, list)
            and "text" in outputs
            and isinstance(inputs, list)
            and "text" in inputs
            and _suitable(row, window)
        ):
            yield row


def _endpoints(client, model, data, window):
    name = model["id"]
    if data["id"] != name:
        raise Rejected("ineligible")
    rows = data["endpoints"]
    endpoints = _distinct(rows, "tag")
    tags = (
        None if client._route_allowlist is None
        else [row.get("tag") for row in rows if isinstance(row, dict)]
    )
    for row in endpoints:
        tag = row["tag"]
        provider = row.get("provider_name")
        prompt_limit = row.get("max_prompt_tokens")
        output_limit = row.get("max_completion_tokens")
        uptime = row.get("uptime_last_5m")
        if (
            type(row.get("status")) is int
            and row["status"] == 0
            and (
                uptime is None
                or type(uptime) in (int, float, Decimal)
                and 0 < uptime <= 100
            )
            and _TAG.fullmatch(tag)
            and not {".", ".."}.intersection(tag.split("/"))
            and (tags is None or client.approved_endpoint(name, tag, tags))
            and _label(provider)
            and row.get("model_id", name) in (name, name.removesuffix(":free"))
            and _suitable(row, window)
            and (
                output_limit is None
                or type(output_limit) is int
                and output_limit >= _OUTPUT_TOKENS
            )
            and (
                prompt_limit is None
                or type(prompt_limit) is int
                and prompt_limit >= window - _OUTPUT_TOKENS
            )
            and client.cooldown.get((name, tag), 0) <= time.monotonic()
        ):
            yield _Endpoint(
                name, tag, provider, min(model["context_length"], row["context_length"])
            )


class _Read(OpenRouter):
    """Per-lock operation. Keep the stock budget checks without its 90s delivery timeout."""

    def __init__(self, client, floor, approved, *, selected=None, window=0):
        self.client = client
        self.floor = floor
        self.approved = approved
        self.selected = selected
        self.window = window
        self.started = time.monotonic()
        self.remaining = None
        self.verified_remaining = None

    def _request(self, path, payload=None):
        # No external URL, redirects, proxies, probes, retries or additional credential source.
        sending = payload is not None
        deadline = self.started + (
            _COMPLETION_SECONDS if sending else _INVENTORY_SECONDS
        )
        if time.monotonic() >= deadline or self.client.account != OpenRouter.account:
            raise Rejected("unknown")
        if sending and self.client._route_allowlist is not None:
            try:
                payload = self.client.restrict_chat(payload)
                self.client._require_approved_payload(path, payload)
            except CapacityError:
                raise Rejected("ineligible") from None
        body = json.dumps(payload).encode() if sending else None
        headers = {
            "Authorization": "Bearer " + self.client._key,
            "Content-Type": "application/json",
        }
        # The owner's local grant and idle check may change even between
        # the final quota response and a POST. Fail closed before sending.
        try:
            approved = self.approved()
            require_authority()
        except Exception:  # noqa: BLE001 - owner checks must fail closed.
            raise Rejected("disabled") from None
        if approved is not True:
            raise Rejected("disabled")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise Rejected("unknown")
        timeout = 4.5 if sending else 1.5
        conn = HTTPSConnection("openrouter.ai", timeout=min(remaining, timeout))
        try:
            if sending and self.client.billing_hold_active():
                raise Rejected("disabled")
            conn.request("POST" if sending else "GET", "/api/v1/" + path, body, headers)
            response = conn.getresponse()
            if response.status in (401, 403):
                raise Rejected("unauthenticated")
            if response.status == 402:
                raise Rejected("ineligible")
            if response.status == 429:
                raise Rejected("throttled")
            if response.status != 200:
                raise _Unavailable("unavailable")
            limit = 131072 if sending else 8388608
            raw = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _Unavailable("deadline exceeded")
                if conn.sock is not None:
                    conn.sock.settimeout(min(remaining, timeout))
                chunk = response.read1(min(65536, limit + 1 - len(raw)))
                if not chunk:
                    if response.length:
                        raise _Unavailable("truncated response")
                    break
                raw.extend(chunk)
                if len(raw) > limit:
                    raise _Unavailable("oversized")
            result = json.loads(raw, parse_float=Decimal, object_pairs_hook=_unique)
            if not isinstance(result, dict) or time.monotonic() >= deadline:
                raise _Unavailable("unverified response")
            usage = result.get("usage")
            if sending and isinstance(usage, dict) and (
                not _zero_cost(usage.get("cost")) or usage.get("is_byok") is not False
            ):
                self.client.report_billing_hold()
                raise _UnexpectedBilling()
            if path == "key":
                self.remaining = result["data"]["free_model_daily_requests"][
                    "remaining"
                ]
            return result
        except (OSError, HTTPException, ValueError, RecursionError):
            raise _Unavailable("transport or decoding failed") from None
        finally:
            conn.close()

    def inventory(self, window, selected=None):
        rows = self._request("models/user")["data"]
        models = _models(self.client, rows, window)
        matches = []
        incomplete = False
        for model in models if selected else islice(models, _MAX_MODELS):
            name = model["id"]
            if selected and name != selected.model:
                continue
            try:
                data = self._request(f"models/{name}/endpoints")["data"]
            except (_Unavailable, *_INVALID):
                if selected:
                    raise
                incomplete = True
                continue
            for endpoint in _endpoints(self.client, model, data, window):
                if selected is None or endpoint.identity == selected.identity:
                    matches.append(endpoint)
                    if selected or len(matches) == 2:
                        return matches
            if selected:
                break
        if not matches and (
            incomplete or not selected and next(models, None) is not None
        ):
            raise Rejected("unknown")
        return matches

    def _allowance(self):
        try:
            # The stock completion route holds _ACCOUNT across revalidation
            # and its single POST. Refresh before the final account read.
            if self.selected:
                matches = self.inventory(self.window, self.selected)
                if not matches:
                    raise Rejected("ineligible")
                self.selected = matches[0]
            remaining = super()._allowance()
        except CapacityError as exc:
            if str(exc) == "provider credential expired":
                raise Rejected("unauthenticated") from None
            if (
                str(exc) == "shared free quota unavailable"
                and type(self.remaining) is int
                and self.remaining == 0
            ):
                raise Rejected("exhausted") from None
            raise Rejected("ineligible") from None
        except (_Unavailable, *_INVALID):
            raise Rejected("unknown") from None
        self.verified_remaining = remaining
        if remaining <= self.floor:
            raise Rejected("ineligible")
        return remaining


def _public(prompt):
    return (
        isinstance(prompt, Prompt)
        and type(prompt.max_tokens) is int
        and 0 < prompt.max_tokens <= _OUTPUT_TOKENS
        and bool(prompt.sources)
        and all(source.visibility == "public" for source in prompt.sources)
    )


class OpenRouterChat:
    """Discovery is explicit. The owner separately admits the question and reserves idle capacity."""

    def __init__(
        self,
        client: OpenRouter,
        *,
        floor: int = 1,
        approved: Callable[[], bool] = lambda: True,
    ):
        if not isinstance(client, OpenRouter) or client.account != OpenRouter.account:
            raise ValueError("Expected the enrolled OpenRouter Free account")
        if type(floor) is not int or floor < 1:
            raise ValueError("A delivery request reserve is required")
        if not callable(approved):
            raise TypeError("Expected an interactive approval check")
        self._approved = lambda: not client.billing_hold_active() and approved()
        self._client = client
        self._floor = floor
        self._lock = Lock()
        self._observations = []

    def _observe(self, state, endpoints=(), remaining=None):
        stamp = datetime.now(UTC).isoformat()
        row = {
            "name": "OpenRouter",
            "state": state,
            "observed_at": stamp,
            "configured": True,
            "account_label": OpenRouter.account,
        }
        if type(remaining) is int and remaining >= 0:
            row.update(requests_remaining=remaining)
        if state in ("eligible", "available"):
            row.update(
                eligible=True, authenticated=True, reachable=True, supported=True
            )
            if state == "available":
                row.update(available=True, cost=0)
        elif state == "unauthenticated":
            row.update(authenticated=False)
        elif state in ("exhausted", "ineligible"):
            row.update(eligible=False)
        with self._lock:
            if state != "disabled" and self._client.billing_hold_active():
                return
            self._observations = [
                dict(row, model=endpoint.model, context_window=endpoint.context)
                for endpoint in endpoints
            ] or [row]

    def observations(self) -> list[dict]:
        if self._client.billing_hold_active():
            self._observe("disabled")
        with self._lock:
            return [row.copy() for row in self._observations]

    def _inspect(self, window, selected=None):
        if self._client.billing_hold_active():
            raise Rejected("disabled")
        with _reservation():
            read = _Read(self._client, self._floor, self._approved)
            try:
                remaining = read._allowance()
                endpoints = read.inventory(window, selected)
                self._observe(
                    "eligible" if endpoints else "ineligible", endpoints, remaining
                )
                return endpoints
            except Rejected as error:
                self._observe(
                    error.state,
                    remaining=0
                    if error.state == "exhausted"
                    else read.verified_remaining,
                )
                raise
            except (_Unavailable, WorkerError, *_INVALID):
                self._observe("unknown")
                raise Rejected("unknown") from None

    def discover(self, project: str) -> tuple[Route, ...]:
        if not _label(project):
            raise ValueError("Invalid project")
        try:
            return tuple(
                self._route(project, endpoint) for endpoint in self._inspect(4096)
            )
        except Rejected as error:
            if error.state == "busy":
                self._observe("unknown")
            return ()

    def _route(self, project, endpoint):
        binding = json.dumps((project, *endpoint.identity)).encode()
        key = "free-" + sha256(binding).hexdigest()[:24]
        projects = frozenset({project})

        def approve(actor, scope, prompt):
            return _label(actor) and scope == project and _public(prompt)

        def verify(window):
            if type(window) is not int or window <= 0:
                return Admission("ineligible")
            matches = self._inspect(window, endpoint)
            if not matches:
                return Admission("ineligible")
            return Admission(
                "available", True, matches[0].context, frozenset({"text", "max_tokens"})
            )

        def complete(prompt):
            if not _public(prompt):
                raise Rejected("ineligible")
            read = _Read(
                self._client,
                self._floor,
                self._approved,
                selected=endpoint,
                window=prompt.required_context(),
            )
            route = openrouter_free_route(
                read,
                key=key,
                model=endpoint.model,
                endpoint=endpoint.tag,
                reported_provider=endpoint.provider,
                projects=projects,
                approve=approve,
            )
            try:
                answer = route.complete(prompt)
            except Rejected as error:
                if error.state != "busy":
                    self._observe(
                        error.state,
                        remaining=0
                        if error.state == "exhausted"
                        else read.verified_remaining,
                    )
                raise
            except _UnexpectedBilling:
                self._observe("disabled")
                raise
            except Exception:
                self._observe("unknown")
                raise
            self._observe("available", [read.selected])
            return answer

        return Route(
            key,
            "OpenRouter",
            endpoint.model,
            OpenRouter.account,
            projects,
            approve,
            verify,
            complete,
        )
