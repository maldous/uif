"""Read visible stock model identities from the enrolled local App Server.

The catalogue can withdraw a previously qualified sender but cannot construct
a sender or provide included-quota evidence. The protected owner still supplies
the exact role, model ports and their independent observations.
"""

import asyncio
import re
import socket
import struct
from dataclasses import dataclass, replace
from math import isfinite
import time

from .handoff_store import Hold, digest, wire
from .provider_discovery import MetadataAdapter, NormalProviderDiscovery
from .provider_pool import ProviderRoute
from .codex_quota_observation import parse_account_rate_limits
from .stokowski_cloudflare.stock_codex import StockCodexBinding, _StockRPC
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_stock_model_feed import (
    FooStockModelObservation, FooStockModelOwner, stock_assess_model_feed, stock_author_model_roster_ports,
)
from .stokowski_mixed_routing import MixedRoutingRelease
from .stokowski_native_stock_assessment import StockNativeAssessmentPort
from .stokowski_native_stock_author import (
    StockNativeAuthorPort, _account, _binary_matches, _socket_identity, _verify_private_login,
)

_EXACT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_PAGE_SIZE = 32
_MAX_PAGES = 8


async def _read_pages(rpc):
    cursor = None
    cursors, names, seen_ids = set(), set(), set()
    for _ in range(_MAX_PAGES):
        params = {"limit": _PAGE_SIZE, "includeHidden": False}
        if cursor is not None:
            params["cursor"] = cursor
        reply = await rpc.request("model/list", params)
        if (type(reply) is not dict or type(reply.get("data")) is not list
                or len(reply["data"]) > _PAGE_SIZE or "nextCursor" not in reply):
            raise ValueError("Malformed stock model catalogue page")
        for row in reply["data"]:
            if (type(row) is not dict or type(row.get("id")) is not str
                    or type(row.get("model")) is not str or type(row.get("hidden")) is not bool
                    or row["id"] in seen_ids):
                raise ValueError("Malformed or duplicate stock model catalogue row")
            seen_ids.add(row["id"])
            if (not row["hidden"] and row["id"] == row["model"]
                    and _EXACT_NAME.fullmatch(row["id"])):
                names.add(row["id"])
        cursor = reply["nextCursor"]
        if cursor is None:
            return frozenset(names)
        if (type(cursor) is not str or not cursor or len(cursor) > 128
                or cursor in cursors or not reply["data"]):
            raise ValueError("Malformed stock model catalogue cursor")
        cursors.add(cursor)
    raise ValueError("Stock model catalogue exceeded bounded complete refresh")


def _catalogue_peer(connection, port):
    if type(port) is StockNativeAuthorPort:
        return _socket_identity(connection, port.owner_pid)
    # Foo's dedicated Assess port carries a root-sealed UID and verifier.
    # The older built-in port has the existing workstation UID 1000.
    sock = connection.transport.get_extra_info("socket")
    if sock.family != socket.AF_UNIX:
        raise ValueError("Expected the protected local Assess catalogue listener")
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"))
    pid, uid, _gid = struct.unpack("iII", raw)
    if pid <= 0 or uid != getattr(port, "peer_uid", 1000) or port.owner_pid() != pid:
        raise ValueError("Protected Assess catalogue peer differs")
    return pid


