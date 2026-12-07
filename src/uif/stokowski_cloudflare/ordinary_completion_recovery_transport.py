"""Authenticated Native readback of retained completion pages and originals."""

from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from dataclasses import asdict
from hashlib import sha256
import os
import socket

from ..effect_authority import Operation, pinned_sha
from ..handoff_store import Hold, decode, require, wire
from ..quota_handoff import token
from ..shared_issue_coordinator import _fence
from .ordinary_completion_recovery import CompletionRecoveryPage
from .ordinary_owner_transport import OwnerEndpoint, _COMPLETION, _hint, _packet, _peer_equals, _read_deadline, _uid
from .ordinary_review_evidence import ProtectedOrdinaryResult

_SCHEMA = 'uif.ordinary-completion-read/1'
_RESULT_SCHEMA = 'uif.ordinary-completion-result-read/1'
_LIMIT = 8192
_RESULT_LIMIT = 2 * 1024 * 1024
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


def _result_request(release, signal):
    notice = decode(_packet(_COMPLETION, release, signal), limit=_LIMIT)
    return wire({'schema': _RESULT_SCHEMA, 'notice': notice})


def _result_response(request, signal, result):
    fields = None
    if result is not None:
        require(type(result) is ProtectedOrdinaryResult and result.retained_signal == signal
                and type(result.intent_raw) is bytes and 0 < len(result.intent_raw) <= _LIMIT
                and type(result.result_raw) is bytes and 0 < len(result.result_raw) <= 256 * 1024
                and type(result.result_text) is str and len(result.result_text.encode()) <= 256 * 1024,
                'ordinary_completion_result_binding')
        operation = result.report_operation
        require((operation is None and result.report_disposition == 'suppressed')
                or (type(operation) is Operation and operation.fence == signal.fence
                    and result.report_disposition == 'exact-original-absent'),
                'ordinary_completion_result_report')
        fields = {'native_original_id': pinned_sha(result.native_original_id),
                  'intent': b64encode(result.intent_raw).decode('ascii'),
                  'result': b64encode(result.result_raw).decode('ascii'),
                  'text': result.result_text,
                  'report': asdict(operation) if operation is not None else None,
                  'report_disposition': result.report_disposition}
    raw = wire({'schema': _RESULT_SCHEMA, 'request_sha256': sha256(request).hexdigest(),
                'native_result': fields})
    require(len(raw) <= _RESULT_LIMIT, 'ordinary_completion_result_size')
    return raw


def bind_native_completion_page_ingress(*, native_uid, owner_uid, release_sha256, read_native,
                                       read_result=None, timeout=5):
    """Run under the enrolled Native role, with one allowed owner peer per inlet."""
    release = pinned_sha(release_sha256)
    require(_uid(native_uid) != _uid(owner_uid) and callable(read_native)
            and (read_result is None or callable(read_result))
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_completion_read_binding')

    def serve(sock):
        with sock:
            require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                    and sock.type == socket.SOCK_STREAM, 'ordinary_completion_read_role')
            _peer_equals(sock, owner_uid)
            raw = _read_deadline(sock, timeout)
            message = decode(raw, limit=_LIMIT)
            if message.get('schema') == _RESULT_SCHEMA:
                require(read_result is not None and message.keys() == {'schema', 'notice'},
                        'ordinary_completion_result_unavailable')
                signal = _hint(wire(message['notice']), _COMPLETION, release)
                require(raw == _result_request(release, signal), 'ordinary_completion_result_request')
                sock.sendall(_result_response(raw, signal, read_result(signal)))
                return
            require(type(message) is dict and message.keys() == {
                'schema','release_sha256','limit','cursor'
            }, 'ordinary_completion_read_request')
            limit, cursor = message['limit'], message['cursor']
            require(raw == _request(release, limit, cursor), 'ordinary_completion_read_request')
            sock.sendall(_response(raw, release, read_native(limit, cursor), limit, cursor))

    return serve


def bind_native_completion_result_ingress(*, native_uid, owner_uid, release_sha256, read_result,
                                          timeout=5):
    """Serve only exact retained-result reads to one independently enrolled peer.

    Unlike the page inlet, this deliberately has no completion-list protocol;
    the guard controller can obtain an exact current result but cannot use this
    endpoint to inspect or recover other Native queue state.
    """
    release = pinned_sha(release_sha256)
    require(_uid(native_uid) != _uid(owner_uid) and callable(read_result)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_completion_result_binding')

    def serve(sock):
        with sock:
            require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                    and sock.type == socket.SOCK_STREAM, 'ordinary_completion_result_role')
            _peer_equals(sock, owner_uid)
            raw = _read_deadline(sock, timeout)
            message = decode(raw, limit=_LIMIT)
            require(type(message) is dict and message.keys() == {'schema', 'notice'}
                    and message.get('schema') == _RESULT_SCHEMA,
                    'ordinary_completion_result_request')
            signal = _hint(wire(message['notice']), _COMPLETION, release)
            require(raw == _result_request(release, signal), 'ordinary_completion_result_request')
            sock.sendall(_result_response(raw, signal, read_result(signal)))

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


def bind_native_completion_result_client(*, endpoint, owner_uid, release_sha256, timeout=5, expected_pid=None):
    """Read the exact retained result from the enrolled Native peer."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(owner_uid)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_completion_result_binding')

    def read(signal):
        require(os.geteuid() == owner_uid, 'ordinary_completion_result_role')
        sent = _result_request(release, signal)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(endpoint.path))
            if expected_pid is None:
                _peer_equals(sock, endpoint.uid)
            else:
                _peer_equals(sock, endpoint.uid, expected_pid)
            sock.sendall(sent)
            sock.shutdown(socket.SHUT_WR)
            raw = _read_deadline(sock, timeout, limit=_RESULT_LIMIT)
        reply = decode(raw, limit=_RESULT_LIMIT)
        require(reply.keys() == {'schema', 'request_sha256', 'native_result'}
                and reply['request_sha256'] == sha256(sent).hexdigest(),
                'ordinary_completion_result_reply')
        fields = reply['native_result']
        result = None
        if fields is not None:
            try:
                report = fields['report']
                operation = Operation(**{**report, 'fence': _fence(report['fence'])}) if report else None
                result = ProtectedOrdinaryResult(signal, fields['native_original_id'],
                    b64decode(fields['intent'], validate=True), b64decode(fields['result'], validate=True),
                    fields['text'], operation, fields['report_disposition'])
            except (TypeError, KeyError, ValueError, Base64Error):
                raise Hold('ordinary_completion_result_reply') from None
        require(raw == _result_response(sent, signal, result), 'ordinary_completion_result_reply')
        return result

    return read
