"""Bounded read-only native placement observation for the enrolled Control peer."""
import os
import errno
from hashlib import sha256
import socket
from time import monotonic

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from ..stokowski_diagnostics import record_diagnostic
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_reconcile import WorkspaceAbsent
from .ordinary_owner_transport import OwnerEndpoint, _ADMISSION, _hint, _packet, _peer_equals, _uid
from .ordinary_provisioning_caller import ReviewedOrdinaryWorkspace

_SCHEMA = 'uif.ordinary-workspace-observation/1'
_LIMIT = 8192


def _diagnostic(outcome, reason, started, request=None):
    """Emit a redacted, request-correlated workspace-read observation.

    Only the digest of an already accepted exact request crosses this boundary;
    it is passed through the existing operation field so diagnostics retain no
    workspace, issue, credential, socket path, or exception payload.
    """
    try:
        operation = sha256(request).hexdigest() if type(request) is bytes else None
        record_diagnostic('ordinary', 'handoff', outcome, reason, started,
                          operation=operation)
    except Exception:
        pass


def _hold_reason(exc, *, client):
    """Map an existing typed refusal to one bounded diagnostic literal."""
    code = exc.args[0] if isinstance(exc, Hold) and len(exc.args) == 1 else None
    if code == 'ordinary_workspace_transport_request':
        return 'workspace_invalid_request'
    if code in {'ordinary_workspace_transport_scope', 'ordinary_workspace_transport_receipt',
                'ordinary_workspace_transport_disposition'}:
        return 'workspace_scope_refused'
    if code in {'ordinary_workspace_transport_binding', 'ordinary_workspace_transport_role'}:
        return 'workspace_local_refused'
    if code in {'ordinary_owner_transport_timeout'}:
        return 'workspace_socket_timeout'
    if code in {'ordinary_owner_transport_peer'}:
        return 'workspace_peer_refused'
    return 'workspace_client_refused' if client else 'workspace_server_refused'


def _read_peer_message(sock, *, timeout, peer_uid):
    """Read one authenticated message through idle peer checks.

    ``timeout`` is a liveness interval, not a response deadline. A quiet peer
    is re-authenticated and the same in-flight message continues; no read
    retry creates a second request. EOF and socket failure remain observations
    for the caller to classify.
    """
    output = bytearray()
    while len(output) <= _LIMIT:
        sock.settimeout(timeout)
        try:
            chunk = sock.recv(min(4096, _LIMIT + 1 - len(output)))
        except socket.timeout:
            _peer_equals(sock, peer_uid)
            continue
        if not chunk:
            return bytes(output)
        output.extend(chunk)
    raise Hold('ordinary_workspace_transport_size')


def _read_client_reply(sock, *, timeout, peer_uid):
    return _read_peer_message(sock, timeout=timeout, peer_uid=peer_uid)


def _read_server_request(sock, *, timeout, peer_uid):
    return _read_peer_message(sock, timeout=timeout, peer_uid=peer_uid)


def _connect_enrolled(sock, endpoint):
    """Start one local connection without mistaking a full backlog for success.

    No request exists until this returns. AF_UNIX EAGAIN/EWOULDBLOCK therefore
    remains a typed unavailable observation for the existing scheduler rather
    than an uncancellable local loop, a resend, or an SO_ERROR-based success.
    """
    sock.setblocking(False)
    try:
        result = sock.connect_ex(str(endpoint.path))
    finally:
        sock.setblocking(True)
    if result in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINPROGRESS, errno.EALREADY):
        raise Hold('ordinary_workspace_transport_connect_pending')
    if result not in (0, errno.EISCONN):
        raise OSError(result, os.strerror(result))
    _peer_equals(sock, endpoint.uid)


def _request(release, hint, pin):
    return wire({'schema': _SCHEMA,
                 'hint': decode(_packet(_ADMISSION, release, hint), limit=_LIMIT),
                 'workspace_sha256': pinned_sha(pin)})


