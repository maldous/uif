"""Mount the ordinary guarded review Pool in its serving UIF Core process."""

import asyncio
from contextlib import asynccontextmanager, ExitStack
from dataclasses import replace
from functools import wraps
import logging
import os
from pathlib import Path
from subprocess import SubprocessError

from .effect_authority import pinned_sha
from .handoff_store import Hold, require
from .provider_discovery import NormalProviderDiscovery
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.ordinary_pool_review_transport import bind_current_native_pool_review_ingress
from .stokowski_cloudflare.ordinary_role_listener import open_enrolled_listener
from .stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from .stokowski_native_guarded_review import bind_foo_core_review_port
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner
from .stokowski_trial_core_binding import installed_core_main_pid


logger = logging.getLogger(__name__)
_PAIRED = Path("/run/uif-1348-7cf1f8ae")
_HISTORICAL = Path("/run/uif-1353-review-recovery")


class _ReviewPoolListener:
    def __init__(self, endpoint, handler, close_fences):
        self.endpoint, self.handler, self.close_fences = endpoint, handler, close_fences
        self.task = None

    def serving(self):
        return self.task is not None and not self.task.done()

    def stopped(self, task):
        self.close_fences()
        if not task.cancelled() and task.exception() is not None:
            logger.warning("Ordinary native review listener stopped (%s)", type(task.exception()).__name__)

    async def accept(self, listener):
        loop = asyncio.get_running_loop()
        while True:
            connection, _ = await loop.sock_accept(listener)
            with connection:
                try:
                    await self.handler(connection)
                except (Hold, OSError, ValueError):
                    # No reply acknowledges an unknown outcome. The guard
                    # can observe only that original on its next connection.
                    continue

    @asynccontextmanager
    async def mount(self):
        with ExitStack() as stack:
            try:
                require(await asyncio.to_thread(installed_core_main_pid) == os.getpid(),
                        "ordinary_core_review_listener_process")
                listener = stack.enter_context(open_enrolled_listener(
                    endpoint=self.endpoint, group_id=1000, approved_peer_uid=879,
                ))
                listener.setblocking(False)
            except (OSError, ValueError, SubprocessError) as exc:
                logger.warning("Ordinary native review listener unavailable (%s)", type(exc).__name__)
                # Other qualified routes keep the existing UIF poll.
                yield
                return
            self.task = asyncio.create_task(self.accept(listener))
            self.task.add_done_callback(self.stopped)
            try:
                yield
            finally:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
                self.task = None


def bind_foo_core_review_site(base, *, config, stock, projects, route, release_sha256, pool_endpoint,
                             enable_retirement=False):
    """Return the site file's install_model_runner(orchestrator, publication).

    The authenticated release provides its current Native-owned endpoint and
    registered reader. This constructor neither creates a listener directory
    nor borrows an endpoint from the historical role assemblies.
    """
    require(type(base) is MixedRoutingRelease and base.guarded_review is None
            and type(base.observe_owner) is OrdinaryRouteOwner and base.observe_owner.repository == "maldous/uif"
            and type(base.discovery) is NormalProviderDiscovery
            and type(route) is ProviderRoute and route in base.observe_owner.routes
            and (route.workspace_id, route.project_id, route.repository) ==
                (base.observe_owner.workspace_id, base.observe_owner.project_id, "maldous/uif")
            and type(pool_endpoint) is OwnerEndpoint and pool_endpoint.uid == 1000
            and pool_endpoint.path.parent != Path("/run") and pool_endpoint.path.is_relative_to("/run")
            and pool_endpoint.path.name == "review-pool.sock"
            and not any(pool_endpoint.path.is_relative_to(root) for root in (_PAIRED, _HISTORICAL)),
            "ordinary_core_review_site")
    release = pinned_sha(release_sha256)
    discovery = base.discovery
    adapters = [adapter for adapter in discovery.adapters if adapter.route == route]
    require(len(adapters) == 1, "ordinary_core_review_site_enrollment")
    reader = adapters[0]
    require(type(enable_retirement) is bool, "ordinary_core_review_retirement")
    retirement = {"enable_retirement": True} if enable_retirement else {}
    port = bind_foo_core_review_port(config=config, stock=stock, projects=projects, route=route, **retirement)
    handler = bind_current_native_pool_review_ingress(
        release_sha256=release, profile_sha256=port.profile_sha256, core_owner=port.core_pool_owner,
        core_route=port.route, **retirement,
    )
    listener = _ReviewPoolListener(pool_endpoint, handler, port.core_pool_owner.close_core_review_fences)

    async def read():
        return await reader.read() if listener.serving() else None

    def project(evidence, request):
        return reader.project(evidence, request) if listener.serving() else None

    bound = replace(reader, read=read, project=project)
    discovery = NormalProviderDiscovery(
        tuple(bound if adapter is reader else adapter for adapter in discovery.adapters),
        clock=discovery.clock, interval=discovery.interval, timeout=discovery.timeout,
        diagnostics=discovery.diagnostics,
    )
    install_routes = bind_mixed_routing(replace(base, discovery=discovery, guarded_review=port))

    def install_model_runner(orchestrator, publication):
        owner_cls = orchestrator.Orchestrator
        require(not getattr(owner_cls.start, "_uif_ordinary_review_listener", False),
                "ordinary_core_review_site_already_installed")
        install_routes(orchestrator, publication)
        original_start = owner_cls.start

        @wraps(original_start)
        async def start(owner):
            if owner.project_name != "UIF":
                return await original_start(owner)
            async with listener.mount():
                return await original_start(owner)

        start._uif_ordinary_review_listener = True
        owner_cls.start = start

    return install_model_runner
