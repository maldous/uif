"""Authenticate one prepared writable turn on the enrolled stock App Server."""
import asyncio
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import file_digest, sha256
from pathlib import Path
import re
import socket
import struct
import time
import uuid

from .codex_quota_observation import parse_account_rate_limits
from .handoff_store import Hold, digest, wire
from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .provider_pool import PoolSelection, ProviderRoute, RouteAvailability
from .stokowski_cloudflare.stock_codex import StockCodexBinding, _COOLDOWN, _StockRPC
from .stokowski_native_author_receipt import (
    AuthorCaptureAuthority, capture_author_postimage, prepare_author_workspace,
    restore_native_author_receipt, verify_author_candidate,
)
from .stokowski_native_provider_runner import ModelCall, ReservedSender
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner
from .stokowski_stock_thread_tools import (
    StockThreadToolPolicy, read_stock_thread_tools, verify_stock_start_requirements,
)


_WRITER_PROFILE = "uif-stock-writer"


@dataclass(frozen=True)
class StockNativeAuthorPort:
    route: ProviderRoute
    stock: StockCodexBinding
    owner_pid: object
    credential_epoch: object
    assert_isolated: object
    capture_authority: object
    limit_id: str
    max_turn_seconds: int
    private_home: Path | None = None
    thread_tool_policy: StockThreadToolPolicy | None = None
    helper_search_path: str | None = None


@dataclass(frozen=True)
class StockNativeAuthorProof:
    invocation: str
    issue_id: str
    scope_sha256: str
    run: int
    attempt: int
    workspace: str
    source_commit: str
    route_id: str
    account_sha256: str
    credential_epoch_sha256: str
    client_build_sha256: str
    model: str
    thread_id: str
    turn_id: str
    result_sha256: str


def bind_stock_native_author(owner, publication, *, route, stock, owner_pid, credential_epoch,
                             assert_isolated, capture_authority, limit_id, max_turn_seconds, private_home,
                             thread_tool_policy=None, helper_search_path=None):
    """Bind the protected writer to Core's current prepared-source record."""
    if (
        type(owner) is not OrdinaryRouteOwner or type(route) is not ProviderRoute
        or route not in owner.routes or owner.repository != route.repository
        or (route.provider, route.client, route.repository, route.roles)
        != ("codex", "codex", "maldous/uif", frozenset({"author"}))
        or type(stock) is not StockCodexBinding or stock.route.model != route.model
        or not all(callable(callback) for callback in (
            owner_pid, credential_epoch, assert_isolated, capture_authority,
        ))
    ):
        raise ValueError("Expected the enrolled stock writer and prepared source owner")

    if helper_search_path not in (None, "/usr/bin:/bin"):
        raise ValueError("Expected the qualified owner helper search path")

    async def current_capture(call):
        if type(call) is not ModelCall or not callable(call.assert_current):
            raise Unavailable("Stock writer lacks its current native attempt")
        stage, turn = call.stage, call.turn
        if (
            (stage.stage, stage.role) != ("investigate", "author")
            or stage.workspace.parent != owner.workspace_root
            or stage.workspace.name != stage.issue_identifier
            or (turn.issue_id, turn.stage, turn.run, turn.attempt, turn.runner, turn.model)
            != (stage.issue_id, stage.stage, stage.run, stage.attempt, route.client, route.model)
        ):
            raise Unavailable("Stock writer lacks its current native attempt")
        await call.assert_current()
        authority = await capture_authority(call)
        from .stokowski_scoped_author_permission import scoped_author_admission

        admission = scoped_author_admission(stage)
        if admission is not None:
            if (type(authority) is not AuthorCaptureAuthority
                    or authority.source_base_commit != admission.assignment.source.head
                    or authority.operation != turn.invocation
                    or authority.approved_paths != admission.approved_paths
                    or authority.workspace_directory != admission.workspace_directory
                    or authority.workspace_exclusive is not True
                    or authority.sandbox_workspace_write is not True):
                raise Unavailable("Protected scoped writer authority changed")
            await call.assert_current()
            return authority
        record = publication._read_working_source(stage.workspace)
        if (
            type(authority) is not AuthorCaptureAuthority or type(record) is not dict
            or (record.get("phase"), record.get("issue_id"), record.get("scope_sha256"), record.get("run"))
            != ("prepared", stage.issue_id, stage.scope_sha256, stage.run)
            or type(record.get("selection")) is not dict
            or (record["selection"].get("repo"), record["selection"].get("ref"),
                record["selection"].get("commit"), authority.operation)
            != (owner.repository, "refs/heads/develop", authority.source_base_commit, turn.invocation)
        ):
            raise Unavailable("Protected writer grant differs from Core's prepared source")
        await call.assert_current()
        return authority

    return StockNativeAuthorPort(route, stock, owner_pid, credential_epoch, assert_isolated,
                                 current_capture, limit_id, max_turn_seconds, private_home, thread_tool_policy, helper_search_path)


