"""Fixed Unix ingress for the one enrolled native author operation.

The protected owner supplies its atomic original-operation handler. This
transport does not grant custody, launch arbitrary commands or own a ledger.
"""

import asyncio
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import socket
import struct

from .native_model_adapter import OpenCodeProcess, Unavailable, UnconfirmedTurn
from .stokowski_cloudflare.ordinary_owner_transport import _peer_equals, _read_deadline

_REQUEST_MAX = 256 * 1024
_RESULT_MAX = 3 * 1024 * 1024
_TOKEN = re.compile(r"[0-9a-f]{32}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class TrialAuthorOriginal:
    issue_id: str
    scope_sha256: str
    run: int
    attempt: int
    invocation: str


@dataclass(frozen=True)
class TrialAuthorEndpoint:
    path: Path
    owner_uid: int
    client_uid: int
    issue_id: str
    scope_sha256: str

    def __post_init__(self):
        if (
            not isinstance(self.path, Path) or not self.path.is_absolute()
            or ".." in self.path.parts or type(self.owner_uid) is not int
            or type(self.client_uid) is not int or self.owner_uid == self.client_uid
            or min(self.owner_uid, self.client_uid) < 0
            or not isinstance(self.issue_id, str) or not self.issue_id
            or not isinstance(self.scope_sha256, str) or not _DIGEST.fullmatch(self.scope_sha256)
        ):
            raise ValueError("Invalid protected trial author endpoint")


@dataclass(frozen=True)
class OrdinaryAuthorEndpoint(TrialAuthorEndpoint):
    """Fixed ingress for one protected ordinary issue."""

    def __post_init__(self):
        super().__post_init__()
        if (
            self.owner_uid != 0 or self.client_uid != 1000
            or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", self.issue_id)
            or self.issue_id == "1c3c18ec-c9e6-4797-a9e5-a124f8c32432"
            or self.path != Path("/run/uif-ordinary-author") / self.issue_id / "owner.sock"
        ):
            raise ValueError("Invalid protected ordinary author endpoint")


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _original(endpoint, value):
    original = TrialAuthorOriginal(**value)
    if (
        original.issue_id != endpoint.issue_id or original.scope_sha256 != endpoint.scope_sha256
        or type(original.run) is not int or original.run < 1
        or type(original.attempt) is not int or original.attempt < 0
        or not isinstance(original.invocation, str) or not _TOKEN.fullmatch(original.invocation)
    ):
        raise ValueError("Trial author original is outside the enrolled scope")
    return original


def serve_trial_author(connection, endpoint, resolve_original, *, timeout=5, current_owner_pid=None, read_account=None):
    """Handle one authenticated original on an already protected listener.

    resolve_original(action, original, prompt) must use existing owner
    custody, reserve atomically before launch and reconcile the same original
    on repeat. None represents an unresolved outcome, never start permission.
    """
    if type(endpoint) is OrdinaryAuthorEndpoint and not callable(current_owner_pid):
        raise ValueError("Ordinary author requires its enrolled Core process")
    peer_pid, peer_uid, _ = struct.unpack("iII", connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"),
    ))
    if peer_uid != endpoint.client_uid or (
        current_owner_pid is not None and (peer_pid <= 0 or current_owner_pid() != peer_pid)
    ):
        raise PermissionError("Protected trial author peer is not the enrolled Core process")
    body = _read_deadline(connection, timeout, limit=_REQUEST_MAX)
    request = json.loads(body)
    if request == {"action": "account-readback"} and _encode(request) == body:
        if read_account is None:
            raise ValueError("Protected account readback is not enrolled")
        if current_owner_pid is not None and current_owner_pid() != peer_pid:
            raise PermissionError("Protected trial author Core process changed")
        response = _encode({"account": read_account()})
        if len(response) > 4096:
            raise ValueError("Protected account readback exceeds its bound")
        connection.settimeout(timeout)
        connection.sendall(response)
        return
    if type(request) is not dict or set(request) != {"action", "original", "prompt"} or _encode(request) != body:
        raise ValueError("Invalid protected trial author request")
    action, prompt = request["action"], request["prompt"]
    original = _original(endpoint, request["original"])
    if not (
        action == "status" and prompt is None
        or action == "run" and isinstance(prompt, str) and prompt.strip()
    ):
        raise ValueError("Invalid protected trial author action")
    if current_owner_pid is not None and current_owner_pid() != peer_pid:
        raise PermissionError("Protected trial author Core process changed")
    outcome = resolve_original(action, original, prompt)
    if outcome is not None and type(outcome) is not OpenCodeProcess:
        raise ValueError("Invalid protected trial author outcome")
    response = _encode({"original": asdict(original), "result": None if outcome is None else asdict(outcome)})
    if len(response) > _RESULT_MAX:
        raise ValueError("Protected trial author response exceeds its bound")
    connection.settimeout(timeout)
    connection.sendall(response)


def bind_trial_author_client(endpoint, *, timeout=300):
    """Return the exact-operation receiver client for the native runner."""
    if type(endpoint) not in {TrialAuthorEndpoint, OrdinaryAuthorEndpoint} or type(timeout) is not int or not 1 <= timeout <= 3600:
        raise ValueError("Invalid protected trial author client")

    def exchange(original, prompt):
        action = "status" if prompt is None else "run"
        value = asdict(_original(endpoint, asdict(original)))
        body = _encode({"action": action, "original": value, "prompt": prompt})
        if len(body) > _REQUEST_MAX:
            raise Unavailable("Protected trial author request exceeds its bound")
        started = False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(timeout)
                connection.connect(str(endpoint.path))
                _peer_equals(connection, endpoint.owner_uid)
                started = True
                connection.sendall(body)
                connection.shutdown(socket.SHUT_WR)
                response = json.loads(_read_deadline(connection, timeout, limit=_RESULT_MAX))
            if type(response) is not dict or set(response) != {"original", "result"} or response["original"] != value:
                raise ValueError("Wrong protected trial author response identity")
            result = response["result"]
            if result is None:
                raise UnconfirmedTurn("Protected trial author original requires reconciliation")
            process = OpenCodeProcess(**result)
            if (
                type(process.started) is not bool
                or process.returncode is not None and type(process.returncode) is not int
                or not isinstance(process.stdout, str) or not isinstance(process.stderr, str)
            ):
                raise ValueError("Wrong protected trial author process shape")
            return process
        except UnconfirmedTurn:
            raise
        except Exception:
            if started:
                raise UnconfirmedTurn("Protected trial author response is uncertain") from None
            raise Unavailable("Protected trial author endpoint was not reached") from None

    async def invoke(original, prompt):
        return await asyncio.to_thread(exchange, original, prompt)

    return invoke


def bind_trial_account_client(endpoint):
    """Read fixed redacted metadata through the same authenticated socket."""
    def exchange():
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(22)
                connection.connect(str(endpoint.path))
                _peer_equals(connection, endpoint.owner_uid)
                connection.sendall(_encode({"action": "account-readback"}))
                connection.shutdown(socket.SHUT_WR)
                response = json.loads(_read_deadline(connection, 22, limit=4096))
            if type(response) is dict and set(response) == {"account"}:
                return response["account"]
        except (OSError, ValueError):
            return None
        return None

    async def read():
        return await asyncio.to_thread(exchange)

    return read
