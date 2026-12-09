"""Read visible stock model identities from the enrolled local App Server.

The catalogue can withdraw a previously qualified sender but cannot construct
a sender or provide included-quota evidence. The protected owner still supplies
the exact role, model ports and their independent observations.
"""

import asyncio
import re
from dataclasses import replace

from .handoff_store import Hold, wire
from .stokowski_cloudflare.stock_codex import StockCodexBinding, _StockRPC
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_stock_model_feed import (
    FooStockModelObservation, FooStockModelOwner, stock_assess_model_feed, stock_author_model_roster_ports,
)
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
                pid = _socket_identity(connection, port.owner_pid)
                if (port.credential_epoch() != route.credential_epoch_sha256
                        or not await asyncio.to_thread(_binary_matches, pid, route.client_build_sha256)):
                    return None
                rpc = _StockRPC(connection, stock.route.plan_type)
                await rpc.request("initialize", {
                    "clientInfo": {"name": "uif-stock-model-catalogue", "version": "1"},
                    "capabilities": {"experimentalApi": False},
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
                        or _socket_identity(connection, port.owner_pid) != pid):
                    return None
                return models
    except (Hold, OSError, KeyError, TypeError, ValueError, TimeoutError, stock._connection_error):
        return None


def bind_catalogued_stock_owner(owner, *, enrolled_peer):
    """Return a rolling owner whose genuine sender set follows the local catalogue."""
    if (type(owner) is not FooStockModelOwner or type(owner.enrollment) is not ProviderEnrollment
            or not callable(owner.read_qualified)
            or type(enrolled_peer) not in (StockNativeAssessmentPort, StockNativeAuthorPort)
            or type(enrolled_peer.stock) is not StockCodexBinding
            or not owner.enrollment.permits(enrolled_peer.route)
            or owner.enrollment.roles != enrolled_peer.route.roles):
        raise ValueError("Expected the exact protected stock catalogue peer")

    async def read_qualified():
        models = await read_enrolled_stock_catalogue(enrolled_peer)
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
                exact.append(row)
        return tuple(exact)

    return replace(owner, read_qualified=read_qualified)


def compose_stock_catalogued_assessment(base, *, owner, enrolled_peer):
    """Connect authenticated catalogue refresh to the existing Assess roster."""
    return stock_assess_model_feed(base, owner=bind_catalogued_stock_owner(owner, enrolled_peer=enrolled_peer))


def compose_stock_catalogued_author(*, owner, enrolled_peer):
    """Connect an enrolled private writer and retain exact terminal readback."""
    return stock_author_model_roster_ports(bind_catalogued_stock_owner(owner, enrolled_peer=enrolled_peer))
