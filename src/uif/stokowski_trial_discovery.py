"""Read local readiness for the scoped Foo trial without invoking any sender."""

import asyncio
from dataclasses import replace
import os
import stat
import subprocess
import time

from .provider_discovery import Adapter, NormalProviderDiscovery
from .stokowski_github_publisher_runtime import _valid_binding


def _protected_path(path, owner, predicate):
    try:
        info = path.lstat()
    except OSError:
        return False
    return info.st_uid == owner and not info.st_mode & 0o002 and predicate(info.st_mode)


def _reviewer_active(sender):
    if (sender.host, sender.port, sender.role) != ("127.0.0.1", 18969, "review"):
        return False
    try:
        result = subprocess.run(
            ("/usr/bin/systemctl", "show", "uif1374-qwen-reviewer.service",
             "-p", "ActiveState", "-p", "ActiveEnterTimestampMonotonic", "-p", "RuntimeMaxUSec"),
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, check=True, timeout=3,
        )
        status = dict(line.split("=", 1) for line in result.stdout.splitlines())
        if status["ActiveState"] != "active" or status["RuntimeMaxUSec"] != "5min":
            return False
        entered = int(status["ActiveEnterTimestampMonotonic"]) / 1_000_000
        age = time.monotonic() - entered
        # Leave enough life for a cached readiness observation and the whole send.
        return entered > 0 and 0 <= age < 300 - 60 - sender.timeout_seconds
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        return False


def _unobserved_adapter(route):
    async def read():
        return None

    def project(evidence, request):
        return None

    def capabilities(evidence, request):
        return frozenset()

    def describe(evidence, *, now):
        return None, "enrolled-evidence-unavailable", None, None

    return Adapter(route, read, project, capabilities, describe)


def bind_trial_discovery(release, credential_available, *, account_checks_mount=False):
    """Add Foo readiness reads to the existing authenticated evidence adapters.

    The credential callback supplies only a redacted, same-key availability bit.
    Local readiness narrows eligibility. It cannot supply quota, identity, or
    original-operation evidence in place of an enrolled upstream reader.
    """
    if credential_available is not None and not callable(credential_available):
        raise ValueError("Invalid protected credential metadata reader")
    existing = release.discovery
    endpoint = release.author_endpoint
    routes = {
        release.ports.author.route: "author",
        release.ports.reviewer.route: "review",
        release.ports.publisher.route: "publish",
    }

    async def author_ready():
        return (
            os.geteuid() == endpoint.client_uid
            and _protected_path(endpoint.path, endpoint.owner_uid, stat.S_ISSOCK)
            and (account_checks_mount
                 or credential_available is not None and await credential_available() is True)
        )

    def wrap(adapter, role):
        async def read():
            if role == "author":
                ready = await author_ready()
            elif role == "review":
                from .stokowski_hosted_readonly import HostedReadOnlySender
                sender = release.ports.reviewer.sender
                ready = type(sender) is HostedReadOnlySender or await asyncio.to_thread(_reviewer_active, sender)
            else:
                ready = await asyncio.to_thread(_valid_binding, release.github)
            if not ready:
                return None
            return await adapter.read()
        return replace(adapter, read=read)

    enrolled = {adapter.route.route_id: adapter for adapter in existing.adapters}
    for route in routes:
        adapter = enrolled.get(route.route_id)
        if adapter is not None and adapter.route != route:
            raise ValueError("Trial discovery route identity differs from enrolled evidence")
        enrolled[route.route_id] = wrap(
            adapter if adapter is not None else _unobserved_adapter(route), routes[route],
        )
    return NormalProviderDiscovery(
        tuple(enrolled.values()),
        clock=existing.clock, interval=existing.interval, timeout=existing.timeout,
        diagnostics=existing.diagnostics,
    )


def bind_openrouter_trial_evidence(release):
    """Use the current protected readback for author selection and admission."""
    from datetime import datetime, timedelta, timezone

    from .handoff_store import digest
    from .opencode_admission import FreeEvidence
    from .provider_pool import RouteAvailability
    from .stokowski_trial_author_transport import bind_trial_account_client
    from .stokowski_trial_openrouter_readback import eligible, KEY_SHA256, MODEL

    author = release.ports.author
    route = author.route
    if route.model != MODEL or release.opencode.credential_sha256 != KEY_SHA256:
        raise ValueError("Protected account reader differs from the enrolled trial route")
    read_account = bind_trial_account_client(release.author_endpoint)
    current = None

    async def read():
        nonlocal current
        current = await read_account()
        return current

    def project(row, request):
        if not eligible(row, author.clock().timestamp()):
            return None
        observed = row["observed_at"]
        return RouteAvailability(route, request, "available", observed, observed + 90,
                                 digest(row), True, True, True)

    async def evidence_for(availability):
        if (
            availability.route != route or not eligible(current, author.clock().timestamp())
            or availability.receipt_sha256 != digest(current)
        ):
            return None
        observed = datetime.fromtimestamp(current["observed_at"], timezone.utc)
        return FreeEvidence(author.admission_route, observed, observed + timedelta(seconds=90),
                            True, True)

    existing = release.discovery
    old = next((adapter for adapter in existing.adapters if adapter.route.route_id == route.route_id), None)
    if old is not None and old.route != route:
        raise ValueError("Protected account reader differs from enrolled route identity")
    adapters = tuple(adapter for adapter in existing.adapters if adapter is not old)
    discovery = NormalProviderDiscovery(
        (*adapters, Adapter(route, read, project)), clock=existing.clock,
        interval=max(existing.interval, 24), timeout=23, diagnostics=existing.diagnostics,
    )
    ports = replace(release.ports, author=replace(author, evidence_for=evidence_for))
    return replace(release, discovery=discovery, ports=ports)
