"""Join the existing private Codex writer and the enrolled Foo Author runtime."""

from dataclasses import dataclass
from typing import Callable

from .provider_discovery import Adapter
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.stock_codex import StockCodexBinding
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
from .stokowski_foo_author_runtime import build_enrolled_foo_author_ports
from .stokowski_foo_writer_site import prepare_foo_writer_release
from .stokowski_stock_thread_tools import StockThreadToolPolicy


@dataclass(frozen=True)
class FooStockAuthorSender:
    """Reviewable shape for the private writer owner's existing inputs.

    The selected site's protected source must provide these inputs. This
    module does not derive a credential epoch, tool policy, account allowance
    or writer grant from a running PID or a bare workspace.
    """

    release: str
    route: ProviderRoute
    stock: StockCodexBinding
    owner_pid: Callable
    credential_epoch: Callable
    verify_enrolled_policy: Callable
    limit_id: str
    max_turn_seconds: int
    author_adapter: Adapter
    read_author_grant: Callable
    thread_tool_policy: StockThreadToolPolicy
    helper_search_path: str | None = None


def stock_author_release_ports(sender):
    """Return the existing stock roster finalizer and exact terminal route reader."""
    if (type(sender) is not FooStockAuthorSender or type(sender.route) is not ProviderRoute
            or (sender.route.provider, sender.route.client, sender.route.repository, sender.route.roles)
            != ("codex", "codex", "maldous/uif", frozenset({"author"}))
            or type(sender.stock) is not StockCodexBinding
            or type(sender.author_adapter) is not Adapter or sender.author_adapter.route != sender.route
            or type(sender.thread_tool_policy) is not StockThreadToolPolicy
            or not all(callable(fn) for fn in (sender.owner_pid, sender.credential_epoch,
                       sender.verify_enrolled_policy, sender.read_author_grant))):
        raise ValueError("Expected the protected private Foo Codex Author sender")

    def prepare(base, publication):
        return prepare_foo_writer_release(
            base, release=sender.release, route=sender.route, stock=sender.stock,
            owner_pid=sender.owner_pid, credential_epoch=sender.credential_epoch,
            verify_enrolled_policy=sender.verify_enrolled_policy, limit_id=sender.limit_id,
            max_turn_seconds=sender.max_turn_seconds, author_adapter=sender.author_adapter,
            read_author_grant=sender.read_author_grant, thread_tool_policy=sender.thread_tool_policy,
            helper_search_path=sender.helper_search_path,
        )(publication)

    def resolve(admission, receipt):
        route = sender.route
        if (type(receipt) is not dict
                or tuple(receipt.get(k) for k in ("route_id", "client", "model", "role"))
                != (route.route_id, route.client, route.model, "author")
                or (admission.assignment.scope.key.workspace_id, admission.assignment.scope.key.project_id)
                != (route.workspace_id, route.project_id)):
            return None
        return route

    return prepare, resolve


def stock_author_roster_ports(sender, *, enrollment):
    """Adapt an independently enrolled stock sender to the shared Author site."""
    prepare, resolve = stock_author_release_ports(sender)
    if (type(enrollment) is not ProviderEnrollment
            or enrollment.roles != frozenset({"author"})
            or not enrollment.permits(sender.route)):
        raise ValueError("Stock Author sender differs from the protected enrollment")
    return FooAuthorSenderPorts(enrollment, prepare, resolve)


def build_enrolled_foo_stock_author_ports(*, composition, installation_sha256, release_sha256,
                                          read_control_decision, observe_workspace, sender):
    """Bind the stock sender without changing the base Assess release."""
    prepare, resolve = stock_author_release_ports(sender)
    return build_enrolled_foo_author_ports(
        composition=composition, installation_sha256=installation_sha256,
        release_sha256=release_sha256, read_control_decision=read_control_decision,
        observe_workspace=observe_workspace, resolve_terminal_route=resolve,
        prepare_release=prepare,
    )


import asyncio
from dataclasses import dataclass
from math import isfinite

from .handoff_store import Hold, digest
from .provider_discovery import Adapter
from .provider_pool import RouteAvailability
from .quota_handoff import TOKEN
from .stokowski_cloudflare.stock_codex import _StockRPC
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
from .stokowski_foo_stock_catalogue import _read_pages
from .stokowski_foo_stock_model_feed import (
    FooStockModelObservation, FooStockModelOwner, stock_author_model_roster_ports,
)
from .stokowski_foo_writer_site import prepare_foo_writer_release
from .stokowski_native_stock_author import (
    StockNativeAuthorPort, _account, _binary_matches, _socket_identity, _verify_private_login,
)


@dataclass(frozen=True)
class StockAuthorMetadata:
    route: object
    observed_at: float
    expires_at: float


