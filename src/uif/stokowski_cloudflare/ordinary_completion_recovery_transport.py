"""Authenticated Native readback of bounded retained completion pages."""

from hashlib import sha256
import os
import socket

from ..effect_authority import pinned_sha
from ..handoff_store import decode, require, wire
from ..quota_handoff import token
from .ordinary_completion_recovery import CompletionRecoveryPage
from .ordinary_owner_transport import OwnerEndpoint, _COMPLETION, _hint, _packet, _peer_equals, _read_deadline, _uid

_SCHEMA = 'uif.ordinary-completion-read/1'
_LIMIT = 8192
COMPLETION_READ_LIMIT = 4  # Bound a single reply; this does not limit queue concurrency.


def _request(release, limit, cursor):
    require(type(limit) is int and 1 <= limit <= COMPLETION_READ_LIMIT,
            'ordinary_completion_read_limit')
    if cursor is not None:
        token(cursor)
    return wire({'schema': _SCHEMA, 'release_sha256': release, 'limit': limit, 'cursor': cursor})


def _response(raw, release, page, limit, cursor):
    require(type(page) is CompletionRecoveryPage and type(page.items) is tuple
            and type(page.held) is int and 0 <= page.held <= limit
            and len(page.items) + page.held <= limit, 'ordinary_completion_read_page')
    if page.next_cursor is not None:
        require(token(page.next_cursor) != cursor, 'ordinary_completion_read_cursor')
    body = wire({'schema': _SCHEMA, 'request_sha256': sha256(raw).hexdigest(),
                 'items': [decode(_packet(_COMPLETION, release, item), limit=_LIMIT) for item in page.items],
                 'next_cursor': page.next_cursor, 'held': page.held})
    require(len(body) <= _LIMIT, 'ordinary_completion_read_size')
    return body


def bind_native_completion_page_ingress(*, native_uid, owner_uid, release_sha256, read_native,
                                       timeout=5):
    """Run under the enrolled Native role, with one allowed owner peer per inlet."""
    release = pinned_sha(release_sha256)
    require(_uid(native_uid) != _uid(owner_uid) and callable(read_native)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_completion_read_binding')

    def serve(sock):
        with sock:
            require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                    and sock.type == socket.SOCK_STREAM, 'ordinary_completion_read_role')
            _peer_equals(sock, owner_uid)
            raw = _read_deadline(sock, timeout)
            message = decode(raw, limit=_LIMIT)
            require(type(message) is dict and message.keys() == {
                'schema','release_sha256','limit','cursor'
            }, 'ordinary_completion_read_request')
            limit, cursor = message['limit'], message['cursor']
            require(raw == _request(release, limit, cursor), 'ordinary_completion_read_request')
            sock.sendall(_response(raw, release, read_native(limit, cursor), limit, cursor))

    return serve


def bind_native_completion_page_client(*, endpoint, owner_uid, release_sha256, timeout=5):
    """Read retained Native notices; the reply conveys no approval or verdict."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(owner_uid)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_completion_read_binding')

    def read(limit, cursor=None):
        require(os.geteuid() == owner_uid, 'ordinary_completion_read_role')
        sent = _request(release, limit, cursor)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(endpoint.path))
            _peer_equals(sock, endpoint.uid)
            sock.sendall(sent)
            sock.shutdown(socket.SHUT_WR)
            raw = _read_deadline(sock, timeout)
        result = decode(raw, limit=_LIMIT)
        require(type(result) is dict and result.keys() == {
            'schema','request_sha256','items','next_cursor','held'
        } and type(result['items']) is list and len(result['items']) <= limit,
                'ordinary_completion_read_reply')
        page = CompletionRecoveryPage(tuple(_hint(wire(item), _COMPLETION, release)
            for item in result['items']), result['next_cursor'], result['held'])
        require(raw == _response(sent, release, page, limit, cursor), 'ordinary_completion_read_reply')
        return page

    return read