def _socket_identity(connection, owner_pid):
    sock = connection.transport.get_extra_info("socket")
    if sock.family != socket.AF_UNIX:
        raise ValueError("Expected the protected local Codex listener")
    credentials = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"))
    pid, uid, _gid = struct.unpack("iII", credentials)
    if pid <= 0 or uid != 1000 or owner_pid() != pid:
        raise ValueError("Protected Codex listener owner differs")
    return pid


def _binary_matches(pid, expected):
    with Path(f"/proc/{pid}/exe").open("rb") as executable:
        return file_digest(executable, "sha256").hexdigest() == expected


async def _verify_private_login(rpc, port):
    sessions = await rpc.request("accountSession/list", {"refreshWorkspaceMetadata": False})
    login = sessions.get("activeSessionId")
    active = [row for row in sessions["sessions"] if type(row) is dict and row.get("isActive") is True]
    if (type(login) is not str or not login or login == port.stock.route.user_id
            or len(active) != 1 or active[0].get("sessionId") != login
            or active[0].get("userId") != port.stock.route.user_id
            or type(active[0].get("selectedWorkspaceAccountId")) is not str
            or login == active[0]["selectedWorkspaceAccountId"]
            or digest(active[0]["selectedWorkspaceAccountId"]) != port.route.account_sha256
            or digest(login) != port.route.credential_epoch_sha256):
        raise ValueError("Stock Codex private login differs from its enrolled epoch")


async def _account(rpc, port, *, allowance):
    stock = port.stock
    stock._verify_account(await rpc.request("account/read", {"refreshToken": False}))
    limits = await rpc.request("account/rateLimits/read", {})
    account = limits.get("accountId")
    if type(account) is not str or not account or digest(account) != port.route.account_sha256:
        raise ValueError("Stock Codex account differs")
    if allowance:
        observed = parse_account_rate_limits(wire(limits), account=account, limit_id=port.limit_id,
                                             now_epoch_seconds=int(time.time()))
        if (observed is None or observed.ordinary_usage_allowed is not True
                or observed.spend_control_reached is not False
                or not all(window.used_percent < 100 for window in observed.windows)):
            raise ValueError("Stock Codex included allowance unavailable")
    stock._verify_account(await rpc.request("account/read", {"refreshToken": False}))