def _response(request, hint, pin, observed):
    body = {'schema': _SCHEMA, 'request_sha256': sha256(request).hexdigest()}
    if observed is None:
        body.update(kind='unresolved')
    elif type(observed) is WorkspaceAbsent:
        require(observed == WorkspaceAbsent(hint, pin), 'ordinary_workspace_transport_scope')
        body.update(kind='absent')
    else:
        require(type(observed) is dict and observed.keys() == {'workspace', 'workspace_receipt_sha256'}
                and type(observed['workspace']) is dict and
                digest(observed['workspace']) == pinned_sha(observed['workspace_receipt_sha256']),
                'ordinary_workspace_transport_receipt')
        body.update(kind='retained', receipt=observed)
    raw = wire(body)
    require(len(raw) <= _LIMIT, 'ordinary_workspace_transport_size')
    return raw


def _validated_review(hint, reviewed):
    require(type(hint) is OrdinaryAdmissionCandidate and type(reviewed) is ReviewedOrdinaryWorkspace,
            'ordinary_workspace_transport_scope')
    plan = reviewed.plan
    require((plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256) ==
            (hint.project, hint.issue_id, hint.scope_sha256) and
            digest(reviewed.preimage()) == reviewed.approved_workspace_sha256,
            'ordinary_workspace_transport_scope')
    return reviewed.approved_workspace_sha256


