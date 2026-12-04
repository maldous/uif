"""Read local readiness for the scoped Foo trial without invoking any sender."""

import asyncio
from dataclasses import replace
import os
import stat
import subprocess

from .provider_discovery import NormalProviderDiscovery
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
            ("/usr/bin/systemctl", "is-active", "--quiet", "uif1374-qwen-reviewer.service"),
            env={"PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def bind_trial_discovery(release, credential_available):
    """Add Foo readiness reads to the existing authenticated evidence adapters.

    The credential callback supplies only a redacted, same-key availability bit.
    Local readiness narrows eligibility. It cannot supply quota, identity, or
    original-operation evidence in place of an enrolled upstream reader.
    """
    if not callable(credential_available):
        raise ValueError("Trial discovery needs the protected credential metadata reader")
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
            and await credential_available() is True
        )

    def wrap(adapter, role):
        async def read():
            if role == "author":
                ready = await author_ready()
            elif role == "review":
                ready = await asyncio.to_thread(_reviewer_active, release.ports.reviewer.sender)
            else:
                ready = await asyncio.to_thread(_valid_binding, release.github)
            if not ready:
                return None
            return await adapter.read()
        return replace(adapter, read=read)

    if set(routes) - {adapter.route for adapter in existing.adapters}:
        raise ValueError("Trial discovery is missing enrolled author, reviewer or publisher evidence")
    return NormalProviderDiscovery(
        tuple(wrap(adapter, routes[adapter.route]) if adapter.route in routes else adapter
              for adapter in existing.adapters),
        clock=existing.clock, interval=existing.interval, timeout=existing.timeout,
        diagnostics=existing.diagnostics,
    )