async def read_private_stock_author_metadata(port, *, clock):
    """Read only same-peer login, included allowance and complete model list."""
    if type(port) is not StockNativeAuthorPort or not callable(clock):
        raise ValueError("Expected the enrolled private stock Author metadata port")
    try:
        async with asyncio.timeout(5):
            stock, route = port.stock, port.route
            async with stock._connect(stock.socket_path, uri="ws://localhost/rpc", proxy=None,
                                      max_size=256 * 1024, close_timeout=1) as connection:
                pid = _socket_identity(connection, port.owner_pid)
                if (port.credential_epoch() != route.credential_epoch_sha256
                        or not await asyncio.to_thread(_binary_matches, pid, route.client_build_sha256)):
                    return None
                rpc = _StockRPC(connection, stock.route.plan_type)
                await rpc.request("initialize", {
                    "clientInfo": {"name": "uif-stock-author-metadata", "version": "1"},
                    "capabilities": {"experimentalApi": True},
                })
                from .handoff_store import wire
                await connection.send(wire({"method": "initialized"}).decode())
                await _verify_private_login(rpc, port)
                await _account(rpc, port, allowance=True)
                models = await _read_pages(rpc)
                await _account(rpc, port, allowance=True)
                await _verify_private_login(rpc, port)
                if (port.credential_epoch() != route.credential_epoch_sha256
                        or _socket_identity(connection, port.owner_pid) != pid or route.model not in models):
                    return None
        now = clock()
        if type(now) not in (int, float) or not isfinite(now) or now < 0:
            return None
        return StockAuthorMetadata(route, now, now + 30)
    except (Hold, OSError, ValueError, TypeError, KeyError, TimeoutError, port.stock._connection_error):
        return None


def build_private_stock_author_sender_ports(*, route, stock, release, owner_pid, credential_epoch,
                                           verify_enrolled_policy, read_author_grant,
                                           read_terminal_route, qualified_capabilities,
                                           thread_tool_policy, limit_id="codex", max_turn_seconds=60,
                                           helper_search_path=None):
    """Join an existing qualified sender to actual per-turn Control custody.

    `qualified_capabilities` is protected enrollment evidence, never derived
    from a model-list response. Missing grant/policy/terminal callbacks fail at
    assembly; their per-turn refusal remains a refusal rather than fallback.
    """
    if (type(route) is not ProviderRoute or type(stock) is not StockCodexBinding
            or (route.provider, route.client, route.repository, route.roles)
            != ("codex", "codex", "maldous/uif", frozenset({"author"}))
            or type(thread_tool_policy) is not StockThreadToolPolicy
            or type(qualified_capabilities) is not frozenset
            or any(type(value) is not str or not TOKEN.fullmatch(value) for value in qualified_capabilities)
            or not all(callable(fn) for fn in (owner_pid, credential_epoch, verify_enrolled_policy,
                                               read_author_grant, read_terminal_route))):
        raise ValueError("Expected enrolled stock Author owner and original readers")
    enrollment = ProviderEnrollment(
        route.provider, route.client, route.client_build_sha256, route.account_sha256,
        route.credential_epoch_sha256, route.workspace_id, route.project_id, route.repository, route.roles,
    )

    def prepare(base, publication):
        port = None
        clock = base.discovery.clock

        async def read():
            return await read_private_stock_author_metadata(port, clock=clock)

        def project(evidence, request):
            now = clock()
            if (type(evidence) is not StockAuthorMetadata or evidence.route != route
                    or not evidence.observed_at <= now < evidence.expires_at):
                return None
            return RouteAvailability(route, request, "available", evidence.observed_at,
                                     evidence.expires_at, digest({"route": route.route_id,
                                     "observed_at": evidence.observed_at}), True, True, True)

        adapter = Adapter(route, read, project, lambda evidence, request:
                          qualified_capabilities if project(evidence, request) is not None else frozenset())
        # Reuse the existing protected socket, isolation, private configuration,
        # thread-policy and per-turn StockAuthorGrant assembly. No runner hooks
        # are installed here; only its port is projected into the existing feed.
        mounted = prepare_foo_writer_release(
            base, release=release, route=route, stock=stock, owner_pid=owner_pid,
            credential_epoch=credential_epoch, verify_enrolled_policy=verify_enrolled_policy,
            limit_id=limit_id, max_turn_seconds=max_turn_seconds, read_author_grant=read_author_grant,
            author_adapter=adapter, thread_tool_policy=thread_tool_policy,
            helper_search_path=helper_search_path,
        )(publication)
        port = mounted.stock_author

        async def qualified():
            evidence = await read()
            return (None if evidence is None else
                    (FooStockModelObservation(port, adapter, evidence, evidence.expires_at),))

        source = FooStockModelOwner(enrollment, qualified, read_terminal_route)
        return stock_author_model_roster_ports(source).prepare_release(base, publication)

    return FooAuthorSenderPorts(enrollment, prepare, read_terminal_route)


# Retain the Author-specific public name while sharing the authenticated
# account/model snapshot with separately enrolled read-only Assess sources.
from .stokowski_foo_stock_catalogue import StockModelCatalogue as StockAuthorModelCatalogue
from .stokowski_foo_stock_catalogue import read_enrolled_stock_model_catalogue


async def read_private_stock_author_catalogue(port, *, clock):
    """Read the private Author's complete same-peer model and included quota set."""
    if type(port) is not StockNativeAuthorPort:
        raise ValueError('Expected the enrolled private stock Author catalogue port')
    return await read_enrolled_stock_model_catalogue(port,clock=clock)
