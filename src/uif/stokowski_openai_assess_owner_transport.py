"""Peer-authenticated transport for one already-admitted OpenAI assess original.

The site supplies the protected binding and same-original readback. The wire
does not carry credentials, credit observations supplied by a caller, endpoint
URLs, or permission to mint a new reservation.
"""
from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import socket
import stat
import struct

from .native_model_adapter import TurnKey, Unavailable
from .openai_quota_admission import ApiCreditEvidence, ApiRoute
from .stokowski_openai_responses_owner import OwnerBinding
from .stokowski_openai_responses_sender import ResponsesReply, ResponsesRequest, ResponsesReservation

_MAX_BODY = 1024 * 1024
_MAX_FRAME = 2 * 1024 * 1024
_START_TIMEOUT = 5
_DIGEST = re.compile(r"[0-9a-f]{64}")


def bind_systemd_credential(expected_route, *, name="openai-assessor-key"):
    """Read only the systemd credential under the enrolled owner principal."""
    if type(expected_route) is not ApiRoute or _DIGEST.fullmatch(expected_route.credential_epoch) is None:
        raise ValueError("Exact OpenAI credential epoch required")
    if type(name) is not str or re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name) is None:
        raise ValueError("Fixed credential basename required")

    def resolve(route):
        if route != expected_route:
            raise Unavailable("Credential route not enrolled")
        directory = os.environ.get("CREDENTIALS_DIRECTORY")
        if not directory:
            raise Unavailable("Owner credential not provisioned")
        root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=root)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid not in {0, os.getuid()}
                        or info.st_mode & 0o037
                        or (info.st_mode & 0o040 and (info.st_uid, info.st_gid) != (0, 0))
                        or not 16 <= info.st_size <= 513):
                    raise Unavailable("Unsafe owner credential file")
                key = os.read(fd, 514).removesuffix(b"\n")
            finally:
                os.close(fd)
        finally:
            os.close(root)
        if (hashlib.sha256(key).hexdigest() != expected_route.credential_epoch
                or not re.fullmatch(rb"[A-Za-z0-9_-]{16,512}", key)):
            raise Unavailable("Owner credential epoch mismatch")
        return key.decode("ascii")
    return resolve


