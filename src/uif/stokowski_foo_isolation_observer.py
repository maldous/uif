"""Bounded installer observations over process-owned Unix sockets."""
from dataclasses import asdict
import json
import logging
import os
import secrets
import socket
import time

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_diagnostics import record_diagnostic
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity, bind_control_systemd_identity
from .stokowski_foo_held_checkpoint import _CUSTODY
from .stokowski_foo_held_cutover import HeldReservation
from .stokowski_foo_writer_barrier import SuccessorSendReadback

_SCHEMA = 'uif.foo-isolation-observer/1'
_LOG = logging.getLogger('uif.native.observer.terminal')
_SERVER_LOG = logging.getLogger(__name__)
_IO_WAIT = 5
_TERMINAL_HOLDS = frozenset({
    'observer_reentrant_workspace_read', 'foo_isolation_observer_scope',
    'foo_isolation_observer_changed', 'foo_isolation_observer_result',
    'foo_isolation_observer_response', 'foo_isolation_observer_identity',
    'foo_isolation_observer_request', 'foo_isolation_observer_endpoint',
    'foo_isolation_resume_evidence', 'empty_response',
})


def _terminal_logger(direction):
    """Keep client logging unchanged; use the configured server route only if needed."""
    if direction == 'server' and not _LOG.isEnabledFor(logging.INFO):
        if _SERVER_LOG.isEnabledFor(logging.INFO):
            return _SERVER_LOG
    return _LOG


def _terminal(*, direction, role, kind, operation, request_sha256, started, error=None):
    """One redacted terminal observation for either end of one read."""
    try:
        if error is None:
            outcome, reason = 'authenticated', 'response_verified'
        elif isinstance(error, (socket.timeout, TimeoutError)):
            outcome, reason = 'timeout', 'socket_deadline'
        elif isinstance(error, OSError):
            outcome, reason = 'unavailable', 'socket_unavailable'
        elif isinstance(error, Hold):
            code = error.args[0] if len(error.args) == 1 and type(error.args[0]) is str else ''
            outcome, reason = 'hold', code if code in _TERMINAL_HOLDS else 'authenticated_refusal'
        else:
            outcome, reason = 'unavailable', 'unexpected_local_failure'
        if (direction not in {'server', 'client'}
                or role not in {'native', 'control', 'source', 'probe'}
                or kind not in {'successor', 'scope', 'custody', 'resume-evidence'}
                or type(operation) is not str or len(operation) != 64
                or request_sha256 is not None and (type(request_sha256) is not str
                                                    or len(request_sha256) != 64)):
            return
        event = {'event': 'foo_isolation_observer_terminal', 'direction': direction,
                 'role': role, 'kind': kind,
                 'operation': operation[:16], 'outcome': outcome, 'reason': reason,
                 'elapsed_ms': min(2147483647, max(0, round((time.monotonic() - started) * 1000)))}
        if request_sha256 is not None:
            event['request_sha256'] = request_sha256[:16]
        _terminal_logger(direction).info('%s', json.dumps(event, sort_keys=True, separators=(',', ':')))
    except Exception:
        pass


def _diagnostic(*, operation, outcome, reason, started):
    """Emit a bounded observer result without affecting the authenticated path."""
    try:
        record_diagnostic('native', 'observer', outcome, reason, started,
                          operation=operation)
    except Exception:
        pass


def _refusal(exc):
    """Map the existing bounded errors to non-sensitive, stable diagnostic codes."""
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return 'timeout', 'socket_deadline'
    if isinstance(exc, OSError):
        return 'unavailable', 'socket_unavailable'
    if not isinstance(exc, Hold):
        return 'unavailable', 'unexpected_local_failure'
    code = exc.args[0] if len(exc.args) == 1 and type(exc.args[0]) is str else ''
    if code == 'ordinary_owner_transport_timeout':
        return 'timeout', 'transport_deadline'
    if code in {'invalid_json', 'input_size', 'duplicate_json_key', 'object_required',
                'nonfinite_json'}:
        return 'invalid_response', 'response_encoding'
    if code == 'ordinary_owner_transport_peer':
        return 'hold', 'peer_identity_mismatch'
    if code == 'foo_isolation_observer_response':
        return 'hold', 'response_authentication_refused'
    if code == 'foo_isolation_observer_result':
        return 'hold', 'typed_response_refused'
    if code == 'foo_isolation_observer_identity':
        return 'hold', 'local_identity_refused'
    return 'hold', 'authenticated_refusal'


