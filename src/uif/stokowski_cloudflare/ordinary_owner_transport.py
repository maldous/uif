"""Bounded Linux transport for the existing owner actions, not an authority.

Install listeners only in their respective existing owner runtimes. The
launcher gets client endpoints, not the resolvers or Control credentials.
"""
import asyncio
from dataclasses import asdict, dataclass
from pathlib import Path
import socket
import struct

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, decode, require, wire
from ..quota_handoff import token
from ..shared_issue_coordinator import _fence
from .launcher import OrdinaryAdmissionCandidate
from .native_composition import OrdinaryCompletionSignal

_LIMIT = 8192
_ACK = b'{"received":true}'
_ADMISSION = 'ordinary-admission'
_COMPLETION = 'ordinary-completion'
_REVIEW = 'ordinary-independent-review'
_TYPES = {_ADMISSION: OrdinaryAdmissionCandidate, _COMPLETION: OrdinaryCompletionSignal,
          _REVIEW: OrdinaryCompletionSignal}


def _uid(value):
    require(type(value) is int and 0 <= value < 2**32-1, 'ordinary_owner_transport_peer')
    return value


def _peer_equals(connection, uid):
    _, peer_uid, _ = struct.unpack('iII', connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('iII')))
    require(peer_uid == uid, 'ordinary_owner_transport_peer')


def _read_deadline(connection, timeout, *, limit=_LIMIT):
    # Nonblocking peers cannot extend the timeout one byte at a time.
    import time
    deadline = time.monotonic() + timeout
    out = bytearray()
    while len(out) <= limit:
        remaining = deadline - time.monotonic()
        require(remaining > 0, 'ordinary_owner_transport_timeout')
        connection.settimeout(remaining)
        chunk = connection.recv(min(4096, limit + 1 - len(out)))
        if not chunk:
            return bytes(out)
        out.extend(chunk)
    raise Hold('ordinary_owner_transport_size')


def _packet(kind, release, hint):
    require(type(hint) is _TYPES[kind], 'ordinary_owner_transport_hint')
    return wire({'kind': kind, 'release_sha256': release, 'hint': asdict(hint)})


def _hint(body, kind, release):
    try:
        val = decode(body, limit=_LIMIT)
        require(type(val) is dict and val.keys() == {'kind', 'release_sha256', 'hint'}
                and val['kind'] == kind and val['release_sha256'] == release
                and type(val['hint']) is dict, 'ordinary_owner_transport_scope')
        fields = val['hint']
        if kind in (_COMPLETION, _REVIEW):
            fields = {**fields, 'fence': _fence(fields['fence'])}
        hint = _TYPES[kind](**fields)
        if kind in (_COMPLETION, _REVIEW):
            token(hint.project)
            token(hint.attempt_id)
            pinned_sha(hint.claim_request_id)
            pinned_sha(hint.scope_sha256)
            pinned_sha(hint.grant_sha256)
            pinned_sha(hint.completion_sha256)
            require(type(hint.run) is int and 0 < hint.run <= 2**53-1,
                    'ordinary_owner_transport_hint')
        require(_packet(kind, release, hint) == body, 'ordinary_owner_transport_bytes')
    except (TypeError, AttributeError, KeyError, ValueError):
        raise Hold('ordinary_owner_transport_request') from None
    return hint


@dataclass(frozen=True)
class OwnerEndpoint:
    """From the existing protected release record, never from a request."""

    path: Path
    uid: int

    def __post_init__(self):
        require(isinstance(self.path, Path) and self.path.is_absolute()
                and '..' not in self.path.parts, 'ordinary_owner_transport_path')
        _uid(self.uid)


def _notify(endpoint, release, kind, hint, timeout):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(timeout)
        connection.connect(str(endpoint.path))
        _peer_equals(connection, endpoint.uid)
        connection.sendall(_packet(kind, release, hint))
        connection.shutdown(socket.SHUT_WR)
        require(_read_deadline(connection, timeout) == _ACK, 'ordinary_owner_transport_no_receipt')
    # A transport ACK must never become a protected assignment or approval.


def native_owner_ports(*, admission, completion, release_sha256, timeout=5, reviewer=None,
                       admission_timeout=None):
    """Client-only callbacks for the exact generated native launcher."""

    release = pinned_sha(release_sha256)
    admission_timeout = timeout if admission_timeout is None else admission_timeout
    require(type(admission) is type(completion) is OwnerEndpoint and admission.path != completion.path
            and type(timeout) is int and 1 <= timeout <= 60
            and type(admission_timeout) is int and 1 <= admission_timeout <= 60,
            'ordinary_owner_transport_binding')
    require(reviewer is None or (type(reviewer) is OwnerEndpoint
            and reviewer.path not in (admission.path, completion.path)
            and reviewer.uid not in (admission.uid, completion.uid)),
            'ordinary_owner_transport_review_independence')

    async def admit(hint):
        await asyncio.to_thread(_notify, admission, release, _ADMISSION, hint, admission_timeout)

    def complete(hint):
        if reviewer is None:
            _notify(completion, release, _COMPLETION, hint, timeout)
            return
        # Both roles see the same retained original. A review notification is
        # not a verdict; Control independently recovers late verdicts.
        try:
            _notify(reviewer, release, _REVIEW, hint, timeout)
        finally:
            _notify(completion, release, _COMPLETION, hint, timeout)

    return admit, complete


def owner_ingress(*, kind, native_uid, release_sha256, receive, timeout=5):
    """Serve one connected AF_UNIX stream from an existing owner listener.

    The existing mounted resolver supplies authority and independently
    verified inputs. This framing does not authorize the hinted operation.
    """
    release = pinned_sha(release_sha256)
    uid = _uid(native_uid)
    require(kind in _TYPES and callable(receive) and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_owner_transport_binding')

    def serve(connection):
        with connection:
            require(connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM,
                    'ordinary_owner_transport_socket')
            _peer_equals(connection, uid)
            hint = _hint(_read_deadline(connection, timeout), kind, release)
            receive(hint)
            connection.sendall(_ACK)

    return serve
