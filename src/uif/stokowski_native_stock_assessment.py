"""Protected stock-Codex assessment sender at the native model-runner seam.

This module accepts only an already-enrolled subscription binding.  It neither
discovers credentials nor supplies an ambient-CLI fallback: after a turn has
entered the protected App Server, every failure is an original requiring
reconciliation.
"""

import asyncio
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from math import isfinite
import re
import socket
import struct
import time
import uuid

from .handoff_store import Hold, digest, wire
from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .provider_discovery import Adapter
from .provider_pool import PoolSelection, ProviderRoute, RouteAvailability
from .quota_handoff import FRESH_SECONDS
from .stokowski_cloudflare.stock_codex import StockCodexBinding, _COOLDOWN, _StockRPC
from .stokowski_native_provider_runner import ModelCall, ReservedSender
from .stokowski_native_stock_author import _account, _binary_matches
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner


@dataclass(frozen=True)
class StockNativeAssessmentPort:
    route: ProviderRoute
    stock: StockCodexBinding
    owner: OrdinaryRouteOwner
    owner_pid: object
    credential_epoch: object
    assert_isolated: object
    limit_id: str
    max_turn_seconds: int
    peer_uid: int = 1000
    binary_matches: object = _binary_matches
    prepare_plan_cwd: object = None


@dataclass(frozen=True)
class StockAssessmentEvidence:
    route_id: str
    model: str
    account_sha256: str
    credential_epoch_sha256: str
    client_build_sha256: str
    observed_at: float
    expires_at: float


def bind_stock_native_assessment(owner, *, route, stock, owner_pid, credential_epoch,
                                 assert_isolated, limit_id, max_turn_seconds, peer_uid=1000, binary_matches=_binary_matches,
                                 prepare_plan_cwd=None):
    """Bind one ordinary read-only assessment route to its protected stock account."""
    if (
        type(owner) is not OrdinaryRouteOwner or type(route) is not ProviderRoute
        or route not in owner.routes or owner.repository != route.repository
        or (route.provider, route.client, route.repository, route.roles)
        != ("codex", "codex", "maldous/uif", frozenset({"assess"}))
        or type(stock) is not StockCodexBinding or stock.route.model != route.model
        or type(owner.assessment_source) is not str
        or re.fullmatch(r"[0-9a-f]{40}", owner.assessment_source) is None
        or not all(callable(callback) for callback in (
            owner_pid, credential_epoch, assert_isolated, binary_matches,
        ))
        or (prepare_plan_cwd is not None and not callable(prepare_plan_cwd))
        or type(peer_uid) is not int or peer_uid <= 0
        or type(limit_id) is not str or not limit_id
        or type(max_turn_seconds) is not int or not 1 <= max_turn_seconds <= 3600
    ):
        raise ValueError("Expected the enrolled protected stock assessment route")
    return StockNativeAssessmentPort(
        route, stock, owner, owner_pid, credential_epoch, assert_isolated,
        limit_id, max_turn_seconds, peer_uid, binary_matches, prepare_plan_cwd,
    )


def _assessment_peer(connection, port):
    sock = connection.transport.get_extra_info("socket")
    if sock.family != socket.AF_UNIX:
        raise ValueError("Expected the protected local assessment listener")
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"))
    pid, uid, _gid = struct.unpack("iII", raw)
    if pid <= 0 or uid != port.peer_uid or port.owner_pid() != pid:
        raise ValueError("Protected stock assessment peer differs")
    return pid


def _assessment_thread_matches(thread, workspace, model):
    sandbox = thread.get("sandbox")
    return (
        thread.get("modelProvider") == "openai" and thread.get("model") == model
        and thread.get("serviceTier") in (None, "default")
        and thread.get("approvalPolicy") == "never" and thread.get("cwd") == workspace
        and thread.get("thread", {}).get("ephemeral") is True
        and thread.get("thread", {}).get("modelProvider") == "openai"
        and type(sandbox) is dict and sandbox.get("type") == "readOnly"
        and sandbox.get("networkAccess") is False
    )


