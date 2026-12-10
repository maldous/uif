"""Author-only Native evidence and enrolled Control settlement transport."""

import asyncio
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import socket
import struct
from time import time

from ..effect_authority import Completion, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from ..shared_issue_coordinator import _lease
from ..stokowski_author_terminal_proof import read_author_terminal_proof
from ..stokowski_writable_author_runtime import AuthorControlCompletion
from ..stokowski_writable_native_admission import WritableNativeAuthorAdmission
from .author_only_completion import ObservedAuthorTerminal, author_terminal_packet, bind_author_only_control
from .ordinary_owner_transport import _read_deadline
from .shared_admission import NativeClaim

_READ = "uif.native-retained-author-read/1"
_SETTLE = "uif.author-only-control-settle/1"
_REGISTER = "/v1/completion/author-only/register"
_LIMIT = 8192
_NATIVE = 1000
_CONTROL = 983


def bind_native_author_original(*, remote, resolve_author_admission, resolve_terminal_route, clock=time, observe_no_start_baseline=None):
    """Read the actual checkout using trusted Native custody, not a supplied path.

    resolve_author_admission is an enrolled read-only function of the
    authenticated current claim. It must resolve the preserved admitted
    workspace/paths; it may not synthesize a new approval from an in-flight grant.
    """
    require(callable(resolve_author_admission) and callable(resolve_terminal_route) and callable(clock),
            "author_terminal_native_binding")

    require(observe_no_start_baseline is None or callable(observe_no_start_baseline),
            "author_terminal_native_no_start_binding")

    def get_claim(attempt_id):
        claim = remote.read_claim("UIF", attempt_id, True)
        if claim is None:
            return None
        require(type(claim) is NativeClaim and claim.project == "UIF"
                and claim.attempt_id == attempt_id and claim.lease.expires_at > clock()
                and remote.verify_claim(remote.identity, claim) is True,
                "author_terminal_native_claim")
        return claim

    def observe(attempt_id, original_sha256):
        require(os.getuid() == os.geteuid() == _NATIVE, "author_terminal_native_uid")
        token(attempt_id)
        pinned_sha(original_sha256)
        claim = get_claim(attempt_id)
        if claim is None:
            return None
        admission = resolve_author_admission(claim)
        if admission is None:
            return None
        require(type(admission) is WritableNativeAuthorAdmission, "author_terminal_native_admission")
        grant = admission.assignment
        request = grant.claim(remote.identity).request_id
        candidate = read_author_terminal_proof(
            admission, claim, request, original_sha256, resolve_terminal_route=resolve_terminal_route,
            read_current_claim=lambda _: get_claim(attempt_id),
            no_start_baseline=(lambda: observe_no_start_baseline(admission, claim))
            if observe_no_start_baseline is not None else None)
        evidence = ObservedAuthorTerminal(
            claim, request, pinned_sha(grant.expected_grant_sha256), original_sha256, candidate)
        author_terminal_packet(evidence, attempt_id, original_sha256, now=clock())
        return evidence

    return observe


def _endpoint(endpoint, pid, timeout):
    require(isinstance(endpoint, Path) and endpoint.is_absolute()
            and ".." not in endpoint.parts and callable(pid)
            and type(timeout) is int and 1 <= timeout <= 20, "author_terminal_socket_binding")