def _read_peer_bound(connection, *, limit, unchanged):
    """Read one bounded response; receive idleness only rechecks identity."""
    require(callable(unchanged) and type(limit) is int and 0 < limit <= 65536,
            'foo_isolation_observer_transport')
    out = bytearray()
    while len(out) <= limit:
        require(unchanged() is True, 'foo_isolation_observer_changed')
        connection.settimeout(_IO_WAIT)
        try:
            chunk = connection.recv(min(4096, limit + 1 - len(out)))
        except socket.timeout:
            require(unchanged() is True, 'foo_isolation_observer_changed')
            continue
        if not chunk:
            return bytes(out)
        out.extend(chunk)
    require(False, 'foo_isolation_observer_response_size')


def bind_isolation_observer(*, endpoint, operation_sha256, binding_sha256, role, role_unit,
                            role_uid, installer_unit, custody_issue_id, read_successor=None,
                            read_custody=None, verify_writer_scope=None, read_resume=None, resume_reader=False):
    """Use enrolled readers on the server only. Clients send locators, never evidence."""
    ports = (read_successor, read_custody, verify_writer_scope)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == 0
            and type(role) is str and role and type(role_uid) is int and role_uid >= 0
            and role_unit != installer_unit and type(custody_issue_id) is str and custody_issue_id
            and type(resume_reader) is bool
            and (not resume_reader or role == 'native' and read_successor is None)
            and (read_resume is None or role == 'native' and callable(read_resume) and callable(read_successor))
            and (all(p is None for p in ports) or all(callable(p) for p in ports)),
            'foo_isolation_observer_binding')
    installer = bind_control_systemd_identity(installer_unit)
    client = bind_control_systemd_identity(role_unit)
    pinned_sha(operation_sha256)
    pinned_sha(binding_sha256)

    def request(kind, nonce):
        require(kind in ('successor', 'scope') or role == 'native' and
                (kind == 'custody' or kind == 'resume-evidence' and (resume_reader or read_resume is not None)),
                'foo_isolation_observer_kind')
        return dict(schema=_SCHEMA, operation_sha256=operation_sha256, binding_sha256=binding_sha256,
                    role=role, kind=kind, nonce=pinned_sha(nonce))

    def typed(kind, value):
        if kind == 'resume-evidence':
            require(type(value) is dict and set(value) == {'entry_sha256','reservations'}
                    and type(value['reservations']) is list and value['reservations']
                    and all(type(r) is dict and set(r) == {'fence_sha256','claim_sha256',
                            'journals_sha256','replay_fence_sha256'} for r in value['reservations']),
                    'foo_isolation_resume_evidence')
            rows = tuple(HeldReservation(**r) for r in value['reservations'])
            require(tuple(r.fence_sha256 for r in rows) == tuple(sorted({r.fence_sha256 for r in rows})),
                    'foo_isolation_resume_evidence')
            return pinned_sha(value['entry_sha256']),rows
        if kind == 'successor':
            require(type(value) is dict and set(value) == {'operation_sha256', 'selection_sha256',
                'release_sha256', 'identity', 'paused_projects', 'reservations'}
                and value['operation_sha256'] == operation_sha256
                and type(value['identity']) is dict and set(value['identity']) == {'pid','invocation'}
                and type(value['paused_projects']) is list and type(value['reservations']) is list
                and all(type(r) is dict and set(r) == {'fence_sha256', 'claim_sha256',
                    'journals_sha256', 'replay_fence_sha256'} for r in value['reservations']),
                'foo_isolation_observer_result')
            return SuccessorSendReadback(value['operation_sha256'], value['selection_sha256'],
                value['release_sha256'], ControlProcessIdentity(**value['identity']),
                tuple(value['paused_projects']), tuple(HeldReservation(**r) for r in value['reservations']))
        if kind == 'custody':
            require(type(value) is dict and set(value) == set(_CUSTODY)
                    and all(pinned_sha(v) for v in value.values()), 'foo_isolation_observer_result')
        else:
            require(value is True, 'foo_isolation_observer_result')
        return value

    def identities(server):
        local, peer = (installer(), client()) if server else (client(), installer())
        require(os.getresuid() == ((0 if server else role_uid),)*3 and local.pid == os.getpid()
                and local.pid != peer.pid and local.invocation != peer.invocation,
                'foo_isolation_observer_identity')
        return local, peer

    def serve(connection, raw):
        started, kind, request_sha256 = time.monotonic(), 'scope', None
        try:
            local, peer = identities(True)
            require(connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM
                    and connection.getsockname() == str(endpoint.path), 'foo_isolation_observer_endpoint')
            _peer_equals(connection, role_uid, peer.pid)
            value = decode(raw, limit=4096)
            require(type(value) is dict and raw == wire(request(value.get('kind'), value.get('nonce')))
                    and identities(True) == (local, peer), 'foo_isolation_observer_request')
            kind, request_sha256 = value['kind'], digest(value)
            if kind == 'successor':
                row = read_successor()
                require(type(row) is SuccessorSendReadback and row.operation_sha256 == operation_sha256,
                        'foo_isolation_observer_result')
                result = asdict(row)
            elif kind == 'resume-evidence':
                pin,rows = read_resume()
                require(type(rows) is tuple and all(type(r) is HeldReservation for r in rows),
                        'foo_isolation_resume_evidence')
                result = dict(entry_sha256=pin,reservations=[asdict(r) for r in rows])
                typed(kind,result)
            elif kind == 'custody':
                result = typed(kind, read_custody(custody_issue_id))
            else:
                result = typed(kind, verify_writer_scope())
            reply = wire(dict(schema=_SCHEMA, request_sha256=request_sha256, installer=asdict(local),
                              role=asdict(peer), result=result))
            require(len(reply) <= 65536 and identities(True) == (local, peer),
                    'foo_isolation_observer_changed')
        except Exception as exc:
            _terminal(direction='server', role=role, kind=kind, operation=operation_sha256, request_sha256=request_sha256,
                      started=started, error=exc)
            raise
        _terminal(direction='server', role=role, kind=kind, operation=operation_sha256, request_sha256=request_sha256,
                  started=started)
        return reply

    def read(kind):
        started = time.monotonic()
        recorded = False
        request_sha256 = None
        try:
            local, remote = identities(False)
            value = request(kind, secrets.token_hex(32))
            request_sha256 = digest(value)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.connect(str(endpoint.path))
                _peer_equals(conn, 0, remote.pid)
                require(identities(False) == (local, remote), 'foo_isolation_observer_changed')
                conn.sendall(wire(value))
                conn.shutdown(socket.SHUT_WR)
                # Only the receive loop has an idle cadence; connection and
                # exact request submission have no elapsed-time verdict.
                conn.settimeout(_IO_WAIT)
                raw = _read_peer_bound(conn, limit=65536,
                                       unchanged=lambda: identities(False) == (local, remote))
            if raw == b'':
                _diagnostic(operation=operation_sha256, outcome='eof', reason='empty_response',
                            started=started)
                recorded = True
                require(False, 'empty_response')
            reply = decode(raw, limit=65536)
            require(type(reply) is dict and raw == wire(dict(schema=_SCHEMA, request_sha256=request_sha256,
                    installer=asdict(remote), role=asdict(local), result=reply.get('result')))
                    and identities(False) == (local, remote), 'foo_isolation_observer_response')
            result = typed(kind, reply['result'])
        except Exception as exc:
            if not recorded:
                outcome, reason = _refusal(exc)
                _diagnostic(operation=operation_sha256, outcome=outcome, reason=reason,
                            started=started)
            _terminal(direction='client', role=role, kind=kind, operation=operation_sha256, request_sha256=request_sha256,
                      started=started, error=exc)
            raise
        _diagnostic(operation=operation_sha256, outcome='authenticated',
                    reason='response_verified', started=started)
        _terminal(direction='client', role=role, kind=kind, operation=operation_sha256, request_sha256=request_sha256,
                  started=started)
        return result

    def custody(issue_id):
        require(issue_id == custody_issue_id, 'foo_isolation_observer_issue')
        return read('custody')

    if resume_reader:
        return lambda: read('resume-evidence')
    return (serve if read_successor is not None else None,
            lambda: read('successor'), custody, lambda: read('scope'))