async def _observe(port, clock):
    """Read a same-connection included-quota proof; this never starts a turn."""
    stock, route = port.stock, port.route
    async with asyncio.timeout(5):
        async with stock._connect(stock.socket_path, uri="ws://localhost/rpc", proxy=None,
                                  max_size=256 * 1024, close_timeout=1) as connection:
            pid = _assessment_peer(connection, port)
            if (port.credential_epoch() != route.credential_epoch_sha256
                    or not await asyncio.to_thread(port.binary_matches, pid, route.client_build_sha256)):
                return None
            rpc = _StockRPC(connection, stock.route.plan_type)
            await rpc.request("initialize", {
                "clientInfo": {"name": "uif-native-assessment", "version": "1"},
                "capabilities": {"experimentalApi": False},
            })
            await connection.send(wire({"method": "initialized"}).decode())
            await _account(rpc, port, allowance=True)
            if (port.credential_epoch() != route.credential_epoch_sha256
                    or _assessment_peer(connection, port) != pid):
                return None
    observed = clock()
    if type(observed) not in (int, float) or not isfinite(observed) or observed < 0:
        return None
    return StockAssessmentEvidence(
        route.route_id, route.model, route.account_sha256, route.credential_epoch_sha256,
        route.client_build_sha256, observed, observed + min(30, FRESH_SECONDS),
    )


def stock_native_assessment_adapter(port, *, clock=time.time):
    """Expose the protected account's fresh quota evidence to normal discovery."""
    if type(port) is not StockNativeAssessmentPort or not callable(clock):
        raise ValueError("Expected enrolled stock assessment port")

    async def read():
        try:
            return await _observe(port, clock)
        except (Hold, OSError, KeyError, TypeError, ValueError, TimeoutError,
                port.stock._connection_error):
            return None

    def project(evidence, request):
        now = clock()
        route = port.route
        if (
            type(evidence) is not StockAssessmentEvidence
            or type(now) not in (int, float) or not isfinite(now)
            or (evidence.route_id, evidence.model, evidence.account_sha256,
                evidence.credential_epoch_sha256, evidence.client_build_sha256)
            != (route.route_id, route.model, route.account_sha256,
                route.credential_epoch_sha256, route.client_build_sha256)
            or not evidence.observed_at <= now < evidence.expires_at
        ):
            return None
        return RouteAvailability(
            route, request, "available", evidence.observed_at, evidence.expires_at,
            digest(asdict(evidence)), True, True, True,
        )

    return Adapter(port.route, read, project)


async def _assessment_result(port, call, reservation, *, assessment_cwd=None):
    stock, route = port.stock, port.route
    checked_cwd = call.stage.workspace if assessment_cwd is None else assessment_cwd
    workspace = str(checked_cwd)
    entered = False
    try:
        async with asyncio.timeout(port.max_turn_seconds):
            async with stock._connect(stock.socket_path, uri="ws://localhost/rpc", proxy=None,
                                      max_size=256 * 1024, close_timeout=1) as connection:
                pid = _assessment_peer(connection, port)
                if (
                    port.credential_epoch() != route.credential_epoch_sha256
                    or not await asyncio.to_thread(port.binary_matches, pid, route.client_build_sha256)
                    or await port.assert_isolated(checked_cwd, pid) is not True
                ):
                    raise ValueError("Protected Codex assessment executable differs")
                rpc = _StockRPC(connection, stock.route.plan_type)
                await rpc.request("initialize", {
                    "clientInfo": {"name": "uif-native-assessment", "version": "1"},
                    "capabilities": {"experimentalApi": False},
                })
                await connection.send(wire({"method": "initialized"}).decode())
                await _account(rpc, port, allowance=True)
                thread = await rpc.request("thread/start", {
                    "model": route.model, "modelProvider": "openai", "cwd": workspace,
                    "approvalPolicy": "never", "sandbox": "read-only", "ephemeral": True,
                    "serviceTier": None,
                    "config": {
                        "features.multi_agent": False,
                        "features.multi_agent_v2": False,
                        "agents.enabled": False,
                    },
                })
                if not _assessment_thread_matches(thread, workspace, route.model):
                    raise ValueError("Effective stock Codex assessment profile differs")
                thread_id = str(uuid.UUID(thread["thread"]["id"]))
                await _account(rpc, port, allowance=True)
                await call.assert_current()
                if (
                    _assessment_peer(connection, port) != pid
                    or port.credential_epoch() != route.credential_epoch_sha256
                    or await port.assert_isolated(checked_cwd, pid) is not True
                ):
                    raise ValueError("Stock Codex assessment owner changed before send")
                await call.assert_current()
                if port.stock.reservation_ready(
                    reservation, min(port.max_turn_seconds, 60), model=route.model,
                    issue_id=call.stage.issue_id, attempt_id=call.turn.invocation,
                ) is not True:
                    raise ValueError("Stock Codex assessment reservation changed before send")
                entered = True
                text, exhausted = await rpc.turn(thread_id, route.model, call.prompt, on_started=lambda: None)
                if exhausted:
                    stock._cooldown_until = datetime.now(UTC) + _COOLDOWN
                    raise ValueError("Stock Codex assessment usage limit reached")
                if not text:
                    raise ValueError("Stock Codex assessment terminal is unavailable")
                await _account(rpc, port, allowance=False)
                if (
                    _assessment_peer(connection, port) != pid
                    or port.credential_epoch() != route.credential_epoch_sha256
                    or not await asyncio.to_thread(port.binary_matches, pid, route.client_build_sha256)
                    or await port.assert_isolated(checked_cwd, pid) is not True
                ):
                    raise ValueError("Stock Codex assessment owner changed after send")
                await call.assert_current()
        return ModelResult(call.turn, thread_id, text)
    except (Hold, OSError, KeyError, TypeError, ValueError, TimeoutError,
            stock._connection_error, Unavailable):
        if entered:
            raise UnconfirmedTurn("Authenticated stock assessment outcome requires reconciliation") from None
        raise Unavailable("Authenticated stock assessment refused before turn submission") from None


