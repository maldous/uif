"""Read-only Native startup check against the coupled installer under exclusion.

The pinned launcher and installer independently load the same protected
checkpoint reference. The request contains only a locator. The server reads
the original Native capture and current owner inventories, never the proposed
projection. Neither endpoint changes a claim or creates an owner receipt.
"""
from dataclasses import asdict, dataclass
from collections.abc import Callable
import os
import re
from pathlib import Path
import secrets
import socket
from time import monotonic

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import _peer_equals
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.retained_retry_holds import bind_retained_startup
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_held_checkpoint import HeldNativeFailedCheckpoint, bind_foo_held_failed_verifier
from .stokowski_diagnostics import record_diagnostic

_SCHEMA = 'uif.foo-held-startup-read/1'
_LIMIT = 4096


_REFRESH_SECONDS = 5


def _frame(connection, role, identities, pair, uid, correlation, started, limit, exclusion=None):
    """One bounded frame. Quiet periods refresh the enrolled peer, never resend."""
    peer = pair[0] if role == 'native' else pair[1]
    data = bytearray()
    connection.settimeout(_REFRESH_SECONDS)
    while len(data) <= limit:
        try:
            chunk = connection.recv(limit + 1 - len(data))
        except socket.timeout as exc:
            record_diagnostic(role, 'held_read', 'timeout', 'reader_timeout', started,
                              operation=correlation, error=exc)
            require(pair == identities(), 'foo_held_startup_changed')
            _peer_equals(connection, uid, peer.pid)
            if exclusion is not None:
                require(exclusion() is True, 'foo_held_startup_changed')
            continue
        if not chunk:
            return bytes(data)
        data.extend(chunk)
    raise Hold('foo_held_startup_unverified')


def _failure(role, correlation, started, exc, reason):
    if isinstance(exc, BrokenPipeError):
        outcome, reason = 'unavailable', 'socket_unavailable'
    elif isinstance(exc, OSError):
        outcome, reason = 'unavailable', 'reader_unavailable'
    elif reason == 'evidence_missing':
        outcome = 'eof'
    elif reason == 'response_encoding':
        outcome = 'invalid_response'
    else:
        outcome = 'hold'
    record_diagnostic(role, 'held_read', outcome, reason, started,
                      operation=correlation, error=exc)


def _binding(path, pin):
    record = protected_record(path)
    require(type(record) is dict and set(record) == {
        'schema', 'operation_sha256', 'native_unit', 'native_uid', 'installer_unit',
        'socket', 'project', 'failed_sha256', 'retrying_sha256', 'settlements_sha256',
        'settlements', 'settlement_originals', 'predecessor_invocation'}
        and digest(record) == pinned_sha(pin)
        and record['schema'] == 'uif.foo-held-startup-checkpoint/2'
        and type(record['native_uid']) is int and record['native_uid'] > 0
        and record['installer_unit'] != record['native_unit']
        and record['project'] == 'UIF'
        and type(record['socket']) is str and Path(record['socket']).is_absolute()
        and '..' not in Path(record['socket']).parts
        and str(Path(record['socket'])) == record['socket']
        and type(record['predecessor_invocation']) is str
        and re.fullmatch('[0-9a-f]{32}', record['predecessor_invocation']),
        'foo_held_startup_enrollment')
    pinned_sha(record['operation_sha256'])
    pinned_sha(record['failed_sha256'])
    pinned_sha(record['retrying_sha256'])
    require(type(record['settlements']) is list and type(record['settlement_originals']) is list
            and digest(record['settlements']) == pinned_sha(record['settlements_sha256']),
            'foo_held_startup_settlements')
    installer = bind_control_systemd_identity(record['installer_unit'])
    native = bind_control_systemd_identity(record['native_unit'])

    def identities():
        require(wire(protected_record(path)) == wire(record), 'foo_held_startup_changed')
        left, right = installer(), native()
        require(left.pid != right.pid and right.invocation != record['predecessor_invocation'],
                'foo_held_startup_identity')
        return left, right
    return record, identities


def _request(pin, pair, nonce):
    installer, native = pair
    return dict(schema=_SCHEMA, checkpoint_sha256=pin, installer=asdict(installer),
                native=asdict(native), nonce=pinned_sha(nonce))


