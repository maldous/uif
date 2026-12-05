"""Transport the exact native review original to the enrolled reviewer."""

import asyncio
from dataclasses import asdict
from pathlib import Path
import socket
import struct

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, require, wire
from .native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_cloudflare.ordinary_role_listener import open_enrolled_listener
from .stokowski_native_guarded_review import (
    GuardedNativeReviewPort, GuardedNativeReviewRequest, GuardedNativeReviewResult,
    GuardedNativeReviewState, _matches_result, bind_guarded_native_review_worker,
)
from .stokowski_trial_core_binding import installed_core_main_pid

REVIEW_SOCKET = Path("/run/uif-native-guarded-review/reviewer.sock")
_SCHEMA = "uif.native-guarded-review-socket/1"
_FRAME_LIMIT = 512 * 1024
_IO_TIMEOUT = 5


def _record(raw):
    record = decode(raw, limit=_FRAME_LIMIT)
    require(raw == wire(record) and record.get("schema") == _SCHEMA,
            "native_review_transport_record")
    return record


def _packet(action, request, prompt):
    packet = {"schema": _SCHEMA, "action": action, "request": asdict(request)}
    if action == "submit":
        packet["prompt"] = prompt
    return wire(packet)


def _current_core_peer(connection):
    pid, uid, _ = struct.unpack("iII", connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"),
    ))
    require(uid == 1000 and pid > 0 and installed_core_main_pid() == pid,
            "native_review_transport_owner")
    return pid


def bind_native_guarded_review_receiver(custody, profile_sha256, *, reviewer_account_sha256,
                                       host_runner, assert_current, evaluate, observe_terminal):
    """Bind the UID 883 role. This is separate from verifying the profile."""
    submit, observe = bind_guarded_native_review_worker(
        custody, profile_sha256, reviewer_account_sha256=reviewer_account_sha256,
        host_runner=host_runner, assert_current=assert_current, evaluate=evaluate,
        observe_terminal=observe_terminal,
    )

    async def serve(connection):
        """Serve a connection on the reviewer-owned listener."""
        require(connection.family == socket.AF_UNIX, "native_review_transport_family")
        pid = await asyncio.to_thread(_current_core_peer, connection)
        packet = _record(await asyncio.to_thread(
            _read_deadline, connection, _IO_TIMEOUT, limit=_FRAME_LIMIT,
        ))
        action = packet.get("action")
        keys = {"schema", "action", "request"}
        if action == "submit":
            keys.add("prompt")
        require(action in ("submit", "observe") and packet.keys() == keys,
                "native_review_transport_action")
        fields = packet["request"]
        try:
            request = GuardedNativeReviewRequest(**{**fields, "turn": TurnKey(**fields["turn"])})
        except (TypeError, KeyError):
            raise Hold("native_review_transport_request") from None
        require(await asyncio.to_thread(installed_core_main_pid) == pid,
                "native_review_transport_owner")
        reply = {"schema": _SCHEMA, "request": asdict(request)}
        if action == "submit":
            await submit(request, packet["prompt"])
            reply["state"] = "recorded"
        else:
            await assert_current(request)
            result = await observe(request)
            if result is None:
                reply["state"] = "absent"
            elif result is GuardedNativeReviewState.PENDING:
                reply["state"] = "pending"
            else:
                require(_matches_result(request, result), "native_review_transport_terminal")
                await assert_current(request)
                reply.update(state="terminal", session=result.evaluator_session_id, report=result.report)
        require(await asyncio.to_thread(installed_core_main_pid) == pid,
                "native_review_transport_owner")
        payload = wire(reply)
        require(len(payload) <= _FRAME_LIMIT, "native_review_transport_size")
        connection.settimeout(_IO_TIMEOUT)
        await asyncio.to_thread(connection.sendall, payload)

    return serve


async def run_native_guarded_review(custody, profile_sha256, *, reviewer_account_sha256,
                                    host_runner, assert_current, evaluate, observe_terminal):
    """Serve the current-native callbacks from the existing protected reviewer role."""
    serve = bind_native_guarded_review_receiver(
        custody, profile_sha256, reviewer_account_sha256=reviewer_account_sha256,
        host_runner=host_runner, assert_current=assert_current, evaluate=evaluate,
        observe_terminal=observe_terminal,
    )
    with open_enrolled_listener(endpoint=OwnerEndpoint(REVIEW_SOCKET, 883),
                                group_id=883, approved_peer_uid=1000) as listener:
        listener.setblocking(False)
        loop = asyncio.get_running_loop()
        while True:
            connection, _ = await loop.sock_accept(listener)
            with connection:
                try:
                    await serve(connection)
                except (OSError, Hold, Unavailable, UnconfirmedTurn):
                    # Keep the wire closed on a refusal or uncertain result.
                    # The owner can only reconcile the same retained request.
                    continue


def bind_native_guarded_review_client(route, profile_sha256, *, timeout_seconds):
    """Give Core only exact submit and same-original observation callbacks."""
    if (
        type(route) is not ProviderRoute
        or (route.provider, route.client, route.repository, route.roles)
        != ("codex", "codex", "maldous/uif", frozenset({"review"}))
        or type(timeout_seconds) is not int or not _IO_TIMEOUT <= timeout_seconds <= 600
    ):
        raise ValueError("Expected the enrolled native guarded review route")
    pinned_sha(profile_sha256)

    def exchange(action, request, prompt):
        try:
            require(type(request) is GuardedNativeReviewRequest
                    and request.reviewer_profile_sha256 == profile_sha256
                    and request.reviewer_account_sha256 == route.account_sha256
                    and (request.turn.stage, request.turn.runner, request.turn.model)
                    == ("independent-review", route.client, route.model),
                    "native_review_transport_route")
            body = _packet(action, request, prompt)
            require(len(body) <= _FRAME_LIMIT, "native_review_transport_size")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(_IO_TIMEOUT)
                connection.connect(str(REVIEW_SOCKET))
                _peer_equals(connection, 883)
                connection.sendall(body)
                connection.shutdown(socket.SHUT_WR)
                reply = _record(_read_deadline(connection, timeout_seconds, limit=_FRAME_LIMIT))
            require(reply.get("request") == asdict(request), "native_review_transport_original")
            state = reply.get("state")
            keys = {"schema", "request", "state"}
            if action == "submit":
                require(state == "recorded" and reply.keys() == keys, "native_review_transport_ack")
                return None
            if reply.keys() == keys and state in ("absent", "pending"):
                return None if state == "absent" else GuardedNativeReviewState.PENDING
            require(state == "terminal" and reply.keys() == keys | {"session", "report"},
                    "native_review_transport_result")
            result = GuardedNativeReviewResult(request, reply["session"], reply["report"])
            require(_matches_result(request, result), "native_review_transport_terminal")
            return result
        except (OSError, ValueError, TypeError, AttributeError):
            # A refusal or lost reply cannot authorize a second review.
            raise UnconfirmedTurn("Native reviewer reply unresolved on the original attempt") from None

    async def submit(request, prompt):
        return await asyncio.to_thread(exchange, "submit", request, prompt)

    async def observe(request):
        return await asyncio.to_thread(exchange, "observe", request, None)

    return GuardedNativeReviewPort(route, profile_sha256, submit, observe)