def bind_native_workspace_read_client(*, endpoint, control_uid, release_sha256, timeout=5):
    """Return the Control-side observer; only the enrolled native peer supplies a result."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(control_uid)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_workspace_transport_binding')

    def observe(hint, reviewed):
        started, request, reported = monotonic(), None, False
        try:
            require(os.geteuid() == control_uid, 'ordinary_workspace_transport_role')
            pin = _validated_review(hint, reviewed)
            request = _request(release, hint, pin)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                _connect_enrolled(sock, endpoint)
                # The immutable request is sent once. Its response liveness is
                # handled below by same-peer idle checks, never a send deadline.
                sock.settimeout(None)
                sock.sendall(request)
                sock.shutdown(socket.SHUT_WR)
                raw = _read_client_reply(sock, timeout=timeout, peer_uid=endpoint.uid)
            if raw == b'':
                _diagnostic('eof', 'workspace_eof', started, request)
                reported = True
                raise Hold('ordinary_workspace_transport_eof')
            try:
                body = decode(raw, limit=_LIMIT)
            except Hold:
                if not reported:
                    _diagnostic('invalid_response', 'workspace_invalid_json', started, request)
                    reported = True
                raise
            require(type(body) is dict and body.get('request_sha256') == sha256(request).hexdigest(),
                    'ordinary_workspace_transport_scope')
            kind = body.get('kind')
            require(kind in ('unresolved','absent','retained'), 'ordinary_workspace_transport_disposition')
            observed = (None if kind == 'unresolved' else WorkspaceAbsent(hint, pin) if
                        kind == 'absent' else body.get('receipt'))
            require((kind != 'retained' or type(observed) is dict) and
                    raw == _response(request, hint, pin, observed), 'ordinary_workspace_transport_receipt')
        except Hold as exc:
            if exc.args == ('ordinary_workspace_transport_connect_pending',):
                _diagnostic('unavailable', 'workspace_connect_pending', started, request)
            elif exc.args != ('ordinary_workspace_transport_eof',) and not reported:
                _diagnostic('hold', _hold_reason(exc, client=True), started, request)
            raise
        except (OSError, socket.timeout):
            _diagnostic('unavailable', 'workspace_socket_error', started, request)
            raise
        _diagnostic('observed', {'unresolved': 'workspace_unknown', 'absent': 'workspace_absent',
                                 'retained': 'workspace_retained'}[kind], started, request)
        return observed

    return observe


def bind_native_workspace_read_ingress(*, native_uid, control_uid, release_sha256,
                                        resolve_reviewed, observe_native, evidence_ingress=None, timeout=5):
    """Read through the native custodian's exact resolver and original observer."""
    release = pinned_sha(release_sha256)
    require(_uid(native_uid) != _uid(control_uid) and callable(resolve_reviewed)
            and callable(observe_native) and (evidence_ingress is None or callable(evidence_ingress))
            and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_workspace_transport_binding')

    def serve(sock):
        started, request, reported = monotonic(), None, False
        with sock:
            try:
                require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                        and sock.type == socket.SOCK_STREAM, 'ordinary_workspace_transport_role')
                _peer_equals(sock, control_uid)
                raw = _read_server_request(sock, timeout=timeout, peer_uid=control_uid)
                if raw == b'':
                    _diagnostic('eof', 'workspace_eof', started)
                    reported = True
                    raise Hold('ordinary_workspace_transport_eof')
                try:
                    record = decode(raw, limit=_LIMIT)
                except Hold:
                    if not reported:
                        _diagnostic('invalid_response', 'workspace_invalid_json', started)
                        reported = True
                    raise
                # A routed evidence request is handled and diagnosed by its
                # concrete route (normally `_read_route`). Retain its digest
                # here for that route, but do not emit a duplicate wrapper
                # refusal before ordinary hint resolution.
                request = raw
                if evidence_ingress is not None:
                    try:
                        if evidence_ingress(sock, raw, record):
                            return
                    except (Hold, TimeoutError, OSError):
                        reported = True
                        raise
                require(type(record) is dict and record.keys() == {'schema','hint','workspace_sha256'}
                        and record['schema'] == _SCHEMA, 'ordinary_workspace_transport_request')
                hint = _hint(wire(record['hint']), _ADMISSION, release)
                try:
                    reviewed = resolve_reviewed(hint)
                except Hold:
                    _diagnostic('hold', 'workspace_resolve_refused', started, request)
                    reported = True
                    raise
                pin = _validated_review(hint, reviewed)
                require(raw == _request(release, hint, pin), 'ordinary_workspace_transport_scope')
                try:
                    observed = observe_native(hint, expected_workspace_sha256=pin)
                except Hold:
                    _diagnostic('hold', 'workspace_read_refused', started, request)
                    reported = True
                    raise
                sock.sendall(_response(raw, hint, pin, observed))
            except Hold as exc:
                if exc.args != ('ordinary_workspace_transport_eof',) and not reported:
                    _diagnostic('hold', _hold_reason(exc, client=False), started, request)
                raise
            except (OSError, socket.timeout):
                _diagnostic('unavailable', 'workspace_socket_error', started, request)
                raise
            _diagnostic('authenticated',
                        'workspace_unknown' if observed is None else 'workspace_absent' if
                        type(observed) is WorkspaceAbsent else 'workspace_retained',
                        started, request)

    return serve


def bind_evidenced_native_workspace_read(*, native_uid, control_uid, release_sha256,
                                         evidence, journal_root, workspace_roots, evidence_ingress=None,
                                         timeout=5):
    """Compose the enrolled native read-only mount without exposing a writer."""
    from .ordinary_admission_evidence import OrdinaryAdmissionEvidence
    from .ordinary_owner_runtime import bind_evidenced_workspace_observer

    require(type(evidence) is OrdinaryAdmissionEvidence, 'ordinary_workspace_transport_binding')
    roots = dict(workspace_roots)
    observe = bind_evidenced_workspace_observer(evidence=evidence, root=journal_root,
                                               workspace_roots=roots, classify_absence=True)
    return bind_native_workspace_read_ingress(native_uid=native_uid, control_uid=control_uid,
        release_sha256=release_sha256, timeout=timeout, observe_native=observe,
        resolve_reviewed=lambda hint: evidence.workspace_for_mount(hint, roots),
        evidence_ingress=evidence_ingress)