@dataclass(frozen=True)
class HeldStartupOwners:
    """Installer-local ports. Captures and current custody have distinct sources."""
    checkpoint_path: Path
    checkpoint_sha256: str
    read_captures: Callable
    read_custody: Callable

    def check(self, intent, state, verify_exclusion):
        record, _ = _binding(self.checkpoint_path, self.checkpoint_sha256)
        require(record['operation_sha256'] == intent.operation_sha256
                and record['predecessor_invocation'] == intent.predecessor_invocation
                and record['project'] in state.paused_projects, 'foo_held_startup_operation')
        require(state.settlements_sha256 == record['settlements_sha256'],
                'foo_held_startup_settlements')
        from .stokowski_foo_held_settlements import verify_settlements
        verify_settlements(record['settlements'], record['settlement_originals'], state.reservations)
        captures = _originals(record, self.read_captures, self.read_custody, verify_exclusion)
        if state.invocation != intent.predecessor_invocation:
            expected = digest(dict(operation_sha256=intent.operation_sha256, invocation=state.invocation,
                                   project=record['project'], failed_sha256=record['failed_sha256'],
                                   retrying_sha256=record['retrying_sha256']))
            require(state.retained_projection_sha256 == expected, 'foo_held_startup_projection')
        by_fence = {r.fence_sha256: r for r in state.reservations}
        for capture in captures:
            row = capture.row
            matched = by_fence.get(row['fence_sha256'])
            require(all(item['issue_id'] != row['issue_id'] and item['fence_sha256'] != row['fence_sha256']
                        for item in record['settlement_originals']), 'foo_held_startup_overlap')
            require(matched is not None and matched.claim_sha256 == row['claim_sha256']
                    and matched.journals_sha256 == row['journal_sha256']
                    and matched.replay_fence_sha256 == row['replay_fence_sha256'],
                    'foo_held_startup_custody')

    def bind(self, intent, verify_exclusion):
        return bind_held_startup_read(checkpoint_path=self.checkpoint_path,
            checkpoint_sha256=self.checkpoint_sha256, operation_sha256=intent.operation_sha256,
            read_captures=self.read_captures, read_custody=self.read_custody,
            verify_exclusion=verify_exclusion)


def _originals(record, read_captures, read_custody, verify_exclusion):
    require(callable(read_captures) and callable(read_custody) and read_captures is not read_custody
            and verify_exclusion() is True, 'foo_held_startup_exclusion')
    captures = read_captures(record['predecessor_invocation'])
    require(type(captures) is tuple and captures
            and all(type(c) is HeldNativeFailedCheckpoint and c.row['issue_identifier'].startswith('UIF-')
                    for c in captures)
            and [c.row['issue_id'] for c in captures] == sorted({c.row['issue_id'] for c in captures})
            and len({c.row['fence_sha256'] for c in captures}) == len(captures)
            and digest([c.row for c in captures]) == record['failed_sha256'],
            'foo_held_startup_original')
    for capture in captures:
        key = capture.row['issue_id']
        bind_foo_held_failed_verifier(capture, read_custody=lambda k=key: read_custody(k),
                                       verify_exclusion=verify_exclusion)(dict(capture.row))
    require(digest([c.row for c in read_captures(record['predecessor_invocation'])])
            == digest([c.row for c in captures]) == record['failed_sha256']
            and verify_exclusion() is True, 'foo_held_startup_changed')
    return captures


def bind_held_startup_read(*, checkpoint_path, checkpoint_sha256, operation_sha256,
                           read_captures, read_custody, verify_exclusion):
    """Installer side of the bounded startup read, for one live operation.

    read_captures reads the retained predecessor owner checkpoint, in capture
    order. read_custody independently resolves that original against the
    current claim, journal, replay fence, owner and workspace. verify_exclusion
    checks the existing installer and effect exclusion through the entire read.
    """
    record, identities = _binding(checkpoint_path, checkpoint_sha256)
    require(record['operation_sha256'] == pinned_sha(operation_sha256)
            and all(callable(p) for p in (read_captures, read_custody, verify_exclusion))
            and read_captures is not read_custody, 'foo_held_startup_operation')

    return _startup_server(record, identities, checkpoint_sha256, verify_exclusion,
        lambda pair: _originals(record, read_captures, read_custody, verify_exclusion))