async def read_enrolled_stock_catalogue(port):
    """Observe the protected provider's catalogue with no model execution."""
    if (type(port) not in (StockNativeAssessmentPort, StockNativeAuthorPort)
            or type(port.stock) is not StockCodexBinding):
        raise ValueError("Expected the enrolled local stock sender")
    stock, route = port.stock, port.route
    try:
        async with asyncio.timeout(5):
            async with stock._connect(stock.socket_path, uri="ws://localhost/rpc", proxy=None,
                                      max_size=256 * 1024, close_timeout=1) as connection:
                pid = _catalogue_peer(connection, port)
                binary_matches = getattr(port, "binary_matches", _binary_matches)
                if (port.credential_epoch() != route.credential_epoch_sha256
                        or not await asyncio.to_thread(binary_matches, pid, route.client_build_sha256)):
                    return None
                rpc = _StockRPC(connection, stock.route.plan_type)
                await rpc.request("initialize", {
                    "clientInfo": {"name": "uif-stock-model-catalogue", "version": "1"},
                    "capabilities": {"experimentalApi": type(port) is StockNativeAuthorPort},
                })
                await connection.send(wire({"method": "initialized"}).decode())
                if type(port) is StockNativeAuthorPort:
                    await _verify_private_login(rpc, port)
                await _account(rpc, port, allowance=False)
                models = await _read_pages(rpc)
                await _account(rpc, port, allowance=False)
                if type(port) is StockNativeAuthorPort:
                    await _verify_private_login(rpc, port)
                if (port.credential_epoch() != route.credential_epoch_sha256
                        or _catalogue_peer(connection, port) != pid):
                    return None
                return models
    except (Hold, OSError, KeyError, TypeError, ValueError, TimeoutError, stock._connection_error):
        return None


@dataclass(frozen=True)
class StockModelCatalogue:
    """Complete same-peer visible models plus actual included account allowance."""
    route: ProviderRoute
    models: frozenset[str]
    ordinary_usage_allowed: bool
    observed_at: float
    expires_at: float
    peer_pid: int


async def read_enrolled_stock_model_catalogue(port, *, clock):
    """Observe Author or Assess models/allowance without threads, turns or grants.

    A proved account quota hold remains an observation, so the owner can
    withdraw every dependent model immediately instead of caching eligibility.
    Unknown/malformed quota or peer state remains unknown.
    """
    if (type(port) not in (StockNativeAssessmentPort,StockNativeAuthorPort)
            or type(port.stock) is not StockCodexBinding or not callable(clock)):
        raise ValueError('Expected the enrolled stock model account')
    stock,route=port.stock,port.route
    try:
        async with asyncio.timeout(5):
            async with stock._connect(stock.socket_path,uri='ws://localhost/rpc',proxy=None,
                                      max_size=256*1024,close_timeout=1) as connection:
                pid=_catalogue_peer(connection,port)
                binary_matches=getattr(port,'binary_matches',_binary_matches)
                if (port.credential_epoch()!=route.credential_epoch_sha256
                        or not await asyncio.to_thread(binary_matches,pid,route.client_build_sha256)):
                    return None
                rpc=_StockRPC(connection,stock.route.plan_type)
                await rpc.request('initialize',{
                    'clientInfo':{'name':'uif-stock-model-account-set','version':'1'},
                    'capabilities':{'experimentalApi':type(port) is StockNativeAuthorPort}})
                await connection.send(wire({'method':'initialized'}).decode())
                if type(port) is StockNativeAuthorPort:
                    await _verify_private_login(rpc,port)
                async def account_allowance():
                    stock._verify_account(await rpc.request('account/read',{'refreshToken':False}))
                    limits=await rpc.request('account/rateLimits/read',{})
                    account=limits.get('accountId')
                    if type(account) is not str or digest(account)!=route.account_sha256:
                        return None
                    observed=parse_account_rate_limits(wire(limits),account=account,
                        limit_id=port.limit_id,now_epoch_seconds=int(time.time()))
                    stock._verify_account(await rpc.request('account/read',{'refreshToken':False}))
                    return observed
                before=await account_allowance()
                if before is None:
                    return None
                models=await _read_pages(rpc)
                allowance=await account_allowance()
                if allowance is None:
                    return None
                if type(port) is StockNativeAuthorPort:
                    await _verify_private_login(rpc,port)
                if (port.credential_epoch()!=route.credential_epoch_sha256
                        or _catalogue_peer(connection,port)!=pid):
                    return None
        now=clock()
        if type(now) not in (int,float) or not isfinite(now) or now<0:
            return None
        permitted=all(observed.ordinary_usage_allowed is True and observed.spend_control_reached is False
                      and all(window.used_percent<100 for window in observed.windows)
                      for observed in (before,allowance))
        return StockModelCatalogue(route,models,permitted,now,now+30,pid)
    except (Hold,OSError,KeyError,TypeError,ValueError,TimeoutError,stock._connection_error):
        return None


