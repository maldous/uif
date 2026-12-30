"""Owner-enabled, bounded Operations inference in the existing coordinator."""

import json
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from threading import Lock

from .engine import private, require
from .ops_chat import Chat, Rejected
from .worker import OpenRouter, _unique


# Bound by the browser transport for the lifetime of a single authenticated
# turn. AnyIO copies the context into the request worker.
browser_active = ContextVar("operations_browser_active", default=None)


class Availability:
    """Only authorised turns refresh the inventory. Monitoring reads cached facts."""

    def __init__(self, core, adapters, approved):
        self.core = core
        self.adapters = tuple(adapters)
        self.approved = approved
        self._lock = Lock()
        self._next = 0.0

    def observations(self):
        rows = []
        for adapter in self.adapters:
            try:
                rows.extend(adapter.observations()[:32])
            except Exception:  # A missing observation cannot take down status.
                continue
        return rows

    def admissible(self):
        try:
            active = browser_active.get()
            if (active is None or active() is True) and self.approved():
                status = self.core.status()
                return status["active"] == 0 and status["state"] == "current"
        except Exception:
            pass
        return False

    def discover(self, project):
        if project != self.core.project["id"] or not self.admissible():
            return ()
        with self._lock:
            now = time.monotonic()
            if self._next > now:
                raise Rejected("busy")
            self._next = now + 5
        candidates = []
        for adapter in self.adapters:
            if not self.admissible():
                return ()
            try:
                for route in adapter.discover(project):
                    if project in route.projects and not route.private_evidence:
                        candidates.append(route)
            except Exception:
                # Discovery has no submitted inference to repeat.
                continue
        if not self.admissible():
            return ()
        if not candidates:
            # Only explicitly enabled inference accounts explain a rejection.
            for row in self.observations():
                if (
                    row.get("name") == "OpenRouter"
                    or row.get("account_label") == "codex_included"
                ) and row.get("state") in {
                    "throttled",
                    "exhausted",
                    "disabled",
                    "unauthenticated",
                    "ineligible",
                }:
                    raise Rejected(row["state"])
        return tuple(candidates)

    @contextmanager
    def reserve(self, account):
        # The OpenRouter adapter holds the same process-wide account lock as
        # worker.py and rechecks spend and quota immediately before the call.
        yield account == OpenRouter.account and self.admissible()


def _grant(path, revision):
    private(path.parent)
    private(path)
    require(
        path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size <= 2048
    )
    grant = json.loads(path.read_bytes(), object_pairs_hook=_unique)
    require(
        set(grant) - {"codex_models"}
        == {
            "release",
            "expires",
            "openrouter_free",
            "codex_metadata",
            "reserve_requests",
        }
    )
    if "codex_models" in grant:
        from .ops_codex_included import valid_models

        require(grant["codex_metadata"] is True and valid_models(grant["codex_models"]))
    require(grant["release"] == revision)
    require(
        type(grant["openrouter_free"]) is bool and type(grant["codex_metadata"]) is bool
    )
    require(
        type(grant["reserve_requests"]) is int
        and 1 <= grant["reserve_requests"] <= 10000
    )
    require(datetime.fromisoformat(grant["expires"]) > datetime.now(UTC))
    return grant


def configure(core, root, stop):
    """A missing, stale or malformed grant leaves the local guide usable."""
    if getattr(core, "standby", False) is True:
        return False
    path = root / "operations-chat.json"
    try:
        grant = _grant(path, core.revision)

        # Both adapters check immediately before each external request.
        def still_allowed():
            return pool.admissible()

        def signed_in():
            return browser_active.get() is not None and still_allowed()

        adapters = []
        if "codex_models" in grant:
            from .ops_codex_included import CodexIncluded

            adapters.append(
                CodexIncluded(models=grant["codex_models"], approved=signed_in)
            )
        if grant["openrouter_free"]:
            from .ops_openrouter_chat import OpenRouterChat
            from .service import CONFIG, openrouter, read

            require(root == CONFIG)
            delivery = root / "delivery.json"
            settings = json.loads(read(delivery), object_pairs_hook=_unique)
            require(settings["hosted_public_scope"] is True)
            deferred = settings["deferred"]
            require(type(deferred) is list and all(type(x) is str for x in deferred))
            route_policy = (
                {"route_allowlist": settings["inference_routes"]}
                if "inference_routes" in settings else {}
            )
            client = openrouter(lambda _: None, deferred=deferred, **route_policy)
            adapters.append(
                OpenRouterChat(
                    client, floor=grant["reserve_requests"], approved=still_allowed
                )
            )
        if grant["codex_metadata"] and "codex_models" not in grant:
            from .ops_codex_chat import CodexChat

            adapters.append(CodexChat(enabled=True, approved=still_allowed))
        if not adapters:
            return False

        def approved():
            if stop.is_set() or _grant(path, core.revision) != grant:
                return False
            if grant["openrouter_free"]:
                current = json.loads(read(delivery), object_pairs_hook=_unique)
                if (
                    current.get("hosted_public_scope") is not True
                    or current.get("deferred") != deferred
                    or ("inference_routes" in current) != bool(route_policy)
                    or current.get("inference_routes") != route_policy.get("route_allowlist")
                ):
                    return False
            return True

        pool = Availability(core, adapters, approved)
        chat = Chat(discover=pool.discover, reserve=pool.reserve, max_concurrent=1)
    except Exception:
        return False
    core.availability = pool
    core.chat = chat
    return True
