"""Detached, single-peer Unix proof adapter. No Core or HTTP integration."""

import json
import os
from pathlib import Path
import socket
import stat
import struct
import time


class ListenerError(Exception):
    """No result can be adopted from this connection."""


_MAX_REQUEST = 512 * 1024
_MAX_REPLY = 2 * 1024 * 1024
_MAGIC = struct.Struct("!I")
_PEER = struct.Struct("3i")


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise ListenerError("Author session deadline exceeded")
    return left


def _read_exact(peer, size, deadline):
    data = bytearray()
    while len(data) < size:
        peer.settimeout(_remaining(deadline))
        chunk = peer.recv(size - len(data))
        if not chunk:
            raise ListenerError("Incomplete author frame")
        data.extend(chunk)
    return bytes(data)


def _decode_pairs(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError("Duplicate JSON key")
        record[key] = value
    return record


def _invalid_constant(_):
    raise ValueError("Invalid JSON constant")


def _receipt(path, ordinal):
    """A pending marker means that downstream consumption is not established."""
    name = path / f"downstream-{ordinal}.pending"
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.fsync(fd)
        directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.close(fd)


def serve_author_peer(path, *, expected_pid, expected_uid, expected_gid,
                      expected_model, relay, max_requests, ready=None, timeout=5):
    """Accept once and translate bounded frames, never hand out adoption authority.

    Frame keys are only purpose and request. The caller supplies a configured
    relay, a new private directory and supervised peer PID/UID/GID. Markers
    are retained even after successful send; the kernel cannot prove receipt.
    """
    if (not isinstance(path, Path) or not path.is_absolute()
            or path.resolve(strict=True) != path
            or type(expected_pid) is not int or expected_pid <= 0
            or type(expected_uid) is not int or expected_uid < 0
            or type(expected_gid) is not int or expected_gid < 0
            or not isinstance(expected_model, str) or not expected_model
            or type(max_requests) is not int or not 1 <= max_requests <= 16
            or type(timeout) not in (float, int) or not 0 < timeout <= 90):
        raise ListenerError("Invalid local author listener configuration")
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ListenerError("Author listener directory is not private")
    endpoint = path / "author.sock"
    # Persist consumption of the listener allocation before exposing its path.
    _receipt(path, 0)
    deadline = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.settimeout(timeout)
        listener.bind(os.fspath(endpoint))
        try:
            endpoint.chmod(0o600)
            listener.listen(1)
            if ready is not None:
                ready()
            listener.settimeout(_remaining(deadline))
            peer, _ = listener.accept()
            listener.close()
            endpoint.unlink()
            with peer:
                credentials = _PEER.unpack(peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEER.size))
                if credentials != (expected_pid, expected_uid, expected_gid):
                    raise ListenerError("Author listener peer did not match")
                for ordinal in range(1, max_requests + 1):
                    peer.settimeout(_remaining(deadline))
                    first = peer.recv(1)
                    if not first:
                        return ordinal - 1
                    (size,) = _MAGIC.unpack(first + _read_exact(peer, _MAGIC.size - 1, deadline))
                    if not 0 < size <= _MAX_REQUEST:
                        raise ListenerError("Author frame exceeds its bound")
                    frame = json.loads(
                        _read_exact(peer, size, deadline).decode("utf-8"), object_pairs_hook=_decode_pairs,
                        parse_constant=_invalid_constant,
                    )
                    if (type(frame) is not dict or set(frame) != {"purpose", "request"}
                            or frame["purpose"] not in ("main", "auxiliary") or type(frame["request"]) is not dict
                            or frame["request"].get("model") != expected_model):
                        raise ListenerError("Invalid author message")
                    _receipt(path, ordinal)
                    wire = relay.completion(frame["request"], purpose=frame["purpose"])
                    if type(wire) is not bytes or not 0 < len(wire) <= _MAX_REPLY:
                        raise ListenerError("Invalid local relay output")
                    peer.settimeout(_remaining(deadline))
                    peer.sendall(_MAGIC.pack(len(wire)) + wire)
                return max_requests
        except (OSError, ValueError, RecursionError):
            raise ListenerError("Local author connection requires reconciliation") from None
        finally:
            endpoint.unlink(missing_ok=True)