def _peer(connection, uid, current_pid):
    pid, peer_uid, _ = struct.unpack("iII", connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII")))
    require(pid > 0 and peer_uid == uid and pid == current_pid(), "author_terminal_socket_peer")
    return pid


def _request(schema, release, attempt_id, original_sha256):
    return wire({"schema": schema, "release_sha256": release, "attempt_id": token(attempt_id),
                 "original_sha256": pinned_sha(original_sha256)})


def _ingress(*, endpoint, local_uid, caller_uid, caller_pid, timeout, schema, release_sha256, process):
    _endpoint(endpoint, caller_pid, timeout)
    release = pinned_sha(release_sha256)
    require(callable(process), "author_terminal_socket_binding")

    def serve(conn):
        with conn:
            require(os.getuid() == os.geteuid() == local_uid and conn.family == socket.AF_UNIX
                    and conn.type == socket.SOCK_STREAM and conn.getsockname() == str(endpoint),
                    "author_terminal_socket_role")
            pid = _peer(conn, caller_uid, caller_pid)
            raw = _read_deadline(conn, timeout, limit=_LIMIT)
            row = decode(raw, limit=_LIMIT)
            require(row.keys() == {"schema", "release_sha256", "attempt_id", "original_sha256"}
                    and raw == _request(schema, release, row["attempt_id"], row["original_sha256"]),
                    "author_terminal_socket_request")
            data = process(row["attempt_id"], row["original_sha256"])
            reply = wire({"schema": schema, "request_sha256": sha256(raw).hexdigest(), "result": data})
            require(len(reply) <= _LIMIT and pid == caller_pid(), "author_terminal_socket_response")
            conn.sendall(reply)

    return serve


def _client(*, endpoint, local_uid, peer_uid, peer_pid, timeout, schema, release_sha256):
    _endpoint(endpoint, peer_pid, timeout)
    release = pinned_sha(release_sha256)

    def request(attempt_id, original_sha256):
        require(os.getuid() == os.geteuid() == local_uid, "author_terminal_socket_role")
        body = _request(schema, release, attempt_id, original_sha256)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(str(endpoint))
            pid = _peer(conn, peer_uid, peer_pid)
            conn.sendall(body)
            conn.shutdown(socket.SHUT_WR)
            raw = _read_deadline(conn, timeout, limit=_LIMIT)
        row = decode(raw, limit=_LIMIT)
        require(row.keys() == {"schema", "request_sha256", "result"} and wire(row) == raw
                and row["schema"] == schema and row["request_sha256"] == sha256(body).hexdigest()
                and pid == peer_pid(), "author_terminal_socket_response")
        return row["result"]

    return request


def bind_native_author_observation_ingress(*, endpoint, caller_uid, caller_pid, release_sha256,
                                           observe, timeout=5):
    """Expose a read-only exact-original proof on a dedicated, fixed inlet."""
    require(caller_uid in (0, _CONTROL) and callable(observe), "author_terminal_observer_binding")

    def read(attempt_id, original_sha256):
        evidence = observe(attempt_id, original_sha256)
        if evidence is None:
            return None
        author_terminal_packet(evidence, attempt_id, original_sha256, now=time())
        return asdict(evidence)

    return _ingress(endpoint=endpoint, local_uid=_NATIVE, caller_uid=caller_uid, caller_pid=caller_pid,
                    timeout=timeout, schema=_READ, release_sha256=release_sha256, process=read)


def bind_native_author_observation_client(*, endpoint, caller_uid, native_pid, release_sha256, timeout=5):
    """Control and authority each read Native independently through their own inlet."""
    require(caller_uid in (0, _CONTROL), "author_terminal_observer_binding")
    request = _client(endpoint=endpoint, local_uid=caller_uid, peer_uid=_NATIVE, peer_pid=native_pid,
                      timeout=timeout, schema=_READ, release_sha256=release_sha256)

    def observe(attempt_id, original_sha256):
        value = request(attempt_id, original_sha256)
        if value is None:
            return None
        require(type(value) is dict and value.keys() ==
                {"claim", "claim_request_id", "grant_sha256", "original_sha256", "candidate_sha256"},
                "author_terminal_observer_reply")
        claim = value["claim"]
        require(type(claim) is dict and claim.keys() == {"project", "attempt_id", "lease"},
                "author_terminal_observer_reply")
        evidence = ObservedAuthorTerminal(
            NativeClaim(claim["project"], claim["attempt_id"], _lease(claim["lease"])),
            pinned_sha(value["claim_request_id"]), pinned_sha(value["grant_sha256"]),
            pinned_sha(value["original_sha256"]), pinned_sha(value["candidate_sha256"]))
        require(asdict(evidence) == value, "author_terminal_observer_reply")
        author_terminal_packet(evidence, attempt_id, original_sha256, now=time())
        return evidence

    return observe


def bind_control_author_settlement_ingress(*, endpoint, native_pid, process, release_sha256, timeout=5):
    return _ingress(endpoint=endpoint, local_uid=_CONTROL, caller_uid=_NATIVE, caller_pid=native_pid,
                    timeout=timeout, schema=_SETTLE, release_sha256=release_sha256, process=process)


def bind_native_author_completion_reader(*, endpoint, control_pid, release_sha256, timeout=15):
    """Notify Control off-loop, then return only the receipt for the current fence."""
    request = _client(endpoint=endpoint, local_uid=_NATIVE, peer_uid=_CONTROL, peer_pid=control_pid,
                      timeout=timeout, schema=_SETTLE, release_sha256=release_sha256)

    async def read(claim, original_sha256):
        require(type(claim) is NativeClaim and claim.project == "UIF"
                and claim.lease.expires_at > time(), "author_terminal_completion_claim")
        response = await asyncio.to_thread(request, claim.attempt_id, original_sha256)
        if response is None:
            return None
        require(type(response) is dict and response.keys() == {"completion"},
                "author_terminal_completion_reply")
        completion = response["completion"]
        require(type(completion) is dict and completion.keys() == {"fence", "accepted", "receipt_sha256"}
                and completion["fence"] == asdict(claim.lease.fence) and completion["accepted"] is True
                and claim.lease.expires_at > time(), "author_terminal_completion_reply")
        return AuthorControlCompletion(
            Completion(claim.lease.fence, True, pinned_sha(completion["receipt_sha256"])),
            original_sha256)

    return read


def bind_foo_author_control(*, journal, identity, installation_sha256, transport, observe_terminal):
    """Send register only through the enrolled Control authority transport."""
    def register(packet):
        # Authority must independently observe the exact Native original.
        result = transport.request(_REGISTER, packet)
        require(result == {"attestation_sha256": digest(packet["attestation"])},
                "author_terminal_register_unverified")
        return result

    return bind_author_only_control(
        journal=journal, identity=identity, installation_sha256=installation_sha256, transport=transport,
        observe_terminal=observe_terminal, register_independent_pin=register)