async def reserve_stock_native_assessment(stage, choice, port):
    """Reserve only the exact selected read-only assessment route."""
    if (
        type(port) is not StockNativeAssessmentPort or type(choice) is not PoolSelection
        or type(port.route) is not ProviderRoute or type(port.stock) is not StockCodexBinding
        or choice.route != port.route or type(choice.observation) is not RouteAvailability
        or choice.observation.route != port.route
        or (port.route.provider, port.route.client, port.route.roles, port.route.repository)
        != ("codex", "codex", frozenset({"assess"}), "maldous/uif")
        or port.stock.route.model != port.route.model
        or not all(callable(callback) for callback in (
            port.owner_pid, port.credential_epoch, port.assert_isolated,
        ))
        or (stage.stage, stage.role, stage.permission_mode) != ("assess", "assess", "plan")
        or stage.workspace.parent != port.owner.workspace_root or stage.workspace.name != stage.issue_identifier
        or choice.observation.classification != "available" or not (
            choice.observation.included_only is True and choice.observation.fallback_disabled is True
            and choice.observation.can_reserve is True
        )
        or port.stock.ready(datetime.now(UTC), min(port.max_turn_seconds, 60), model=port.route.model) is None
    ):
        return None

    async def invoke(call):
        request = choice.observation.request
        if (
            type(call) is not ModelCall or call.stage != stage or not callable(call.assert_current)
            or (call.turn.issue_id, call.turn.stage, call.turn.run, call.turn.attempt,
                call.turn.invocation, call.turn.runner, call.turn.model)
            != (stage.issue_id, stage.stage, stage.run, stage.attempt, request.operation_id,
                port.route.client, port.route.model)
            or (request.key.issue_id, request.repository, request.scope_sha256, request.role,
                request.source_sha256)
            != (stage.issue_id, port.owner.repository, stage.scope_sha256, "assess",
                sha256(port.owner.assessment_source.encode("ascii")).hexdigest())
        ):
            raise Unavailable("Stock assessment differs from the reserved native source")
        await call.assert_current()
        reservation = port.stock.reserve_dispatch(
            datetime.now(UTC), min(port.max_turn_seconds, 60), model=port.route.model,
            issue_id=stage.issue_id, attempt_id=call.turn.invocation,
        )
        if reservation is None:
            raise Unavailable("Stock assessment admission unavailable before turn submission")
        try:
            if port.prepare_plan_cwd is None:
                return await _assessment_result(port, call, reservation)
            async with port.prepare_plan_cwd(call) as assessment_cwd:
                return await _assessment_result(
                    port, call, reservation, assessment_cwd=assessment_cwd,
                )
        finally:
            port.stock.release_dispatch(reservation)

    return ReservedSender(
        stage, port.route.route_id, port.route.client, port.route.model,
        choice.observation.request.operation_id, invoke,
    )
