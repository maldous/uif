"""Transport the exact native review original to the enrolled reviewer."""

import asyncio
from contextvars import ContextVar
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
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
_DUPLEX = b"\0"
_MAX_CHALLENGES = 8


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


async def _read_exact(connection, count):
    loop = asyncio.get_running_loop()
    data = bytearray()
    while len(data) < count:
        chunk = await loop.sock_recv(connection, count - len(data))
        require(bool(chunk), "native_review_transport_closed")
        data.extend(chunk)
    return bytes(data)


async def _read_frame(connection):
    first = await _read_exact(connection, 1)
    async with asyncio.timeout(_IO_TIMEOUT):
        size, = struct.unpack("!I", first + await _read_exact(connection, 3))
        require(0 < size <= _FRAME_LIMIT, "native_review_transport_size")
        return _record(await _read_exact(connection, size))


async def _send_frame(connection, raw, *, prefix=b""):
    require(0 < len(raw) <= _FRAME_LIMIT, "native_review_transport_size")
    async with asyncio.timeout(_IO_TIMEOUT):
        await asyncio.get_running_loop().sock_sendall(connection, prefix + struct.pack("!I", len(raw)) + raw)


def _current_core_peer(connection):
    pid, uid, _ = struct.unpack("iII", connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"),
    ))
    require(uid == 1000 and pid > 0 and installed_core_main_pid() == pid,
            "native_review_transport_owner")
    return pid


def bind_native_guarded_review_receiver(custody, profile_sha256, *, reviewer_account_sha256,
                                       host_runner, assert_current, evaluate, observe_terminal,
                                       core_challenge=False, assert_guard_current=None, timeout_seconds=None,
                                       prefork_absent=None, retire_unstarted=None):
    """Bind the UID 883 role; active operations use the current Core task's proof.

    Active Core proof supplements the reviewer's independently enrolled guard.
    The existing assertion remains in force for same-original recovery reads.
    """
    if (type(core_challenge) is not bool or not callable(assert_current)
            or prefork_absent is not None and (not core_challenge or not callable(prefork_absent))
            or retire_unstarted is not None and (prefork_absent is None or not callable(retire_unstarted))
            or core_challenge and (not callable(assert_guard_current)
                                   or type(timeout_seconds) is not int or not _IO_TIMEOUT <= timeout_seconds <= 600)):
        raise ValueError("Expected the enrolled guarded review assertion")
    challenge_context = ContextVar("native_review_connection", default=None)

    async def current_for_connection(request):
        context = challenge_context.get()
        if context is None:
            return await assert_current(request)
        connection, pid, original, task = context
        require(request == original and asyncio.current_task() is task,
                "native_review_transport_challenge_original")
        require(await asyncio.to_thread(installed_core_main_pid) == pid,
                "native_review_transport_owner")
        challenge = {"schema": _SCHEMA, "action": "assert-current",
                     "request_sha256": sha256(wire(asdict(request))).hexdigest(), "nonce": token_hex(16)}
        await _send_frame(connection, wire(challenge))
        response = await _read_frame(connection)
        require(response == {**challenge, "action": "current"}, "native_review_transport_challenge_refused")
        require(await assert_guard_current(request) is None, "native_review_transport_guard_refused")
        require(await asyncio.to_thread(installed_core_main_pid) == pid,
                "native_review_transport_owner")

    submit, observe = bind_guarded_native_review_worker(
        custody, profile_sha256, reviewer_account_sha256=reviewer_account_sha256,
        host_runner=host_runner, assert_current=current_for_connection, evaluate=evaluate,
        observe_terminal=observe_terminal, prefork_absent=prefork_absent,
    )

    async def serve(connection):
        """Serve a connection on the reviewer-owned listener."""
        require(connection.family == socket.AF_UNIX, "native_review_transport_family")
        pid = await asyncio.to_thread(_current_core_peer, connection)
        prefix = b""
        if core_challenge:
            connection.setblocking(False)
            async with asyncio.timeout(_IO_TIMEOUT):
                prefix = await _read_exact(connection, 1)
                if prefix == _DUPLEX:
                    packet = await _read_frame(connection)
        if prefix != _DUPLEX:
            packet = _record(prefix + await asyncio.to_thread(
                _read_deadline, connection, _IO_TIMEOUT, limit=_FRAME_LIMIT - len(prefix),
            ))
        action = packet.get("action")
        keys = {"schema", "action", "request"}
        if action == "submit":
            keys.add("prompt")
        actions = ("submit", "observe", "retire-unstarted") if retire_unstarted is not None else ("submit", "observe")
        require(action in actions and packet.keys() == keys
                and (action != "retire-unstarted" or prefix != _DUPLEX),
                "native_review_transport_action")
        require(not core_challenge or action != "submit" or prefix == _DUPLEX,
                "native_review_transport_challenge_mode")
        fields = packet["request"]
        try:
            request = GuardedNativeReviewRequest(**{**fields, "turn": TurnKey(**fields["turn"])})
        except (TypeError, KeyError):
            raise Hold("native_review_transport_request") from None
        require(await asyncio.to_thread(installed_core_main_pid) == pid,
                "native_review_transport_owner")
        reply = {"schema": _SCHEMA, "request": asdict(request)}
        active = challenge_context.set((connection, pid, request, asyncio.current_task())
                                       if prefix == _DUPLEX else None)
        try:
            async with asyncio.timeout(timeout_seconds if prefix == _DUPLEX else None):
                if action == "submit":
                    await submit(request, packet["prompt"])
                    reply["state"] = "recorded"
                elif action == "retire-unstarted":
                    await current_for_connection(request)
                    settled = await retire_unstarted(request)
                    require(type(settled) is bool, "native_review_transport_retirement")
                    reply["state"] = "retired" if settled else "held"
                else:
                    await current_for_connection(request)
                    if prefork_absent is not None and prefix != _DUPLEX:
                        result = await observe(request, reconcile_unrecorded=True)
                    else:
                        result = await observe(request)
                    if result is None:
                        reply["state"] = "absent"
                    elif result is GuardedNativeReviewState.PENDING:
                        reply["state"] = "pending"
                    elif result is GuardedNativeReviewState.UNSTARTED:
                        reply["state"] = "unstarted" if prefix == _DUPLEX else "pending"
                    else:
                        require(_matches_result(request, result), "native_review_transport_terminal")
                        await current_for_connection(request)
                        reply.update(state="terminal", session=result.evaluator_session_id, report=result.report)
                require(await asyncio.to_thread(installed_core_main_pid) == pid,
                        "native_review_transport_owner")
                payload = wire(reply)
                require(len(payload) <= _FRAME_LIMIT, "native_review_transport_size")
                if prefix == _DUPLEX:
                    await _send_frame(connection, payload)
                else:
                    connection.settimeout(_IO_TIMEOUT)
                    await asyncio.to_thread(connection.sendall, payload)
        finally:
            challenge_context.reset(active)

    return serve