def bind_catalogued_stock_owner(owner, *, enrolled_peer, require_included_allowance=False):
    """Return a rolling owner whose genuine sender set follows the local catalogue."""
    if (type(require_included_allowance) is not bool or type(owner) is not FooStockModelOwner or type(owner.enrollment) is not ProviderEnrollment
            or not callable(owner.read_qualified)
            or type(enrolled_peer) not in (StockNativeAssessmentPort, StockNativeAuthorPort)
            or type(enrolled_peer.stock) is not StockCodexBinding
            or not owner.enrollment.permits(enrolled_peer.route)
            or owner.enrollment.roles != enrolled_peer.route.roles):
        raise ValueError("Expected the exact protected stock catalogue peer")

    async def read_qualified():
        snapshot = None
        if require_included_allowance:
            snapshot=await read_enrolled_stock_model_catalogue(enrolled_peer,clock=time.time)
            if snapshot is None:
                return None
            if snapshot.ordinary_usage_allowed is not True:
                return ()
            models=snapshot.models
        else:
            models=await read_enrolled_stock_catalogue(enrolled_peer)
            if models is None:
                return None
        rows = await owner.read_qualified()
        if type(rows) is not tuple:
            return None
        exact = []
        for row in rows:
            if (type(row) is not FooStockModelObservation
                    or type(row.port) is not type(enrolled_peer)
                    or type(row.port.stock) is not StockCodexBinding
                    or not owner.enrollment.permits(row.port.route)):
                return None
            stock, peer = row.port.stock, enrolled_peer.stock
            if ((stock.socket_path, stock.auth_scope_id, stock.route.user_id, stock.route.plan_type)
                    != (peer.socket_path, peer.auth_scope_id, peer.route.user_id, peer.route.plan_type)):
                return None
            if row.port.route.model in models:
                exact.append(row if snapshot is None else replace(row, expires_at=min(row.expires_at,snapshot.expires_at)))
        if snapshot is not None and time.time() >= snapshot.expires_at:
            return None
        return tuple(exact)

    return replace(owner, read_qualified=read_qualified)


def compose_stock_catalogued_assessment(base, *, owner, enrolled_peer, require_included_allowance=False):
    """Connect authenticated catalogue refresh to the existing Assess roster."""
    return stock_assess_model_feed(base, owner=bind_catalogued_stock_owner(owner, enrolled_peer=enrolled_peer,
        require_included_allowance=require_included_allowance))


def compose_stock_catalogued_author(*, owner, enrolled_peer):
    """Connect an enrolled private writer and retain exact terminal readback."""
    return stock_author_model_roster_ports(bind_catalogued_stock_owner(owner, enrolled_peer=enrolled_peer))


def mount_current_stock_assess_catalogue(release):
    """Activate metadata-only discovery for the existing enrolled assessor.

    The static sender remains intact even if the catalogue is unavailable.
    This does not enroll any catalogue model, change a policy, or require
    catalogue availability for the currently approved assessment route.
    """
    if type(release) is not MixedRoutingRelease or type(release.discovery) is not NormalProviderDiscovery:
        raise ValueError("Expected the existing Foo mixed release")
    peer = release.stock_assessment
    if peer is None:
        return release
    if type(peer) is not StockNativeAssessmentPort:
        raise ValueError("Expected the existing protected Foo stock assessor")
    discovery = release.discovery
    name = "codex-stock-assess-catalogue"
    if any(adapter.route_id == name for adapter in discovery.diagnostics):
        return release

    async def read():
        models = await read_enrolled_stock_catalogue(peer)
        if models is None:
            return None
        return {
            "visible_models": len(models),
            "enrolled_model": peer.route.model,
            "enrolled_model_visible": peer.route.model in models,
            "additional_models_enrolled": False,
        }

    return replace(release, discovery=NormalProviderDiscovery(
        discovery.adapters, clock=discovery.clock, interval=discovery.interval, timeout=discovery.timeout,
        diagnostics=(*discovery.diagnostics, MetadataAdapter(name, read, lambda value, **_: value)),
    ))