def _startup_server(record, identities, checkpoint_sha256, verify_exclusion, check_original):
    def serve(connection):
        started = monotonic()
        correlation = record['operation_sha256']
        reason = 'peer_identity_mismatch'
        try:
            with connection:
                pair = identities()
                require(os.geteuid() == 0 and pair[0].pid == os.getpid()
                        and connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM
                        and connection.getsockname() == record['socket'], 'foo_held_startup_server')
                _peer_equals(connection, record['native_uid'], pair[1].pid)
                reason = 'response_encoding'
                raw = _frame(connection, 'installer', identities, pair, record['native_uid'],
                             correlation, started, _LIMIT, verify_exclusion)
                if not raw:
                    reason = 'evidence_missing'
                    raise Hold('foo_held_startup_request')
                packet = decode(raw, limit=_LIMIT)
                require(type(packet) is dict and raw == wire(_request(checkpoint_sha256, pair, packet.get('nonce')))
                        and verify_exclusion() is True, 'foo_held_startup_request')
                correlation = digest(packet)
                reason = 'response_authentication_refused'
                check_original(pair)
                reason = 'peer_identity_mismatch'
                require(pair == identities() and verify_exclusion() is True,
                        'foo_held_startup_changed')
                connection.settimeout(None)
                connection.sendall(wire(dict(schema=_SCHEMA, request_sha256=digest(packet),
                                             failed_sha256=record['failed_sha256'],
                                             retrying_sha256=record['retrying_sha256'])))
                record_diagnostic('installer', 'held_read', 'observed', 'response_verified',
                                  started, operation=correlation)
        except Exception as error:
            _failure('installer', correlation, started, error, reason)
            raise

    return serve


def bind_verified_held_startup(path, expected_sha256, *, checkpoint_path, checkpoint_sha256):
    """Bind the existing cold Native callback to the installer's verified read."""
    record, identities = _binding(checkpoint_path, checkpoint_sha256)
    profile = protected_record(path)
    retries = profile.get('retrying') if type(profile) is dict else None
    require(type(profile) is dict and profile.get('schema') == 'uif.native-retained-startup/2'
            and profile.get('project') == record['project']
            and profile.get('checkpoint_sha256') == checkpoint_sha256
            and digest(profile) == pinned_sha(expected_sha256)
            and digest(profile.get('failed')) == record['failed_sha256']
            and type(retries) is list and bool(retries)
            and all(type(row) is dict and type(row.get('issue_id')) is str for row in retries)
            and digest(sorted(retries, key=lambda row: row['issue_id'])) == record['retrying_sha256']
            and Path(checkpoint_path) != Path(path), 'foo_held_startup_profile')

    def verified(row):
        require(os.getuid() == os.geteuid() == record['native_uid']
                and wire(row) in [wire(item) for item in profile['failed']]
                and wire(protected_record(path)) == wire(profile), 'foo_held_startup_native')
        _confirm_startup(record, identities, checkpoint_sha256, path, profile)
        return True

    return bind_retained_startup(path, expected_sha256, verify_failed=verified)



def _confirm_startup(record, identities, checkpoint_sha256, path, profile):
    started = monotonic()
    correlation = record['operation_sha256']
    reason = 'local_identity_refused'
    try:
        pair = identities()
        require(pair[1].pid == os.getpid(), 'foo_held_startup_native')
        packet = _request(checkpoint_sha256, pair, secrets.token_hex(32))
        correlation = digest(packet)
        expected = wire(dict(schema=_SCHEMA, request_sha256=correlation,
                             failed_sha256=record['failed_sha256'],
                             retrying_sha256=record['retrying_sha256']))
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(None)
            connection.connect(record['socket'])
            reason = 'peer_identity_mismatch'
            _peer_equals(connection, 0, pair[0].pid)
            connection.sendall(wire(packet))
            connection.shutdown(socket.SHUT_WR)
            raw = _frame(connection, 'native', identities, pair, 0,
                         correlation, started, len(expected))
        if len(raw) < len(expected):
            reason = 'evidence_missing'
            raise Hold('foo_held_startup_unverified_eof')
        reason = 'response_authentication_refused'
        require(raw == expected, 'foo_held_startup_unverified')
        reason = 'peer_identity_mismatch'
        require(pair == identities(), 'foo_held_startup_unverified')
        reason = 'local_identity_refused'
        require(wire(protected_record(path)) == wire(profile), 'foo_held_startup_unverified')
    except Exception as error:
        _failure('native', correlation, started, error, reason)
        raise
    record_diagnostic('native', 'held_read', 'authenticated', 'response_verified',
                      started, operation=correlation)