async def run_native_guarded_review(custody, profile_sha256, *, reviewer_account_sha256,
                                    host_runner, assert_current, evaluate, observe_terminal,
                                    core_challenge=False, assert_guard_current=None, timeout_seconds=None,
                                    prefork_absent=None, retire_unstarted=None):
    """Serve the current-native callbacks from the existing protected reviewer role."""
    serve = bind_native_guarded_review_receiver(
        custody, profile_sha256, reviewer_account_sha256=reviewer_account_sha256,
        host_runner=host_runner, assert_current=assert_current, evaluate=evaluate,
        observe_terminal=observe_terminal, core_challenge=core_challenge,
        assert_guard_current=assert_guard_current, timeout_seconds=timeout_seconds,
        prefork_absent=prefork_absent, retire_unstarted=retire_unstarted,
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


async def run_foo_current_guarded_review(custody, profile_sha256, *, reviewer_account_sha256,
                                         host_runner, guard_endpoint, release_sha256, timeout_seconds,
                                         enable_retirement=False):
    """Serve the enrolled UID 883 profile from its protected current-site inputs."""
    from .stokowski_cloudflare.ordinary_review_guard_transport import (
        bind_current_controller_review_guard_client,
    )

    require(type(enable_retirement) is bool, "native_review_transport_retirement")
    recovery_options = {"include_retirement": True} if enable_retirement else {}
    lookup, start, observe, prefork, *retirement = bind_current_controller_review_guard_client(
        endpoint=guard_endpoint, reviewer_uid=883, control_uid=879,
        release_sha256=release_sha256, profile_sha256=profile_sha256, include_prefork=True, **recovery_options,
    )
    require(len(retirement) == int(enable_retirement), "native_review_transport_retirement")

    async def assert_admitted(request):
        require(await asyncio.to_thread(lookup, request) is True, "native_review_pool_original")

    async def evaluate(request, _prompt):
        # The receiver has checked the prompt digest. The controller starts
        # only the slot containing the projection that the Native owner sealed.
        await asyncio.to_thread(start, request)

    async def observe_terminal(request):
        return await asyncio.to_thread(observe, request)

    async def prefork_absent(request):
        return await asyncio.to_thread(prefork, request)

    async def retire_unstarted(request):
        return await asyncio.to_thread(retirement[0], request)

    await run_native_guarded_review(
        custody, profile_sha256, reviewer_account_sha256=reviewer_account_sha256,
        host_runner=host_runner, assert_current=assert_admitted, evaluate=evaluate,
        observe_terminal=observe_terminal, core_challenge=True,
        assert_guard_current=assert_admitted, timeout_seconds=timeout_seconds, prefork_absent=prefork_absent,
        retire_unstarted=retire_unstarted if enable_retirement else None,
    )


def bind_native_guarded_review_client(route, profile_sha256, *, timeout_seconds, assert_current=None,
                                      enable_retirement=False):
    """Give Core only exact submit and same-original observation callbacks."""
    if (
        type(route) is not ProviderRoute
        or (route.provider, route.client, route.repository, route.roles)
        != ("codex", "codex", "maldous/uif", frozenset({"review"}))
        or type(timeout_seconds) is not int or not _IO_TIMEOUT <= timeout_seconds <= 600
        or assert_current is not None and not callable(assert_current)
        or type(enable_retirement) is not bool or enable_retirement and assert_current is not None
    ):
        raise ValueError("Expected the enrolled native guarded review route")
    pinned_sha(profile_sha256)

    def checked_body(action, request, prompt):
        require(type(request) is GuardedNativeReviewRequest
                and request.reviewer_profile_sha256 == profile_sha256
                and request.reviewer_account_sha256 == route.account_sha256
                and (request.turn.stage, request.turn.runner, request.turn.model)
                == ("independent-review", route.client, route.model),
                "native_review_transport_route")
        body = _packet(action, request, prompt)
        require(len(body) <= _FRAME_LIMIT, "native_review_transport_size")
        return body

    def check_reply(action, request, reply):
        require(reply.get("request") == asdict(request), "native_review_transport_original")
        state = reply.get("state")
        keys = {"schema", "request", "state"}
        if action == "retire-unstarted":
            require(reply.keys() == keys and state in ("retired", "held"), "native_review_transport_retirement")
            return state == "retired"
        if action == "submit":
            require(state == "recorded" and reply.keys() == keys, "native_review_transport_ack")
            return None
        if reply.keys() == keys and state in ("absent", "pending"):
            return None if state == "absent" else GuardedNativeReviewState.PENDING
        if reply.keys() == keys and state == "unstarted":
            return GuardedNativeReviewState.UNSTARTED
        require(state == "terminal" and reply.keys() == keys | {"session", "report"},
                "native_review_transport_result")
        result = GuardedNativeReviewResult(request, reply["session"], reply["report"])
        require(_matches_result(request, result), "native_review_transport_terminal")
        return result

    def exchange(action, request, prompt):
        try:
            body = checked_body(action, request, prompt)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(_IO_TIMEOUT)
                connection.connect(str(REVIEW_SOCKET))
                _peer_equals(connection, 883)
                connection.sendall(body)
                connection.shutdown(socket.SHUT_WR)
                reply = _record(_read_deadline(connection, timeout_seconds, limit=_FRAME_LIMIT))
            return check_reply(action, request, reply)
        except (OSError, ValueError, TypeError, AttributeError):
            # A refusal or lost reply cannot authorize a second review.
            raise UnconfirmedTurn("Native reviewer reply unresolved on the original attempt") from None

    async def exchange_current(action, request, prompt):
        try:
            body = checked_body(action, request, prompt)
            expected = sha256(wire(asdict(request))).hexdigest()
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.setblocking(False)
                async with asyncio.timeout(_IO_TIMEOUT):
                    await asyncio.get_running_loop().sock_connect(connection, str(REVIEW_SOCKET))
                    _peer_equals(connection, 883)
                async with asyncio.timeout(timeout_seconds):
                    await _send_frame(connection, body, prefix=_DUPLEX)
                    seen = set()
                    for _ in range(_MAX_CHALLENGES + 1):
                        reply = await _read_frame(connection)
                        if reply.get("action") != "assert-current":
                            require(bool(seen), "native_review_transport_challenge_missing")
                            return check_reply(action, request, reply)
                        nonce = reply.get("nonce")
                        require(reply.keys() == {"schema", "action", "request_sha256", "nonce"}
                                and reply["request_sha256"] == expected
                                and type(nonce) is str and len(nonce) == 32
                                and all(char in "0123456789abcdef" for char in nonce)
                                and nonce not in seen and len(seen) < _MAX_CHALLENGES,
                                "native_review_transport_challenge_original")
                        seen.add(nonce)
                        # Await directly in this worker task. A thread or a
                        # detached task cannot stand in for Core ownership.
                        require(await assert_current(request) is None,
                                "native_review_transport_challenge_refused")
                        await _send_frame(connection, wire({**reply, "action": "current"}))
                    raise Hold("native_review_transport_challenge_limit")
        except (OSError, ValueError, TypeError, AttributeError, Unavailable):
            raise UnconfirmedTurn("Native reviewer reply unresolved on the original attempt") from None

    async def submit(request, prompt):
        if assert_current is None:
            return await asyncio.to_thread(exchange, "submit", request, prompt)
        return await exchange_current("submit", request, prompt)

    async def observe(request):
        if assert_current is None:
            return await asyncio.to_thread(exchange, "observe", request, None)
        return await exchange_current("observe", request, None)

    async def retire(request):
        return await asyncio.to_thread(exchange, "retire-unstarted", request, None)

    return GuardedNativeReviewPort(route, profile_sha256, submit, observe,
                                   retire_unstarted=retire if enable_retirement else None)