async def _writer_policy_version(rpc, workspace, private_home):
    """Verify the effective named rules came from the enrolled private configuration."""
    reply = await rpc.request("config/read", {"cwd": workspace, "includeLayers": False})
    config = reply["config"]
    # The ordinary local writer has no enrolled plugin or MCP server. Check
    # the checkout-specific configuration before thread creation can load one.
    if config.get("mcp_servers") != {} or config.get("plugins") != {}:
        raise ValueError("Stock writer has unverified connector configuration")
    permissions = config["permissions"][_WRITER_PROFILE]
    rules = {":root": "read", ":workspace_roots": "write", str(private_home): "deny"}
    if (not isinstance(permissions, dict) or permissions.get("extends") is not None
            or permissions.get("workspace_roots") is not None or permissions.get("network") is not None
            or permissions.get("filesystem") != {"glob_scan_max_depth": None, **rules}):
        raise ValueError("Stock writer permissions differ from the enrolled workspace policy")
    origins = reply["origins"]
    source = {"type": "user", "file": str(private_home / "config.toml"), "profile": None}
    versions = set()
    for path in rules:
        origin = origins[f"permissions.{_WRITER_PROFILE}.filesystem.{path}"]
        if (origin["name"] != source or not isinstance(origin["version"], str)
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", origin["version"])):
            raise ValueError("Stock writer permissions have a different source")
        versions.add(origin["version"])
    if len(versions) != 1:
        raise ValueError("Stock writer permissions have different source editions")
    return versions.pop()


def _thread_matches(thread, workspace, model):
    sandbox = thread.get("sandbox")
    # Codex includes the thread cwd in workspace-write mode. The reported
    # writableRoots may omit that implicit root or list it explicitly.
    return (
        thread.get("modelProvider") == "openai" and thread.get("model") == model
        and thread.get("serviceTier") in (None, "default")
        and thread.get("approvalPolicy") == "never" and thread.get("cwd") == workspace
        and thread.get("activePermissionProfile") == {"id": _WRITER_PROFILE, "extends": None}
        and thread.get("runtimeWorkspaceRoots") == [workspace]
        and thread.get("thread", {}).get("ephemeral") is True
        and thread.get("thread", {}).get("modelProvider") == "openai"
        and type(sandbox) is dict and sandbox.get("type") == "workspaceWrite"
        and sandbox.get("writableRoots") in ([], [workspace])
        and sandbox.get("networkAccess") is False and sandbox.get("excludeSlashTmp") is True
        and sandbox.get("excludeTmpdirEnvVar") is True
    )


async def _start_writer_thread(rpc, workspace, model, tool_policy, *, helper_search_path=None):
    # Opt-in only from the protected, independently qualified owner.
    # Keep unrelated Stock installations and retained threads unchanged.
    if helper_search_path not in (None, "/usr/bin:/bin"):
        raise ValueError("Expected the qualified owner helper search path")
    environment = ({"shell_environment_policy.inherit": "none",
                    "shell_environment_policy.set": {"PATH": helper_search_path}}
                   if helper_search_path is not None else {})
    thread = await rpc.request("thread/start", {
        "model": model, "modelProvider": "openai", "cwd": workspace,
        "approvalPolicy": "never", "permissions": _WRITER_PROFILE,
        "runtimeWorkspaceRoots": [workspace],
        "ephemeral": True, "serviceTier": "default",
        "config": {
            "features.multi_agent": False, "features.multi_agent_v2": False,
            "agents.enabled": False,
            # A writable cwd otherwise lets App Server promote an undecided project
            # and reload checkout configuration before the thread exists.
            "projects": {workspace: {"trust_level": "untrusted"}},
            **tool_policy.thread_overrides(),
            **environment,
        },
    })
    if not _thread_matches(thread, workspace, model):
        raise ValueError("Effective stock Codex writer profile differs")
    return str(uuid.UUID(thread["thread"]["id"]))


async def _author_result(port, call, prepared, reservation):
    stock, route = port.stock, port.route
    workspace = str(prepared.workspace)
    entered = False
    try:
        async with asyncio.timeout(port.max_turn_seconds):
            async with stock._connect(stock.socket_path, uri="ws://localhost/rpc", proxy=None,
                                      max_size=256 * 1024, close_timeout=1) as connection:
                pid = _socket_identity(connection, port.owner_pid)
                if (port.credential_epoch() != route.credential_epoch_sha256
                        or not await asyncio.to_thread(_binary_matches, pid, route.client_build_sha256)
                        or await port.assert_isolated(prepared, pid) is not True):
                    raise ValueError("Protected Codex executable differs")
                rpc = _StockRPC(connection, stock.route.plan_type)
                await rpc.request("initialize", {
                    "clientInfo": {"name": "uif-native-author", "version": "1"},
                    "capabilities": {"experimentalApi": True},
                })
                await connection.send(wire({"method": "initialized"}).decode())
                await _account(rpc, port, allowance=True)
                await _verify_private_login(rpc, port)
                version = await _writer_policy_version(rpc, workspace, port.private_home)
                await verify_stock_start_requirements(rpc, port.thread_tool_policy)
                await call.assert_current()
                if (_socket_identity(connection, port.owner_pid) != pid
                        or port.credential_epoch() != route.credential_epoch_sha256):
                    raise ValueError("Stock Codex owner changed before thread preparation")
                thread_id = await _start_writer_thread(rpc, workspace, route.model, port.thread_tool_policy,
                                                       helper_search_path=port.helper_search_path)
                await _account(rpc, port, allowance=True)
                if await _writer_policy_version(rpc, workspace, port.private_home) != version:
                    raise ValueError("Stock writer permission source changed before send")
                await call.assert_current()
                tools = await read_stock_thread_tools(
                    rpc, thread_id=thread_id, workspace=workspace, policy=port.thread_tool_policy,
                )
                fresh_authority = await port.capture_authority(call)
                fresh_workspace = await prepare_author_workspace(
                    prepared.workspace, call.stage, call.turn, route, fresh_authority,
                    call.assert_current, max_file_bytes=prepared.max_file_bytes,
                )
                if fresh_workspace != prepared:
                    raise ValueError("Prepared stock author workspace changed before send")
                if await port.assert_isolated(prepared, pid, thread_tools=tools) is not True:
                    raise ValueError("Stock Codex isolation changed before send")
                await _verify_private_login(rpc, port)
                await call.assert_current()
                if (_socket_identity(connection, port.owner_pid) != pid
                        or port.credential_epoch() != route.credential_epoch_sha256):
                    raise ValueError("Stock Codex owner changed before send")
                if stock.reservation_ready(
                    reservation, min(port.max_turn_seconds, 60), model=route.model,
                    issue_id=call.stage.issue_id, attempt_id=call.turn.invocation,
                ) is not True:
                    raise ValueError("Stock Codex writer reservation changed before send")
                accepted = []
                entered = True
                text, exhausted = await rpc.turn(
                    thread_id, route.model, call.prompt,
                    on_started=lambda: None, on_turn_id=accepted.append,
                )
                if exhausted:
                    stock._cooldown_until = datetime.now(UTC) + _COOLDOWN
                    raise ValueError("Stock Codex writer usage limit reached")
                if len(accepted) != 1 or not text:
                    raise ValueError("Stock Codex author terminal is unavailable")
                await _account(rpc, port, allowance=False)
                if await _writer_policy_version(rpc, workspace, port.private_home) != version:
                    raise ValueError("Stock writer permission source changed after send")
                terminal_tools = await read_stock_thread_tools(
                    rpc, thread_id=thread_id, workspace=workspace, policy=port.thread_tool_policy,
                )
                if (_socket_identity(connection, port.owner_pid) != pid
                        or port.credential_epoch() != route.credential_epoch_sha256
                        or terminal_tools != tools
                        or not await asyncio.to_thread(_binary_matches, pid, route.client_build_sha256)
                        or await port.assert_isolated(prepared, pid, thread_tools=terminal_tools) is not True):
                    raise ValueError("Stock Codex owner changed after send")
                await _verify_private_login(rpc, port)
                await call.assert_current()
        proof = StockNativeAuthorProof(
            call.turn.invocation, call.stage.issue_id, call.stage.scope_sha256,
            call.stage.run, call.stage.attempt, workspace, prepared.base_commit,
            route.route_id, route.account_sha256, route.credential_epoch_sha256,
            route.client_build_sha256, route.model, thread_id, accepted[0],
            sha256(text.encode()).hexdigest(),
        )
        result = ModelResult(call.turn, thread_id, text, stock_author_proof=proof)
        receipt = await capture_author_postimage(prepared, result, call.assert_current)
        return replace(result, author_receipt=receipt)
    except (Hold, OSError, KeyError, TypeError, ValueError, TimeoutError,
            stock._connection_error, Unavailable):
        if entered:
            raise UnconfirmedTurn("Authenticated stock author outcome requires reconciliation") from None
        raise Unavailable("Authenticated stock author refused before turn submission") from None


async def reserve_stock_native_author(stage, choice, port):
    if (type(port) is not StockNativeAuthorPort or type(choice) is not PoolSelection
            or type(port.stock) is not StockCodexBinding or type(port.route) is not ProviderRoute
            or choice.route != port.route or type(choice.observation) is not RouteAvailability
            or choice.observation.route != port.route
            or (port.route.provider, port.route.client, port.route.roles, port.route.repository)
            != ("codex", "codex", frozenset({"author"}), "maldous/uif")
            or port.stock.route.model != port.route.model or not callable(port.owner_pid)
            or not callable(port.credential_epoch) or not callable(port.assert_isolated)
            or type(port.thread_tool_policy) is not StockThreadToolPolicy
            or not isinstance(port.private_home, Path) or not port.private_home.is_absolute()
            or not callable(port.capture_authority) or type(port.max_turn_seconds) is not int
            or not 1 <= port.max_turn_seconds <= 3600 or not port.limit_id
            or (stage.stage, stage.role) != ("investigate", "author")
            or stage.permission_mode not in {"auto", "workspace-write"}
            or choice.observation.classification != "available" or not (
                choice.observation.included_only is True and choice.observation.can_reserve is True
                and choice.observation.fallback_disabled is True)):
        return None
    if port.stock.ready(datetime.now(UTC), min(port.max_turn_seconds, 60), model=port.route.model) is None:
        return None

    async def invoke(call):
        if call.stage != stage or not callable(call.assert_current):
            raise Unavailable("Stock author lost the prepared native workspace")
        await call.assert_current()
        authority = await port.capture_authority(call)
        prepared = await prepare_author_workspace(
            stage.workspace, stage, call.turn, port.route, authority, call.assert_current,
            max_file_bytes=1024 * 1024,
        )
        request = choice.observation.request
        if (call.turn.invocation != request.operation_id or request.key.issue_id != stage.issue_id
                or request.scope_sha256 != stage.scope_sha256 or request.role != "author"
                or request.source_sha256 != sha256(prepared.base_commit.encode("ascii")).hexdigest()):
            raise Unavailable("Stock author source differs from the reserved route")
        reservation = port.stock.reserve_dispatch(
            datetime.now(UTC), min(port.max_turn_seconds, 60), model=port.route.model,
            issue_id=stage.issue_id, attempt_id=call.turn.invocation,
        )
        if reservation is None:
            raise Unavailable("Stock author admission unavailable before turn submission")
        try:
            return await _author_result(port, call, prepared, reservation)
        finally:
            port.stock.release_dispatch(reservation)

    return ReservedSender(stage, port.route.route_id, port.route.client, port.route.model,
                          choice.observation.request.operation_id, invoke)


def stock_author_proof_matches(proof, route, stage, invocation, session_id):
    """Validate the retained same-turn route proof before independent review."""
    return (
        type(proof) is StockNativeAuthorProof and type(route) is ProviderRoute
        and (route.provider, route.client, route.roles) == ("codex", "codex", frozenset({"author"}))
        and (proof.issue_id, proof.scope_sha256, proof.run, proof.workspace, proof.invocation)
        == (stage.issue_id, stage.scope_sha256, stage.run, str(stage.workspace), invocation)
        and proof.thread_id == session_id and type(proof.turn_id) is str and bool(proof.turn_id)
        and type(proof.attempt) is int and proof.attempt >= 0
        and type(proof.source_commit) is str and re.fullmatch(r"[0-9a-f]{40}", proof.source_commit)
        and type(proof.result_sha256) is str and re.fullmatch(r"[0-9a-f]{64}", proof.result_sha256)
        and (proof.route_id, proof.account_sha256, proof.credential_epoch_sha256,
             proof.client_build_sha256, proof.model)
        == (route.route_id, route.account_sha256, route.credential_epoch_sha256,
            route.client_build_sha256, route.model)
    )


def retained_stock_author_proof(record, route, stage, checkpoint):
    """Join authentic stock terminal to Core's own retained route and workspace receipts."""
    try:
        receipt = record["provider_receipt"]
        proof = StockNativeAuthorProof(**receipt["stock_author_proof"])
        writer = restore_native_author_receipt(receipt["author_workspace_receipt"].encode("ascii"),
                                               route=route, operation=proof.invocation, session_id=proof.thread_id)
        if not (
            stock_author_proof_matches(proof, route, stage, receipt["invocation"], record["session_id"])
            and (record.get("attempt") or 0) == proof.attempt == writer.attempt
            and proof.source_commit == writer.base_commit
            and proof.result_sha256 == sha256(record["result_text"].encode()).hexdigest()
        ):
            return False
        verify_author_candidate(stage.workspace, stage, route, writer, checkpoint)
        return True
    except (KeyError, TypeError, ValueError, AttributeError, OSError, Unavailable):
        return False
