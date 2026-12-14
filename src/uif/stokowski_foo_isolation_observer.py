"""Bounded installer observations over process-owned Unix sockets."""
from dataclasses import asdict
import logging
import os
from time import monotonic
import secrets
import socket

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity, bind_control_systemd_identity
from .stokowski_foo_held_checkpoint import _CUSTODY
from .stokowski_foo_held_cutover import HeldReservation
from .stokowski_foo_writer_barrier import SuccessorSendReadback

_SCHEMA = 'uif.foo-isolation-observer/1'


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
    if read_successor is not None:
        # Observe both ends at every server checkpoint. No identity is shared
        # across checkpoints or connections, even for consecutive scope reads.
        from .stokowski_foo_accounting_owner import _bind_identity_batch
        server_pair = _bind_identity_batch((installer_unit, role_unit), 2)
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
        local, peer = server_pair() if server else (client(), installer())
        require(os.getresuid() == ((0 if server else role_uid),)*3 and local.pid == os.getpid()
                and local.pid != peer.pid and local.invocation != peer.invocation,
                'foo_isolation_observer_identity')
        return local, peer

    def serve(connection, raw):
        started = monotonic()
        local, peer = identities(True)
        require(connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM
                and connection.getsockname() == str(endpoint.path), 'foo_isolation_observer_endpoint')
        _peer_equals(connection, role_uid, peer.pid)
        value = decode(raw, limit=4096)
        require(type(value) is dict and raw == wire(request(value.get('kind'), value.get('nonce')))
                and identities(True) == (local, peer), 'foo_isolation_observer_request')
        # Authenticate the peer and request before the opening scope check.
        # A scope request returns this very observation. Check again before
        # returning the response, including for custody and resume reads.
        logging.getLogger(__name__).debug('observer authenticated role=%s kind=%s', role, value['kind'])
        scope = verify_writer_scope()
        require(scope is True, 'foo_isolation_observer_scope')
        kind = value['kind']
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
            result = typed(kind, scope)
        reply = wire(dict(schema=_SCHEMA, request_sha256=digest(value), installer=asdict(local),
                          role=asdict(peer), result=result))
        require(len(reply) <= 65536 and verify_writer_scope() is True
                and identities(True) == (local, peer),
                'foo_isolation_observer_changed')
        logging.getLogger(__name__).debug('observer role=%s kind=%s elapsed_ms=%.1f',
                                          role, kind, 1000*(monotonic()-started))
        return reply

    def read(kind):
        local, remote = identities(False)
        value = request(kind, secrets.token_hex(32))
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(5)
            conn.connect(str(endpoint.path))
            _peer_equals(conn, 0, remote.pid)
            conn.sendall(wire(value))
            conn.shutdown(socket.SHUT_WR)
            raw = _read_deadline(conn, 5, limit=65536)
        reply = decode(raw, limit=65536)
        require(type(reply) is dict and raw == wire(dict(schema=_SCHEMA, request_sha256=digest(value),
                installer=asdict(remote), role=asdict(local), result=reply.get('result')))
                and identities(False) == (local, remote), 'foo_isolation_observer_response')
        return typed(kind, reply['result'])

    def custody(issue_id):
        require(issue_id == custody_issue_id, 'foo_isolation_observer_issue')
        return read('custody')

    if resume_reader:
        return lambda: read('resume-evidence')
    return (serve if read_successor is not None else None,
            lambda: read('successor'), custody, lambda: read('scope'))