def _decode_utc(value):
    if type(value) is not str or len(value) > 40:
        raise ValueError("utc timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not timezone.utc:
        raise ValueError("utc timestamp")
    return parsed


def _decode_bytes(value):
    if type(value) is not str or len(value) > 1_398_104:
        raise ValueError("body bound")
    raw = base64.b64decode(value, validate=True)
    if not 0 < len(raw) <= _MAX_BODY:
        raise ValueError("body bound")
    return raw


def _request(raw):
    if type(raw) is not dict or set(raw) != {"turn", "route", "deadline", "body"}:
        raise ValueError("shape")
    turn, route = TurnKey(**raw["turn"]), ApiRoute(**raw["route"])
    if (turn.stage != "assess" or turn.runner != "responses" or turn.model != route.model
            or route.operation != "responses.create" or type(turn.run) is not int or turn.run < 1
            or type(turn.attempt) is not int or turn.attempt < 0):
        raise ValueError("assessment only")
    return ResponsesRequest(turn, route, _decode_utc(raw["deadline"]), _decode_bytes(raw["body"]))


def _request_wire(req):
    if type(req) is not ResponsesRequest:
        raise ValueError("exact request required")
    return {"turn": asdict(req.turn), "route": asdict(req.route),
            "deadline": req.deadline.isoformat(), "body": base64.b64encode(req.body).decode("ascii")}


def _evidence_wire(evidence):
    result = asdict(evidence)
    for key in ("observed_at", "valid_until", "credit_expires_at"):
        result[key] = result[key].isoformat()
    return result


def _evidence(raw):
    d = dict(raw)
    d["route"] = ApiRoute(**d["route"])
    for key in ("observed_at", "valid_until", "credit_expires_at"):
        d[key] = _decode_utc(d[key])
    return ApiCreditEvidence(**d)


def _reply_wire(reply, req):
    if (type(reply) is not ResponsesReply or reply.request != req
            or type(reply.http_status) is not int or not 100 <= reply.http_status <= 599
            or type(reply.body) is not bytes or len(reply.body) > _MAX_BODY):
        raise ValueError("owner outcome differs from original")
    return {"http_status": reply.http_status, "body": base64.b64encode(reply.body).decode("ascii")}


def _reply(raw, req):
    if type(raw) is not dict or set(raw) != {"http_status", "body"}:
        raise ValueError("malformed owner outcome")
    status = raw["http_status"]
    if type(status) is not int or not 100 <= status <= 599:
        raise ValueError("malformed owner HTTP status")
    return ResponsesReply(req, status, b"" if raw["body"] == "" else _decode_bytes(raw["body"]))


def _unique(rows):
    result = dict(rows)
    if len(result) != len(rows):
        raise ValueError("duplicate wire member")
    return result


async def _read(reader):
    size = struct.unpack("!I", await reader.readexactly(4))[0]
    if not 0 < size <= _MAX_FRAME:
        raise ValueError("wire frame bound")
    return json.loads(await reader.readexactly(size), object_pairs_hook=_unique)


async def _write(writer, value):
    body = json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    if not 0 < len(body) <= _MAX_FRAME:
        raise ValueError("wire frame bound")
    writer.write(struct.pack("!I", len(body)) + body)
    await writer.drain()


def _verify_peer(writer, expected_uid, expected_pid):
    peer = writer.get_extra_info("socket")
    if peer is None:
        raise Unavailable("Unix socket peer unavailable")
    pid, uid, _gid = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if type(expected_uid) is not int or type(expected_pid) is not int or expected_pid <= 1:
        raise Unavailable("Enrolled role identity unavailable")
    if (uid, pid) != (expected_uid, expected_pid):
        raise Unavailable("Unexpected Responses owner peer")


def bind_owner_connection(*, core_uid, current_core_pid, resolve_spec, read_original):
    """Return a handler for an owner-managed AF_UNIX socket.

    Resolve only a real existing protected original to an OwnerBinding;
    read_original must return the genuine retained outcome or None without
    creating a reservation. The caller cannot choose the binding or store.
    """
    if not all(map(callable, (current_core_pid, resolve_spec, read_original))):
        raise ValueError("Enrolled owner custody callbacks required")

    async def handle(reader, writer):
        try:
            _verify_peer(writer, core_uid, current_core_pid())
            async with asyncio.timeout(_START_TIMEOUT):
                frame = await _read(reader)
                if type(frame) is not dict or set(frame) != {"action", "request"}:
                    raise ValueError("owner operation shape")
                action = frame["action"]
                if action not in ("reserve", "observe"):
                    raise ValueError("unknown owner operation")
                req = _request(frame["request"])
                if action == "observe":
                    # Exact retained original readback remains available after
                    # the fresh authorization/credit reservation has expired.
                    prior = await read_original(req)
                    await _write(writer, {"observed": None if prior is None else _reply_wire(prior, req)})
                    return
                binding = await resolve_spec(req)
                if type(binding) is not OwnerBinding or not binding._matches(req):
                    raise Unavailable("Unrecognized pinned original")
            async with binding.reserve(req) as reservation:
                allowance = (req.deadline - datetime.now(timezone.utc)).total_seconds()
                if allowance <= 0:
                    raise Unavailable("Reserved original expired")
                async with asyncio.timeout(allowance):
                    await _write(writer, {
                        "evidence": _evidence_wire(reservation.evidence),
                        "unsettled": reservation.unsettled_upper_microusd,
                        "upper": reservation.request_upper_microusd,
                    })
                    if await _read(reader) != {"action": "send-original"}:
                        return
                    _verify_peer(writer, core_uid, current_core_pid())
                    result = await reservation.send_once(req)
                    await _write(writer, {"reply": _reply_wire(result, req)})
        except (Unavailable, TimeoutError, OSError, ValueError, TypeError, KeyError, EOFError):
            # Disconnect is no proof of no provider effect. The original can
            # only be inspected through observe; callers must never resend.
            return
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
    return handle


def bind_core_connection(*, socket_path, owner_uid, current_owner_pid):
    """Return (reserve, observe) using a currently enrolled owner process."""
    if not callable(current_owner_pid):
        raise ValueError("Enrolled owner peer resolver required")

    @asynccontextmanager
    async def connect():
        async with asyncio.timeout(_START_TIMEOUT):
            reader, writer = await asyncio.open_unix_connection(socket_path)
        try:
            _verify_peer(writer, owner_uid, current_owner_pid())
            yield reader, writer
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    @asynccontextmanager
    async def reserve(req):
        async with connect() as (reader, writer):
            async with asyncio.timeout(_START_TIMEOUT):
                await _write(writer, {"action": "reserve", "request": _request_wire(req)})
                frame = await _read(reader)
                if type(frame) is not dict or set(frame) != {"evidence", "unsettled", "upper"}:
                    raise Unavailable("Unrecognized owner reservation")
                evidence = _evidence(frame["evidence"])
                if evidence.route != req.route:
                    raise Unavailable("Mismatched owner evidence")
            entered = False

            async def send_once(original):
                nonlocal entered
                if entered or original != req:
                    raise Unavailable("Response owner request already entered or changed")
                entered = True
                await _write(writer, {"action": "send-original"})
                result = await _read(reader)
                if type(result) is not dict or set(result) != {"reply"}:
                    raise Unavailable("Original response outcome unconfirmed")
                return _reply(result["reply"], req)

            yield ResponsesReservation(req, evidence, "new", frame["unsettled"], frame["upper"], send_once)

    async def observe(req):
        async with connect() as (reader, writer):
            async with asyncio.timeout(_START_TIMEOUT):
                await _write(writer, {"action": "observe", "request": _request_wire(req)})
                frame = await _read(reader)
                if type(frame) is not dict or set(frame) != {"observed"}:
                    raise Unavailable("Original observation unavailable")
                return None if frame["observed"] is None else _reply(frame["observed"], req)

    return reserve, observe
