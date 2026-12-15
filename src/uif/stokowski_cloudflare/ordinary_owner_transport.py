"""Bounded Linux transport for the existing owner actions, not an authority.

Install listeners only in their respective existing owner runtimes. The
launcher gets client endpoints, not the resolvers or Control credentials.
"""
import asyncio
from dataclasses import asdict, dataclass
from pathlib import Path
import socket
import struct
import time

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, decode, require, wire
from ..quota_handoff import token
from ..stokowski_diagnostics import record_diagnostic
from ..shared_issue_coordinator import _fence
from .launcher import OrdinaryAdmissionCandidate
from .native_composition import OrdinaryCompletionSignal

_LIMIT = 8192
_ACK = b'{"received":true}'
_ADMISSION = 'ordinary-admission'
_ADMISSION_BATCH = 'ordinary-admission-batch'
_ASSESS_ADMISSION = 'ordinary-admin-assess-admission'
ADMISSION_BATCH_LIMIT = 16
_COMPLETION = 'ordinary-completion'
_REVIEW = 'ordinary-independent-review'
REVIEWER_DECISION_WAKE = 'ordinary-reviewer-decision-wake'
CONTROL_OUTCOME_WAKE = 'ordinary-control-outcome-wake'
_SETTLEMENT_WAKE_TYPES = frozenset((REVIEWER_DECISION_WAKE, CONTROL_OUTCOME_WAKE))
_COMPLETION_SIGNAL_TYPES = frozenset((_COMPLETION, _REVIEW, *_SETTLEMENT_WAKE_TYPES))


def _transport_diagnostic(outcome, reason, started):
    """Bounded handoff observation; diagnostics never alter the transport result."""
    try:
        record_diagnostic('native', 'owner_transport', outcome, reason, started)
    except Exception:
        pass


def _transport_refusal(exc):
    """Map existing exceptions to literal, non-sensitive handoff observations."""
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
                'nonfinite_json', 'ordinary_owner_transport_no_receipt',
                'ordinary_owner_transport_request'}:
        return 'invalid_response', 'response_encoding'
    if code == 'ordinary_owner_transport_peer':
        return 'hold', 'peer_identity_mismatch'
    return 'hold', 'authenticated_refusal'
@dataclass(frozen=True)
class AssessAdmissionHint:
    """Locator only. Control resolves the independently protected approval."""
    issue_id: str
    scope_sha256: str
    attempt_id: str

    def __post_init__(self):
        from .ordinary_provisioning import _UUID

        require(type(self.issue_id) is str and _UUID.fullmatch(self.issue_id),
                'ordinary_admin_assess_issue')
        pinned_sha(self.scope_sha256)
        token(self.attempt_id)


_TYPES = {_ADMISSION: OrdinaryAdmissionCandidate, _ASSESS_ADMISSION: AssessAdmissionHint, _COMPLETION: OrdinaryCompletionSignal,
          _REVIEW: OrdinaryCompletionSignal,
          REVIEWER_DECISION_WAKE: OrdinaryCompletionSignal,
          CONTROL_OUTCOME_WAKE: OrdinaryCompletionSignal}


def _uid(value):
    require(type(value) is int and 0 <= value < 2**32-1, 'ordinary_owner_transport_peer')
    return value


def _peer_equals(connection, uid, pid=None):
    peer_pid, peer_uid, _ = struct.unpack('iII', connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('iII')))
    require(peer_uid == uid and (pid is None or peer_pid == pid),
            'ordinary_owner_transport_peer')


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
        if kind in _COMPLETION_SIGNAL_TYPES:
            fields = {**fields, 'fence': _fence(fields['fence'])}
        hint = _TYPES[kind](**fields)
        if kind in _COMPLETION_SIGNAL_TYPES:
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


def _admission_batch(release, hints):
    require(type(hints) is tuple and 0 < len(hints) <= ADMISSION_BATCH_LIMIT
            and all(type(hint) is OrdinaryAdmissionCandidate for hint in hints)
            and len({(hint.project, hint.issue_id) for hint in hints}) == len(hints),
            'ordinary_owner_transport_batch_shape')
    return wire({'kind': _ADMISSION_BATCH, 'release_sha256': release,
                 'hints': [asdict(hint) for hint in hints]})


def _batch_hints(body, record, release):
    require(record.keys() == {'kind', 'release_sha256', 'hints'}
            and record['release_sha256'] == release and type(record['hints']) is list
            and 0 < len(record['hints']) <= ADMISSION_BATCH_LIMIT
            and all(type(item) is dict for item in record['hints']),
            'ordinary_owner_transport_batch_scope')
    try:
        hints = tuple(OrdinaryAdmissionCandidate(**item) for item in record['hints'])
    except (TypeError, ValueError):
        raise Hold('ordinary_owner_transport_request') from None
    require(_admission_batch(release, hints) == body, 'ordinary_owner_transport_bytes')
    return hints


@dataclass(frozen=True)
class OwnerEndpoint:
    """From the existing protected release record, never from a request."""

    path: Path
    uid: int

    def __post_init__(self):
        require(isinstance(self.path, Path) and self.path.is_absolute()
                and '..' not in self.path.parts, 'ordinary_owner_transport_path')
        _uid(self.uid)


def _notify_body(endpoint, body, timeout):
    started = time.monotonic()
    recorded = False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            _peer_equals(connection, endpoint.uid)
            connection.sendall(body)
            connection.shutdown(socket.SHUT_WR)
            receipt = _read_deadline(connection, timeout)
        if receipt == b'':
            _transport_diagnostic('eof', 'empty_response', started)
            recorded = True
        require(receipt == _ACK, 'ordinary_owner_transport_no_receipt')
    except Exception as exc:
        if not recorded:
            _transport_diagnostic(*_transport_refusal(exc), started)
        raise
    _transport_diagnostic('authenticated', 'response_verified', started)
    # A transport ACK must never become a protected assignment or approval.


def _notify(endpoint, release, kind, hint, timeout):
    _notify_body(endpoint, _packet(kind, release, hint), timeout)


def settlement_wake_port(*, endpoint, release_sha256, kind, timeout=5):
    """Return a one-way advisory wake sender for one enrolled peer.

    A received transport acknowledgement proves only that the peer received a
    retained signal locator.  It is never an authority, decision, acceptance,
    or settlement acknowledgement.
    """
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and type(kind) is str
            and kind in _SETTLEMENT_WAKE_TYPES
            and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_settlement_wake_binding')

    def wake(signal):
        _notify(endpoint, release, kind, signal, timeout)

    return wake


def settlement_wake_ingress(*, kind, sender_uid, release_sha256, receive, timeout=5):
    """Return the authenticated owner inlet for an advisory settlement wake.

    The installed owner independently reads and verifies the protected
    original.  This bounded framing has no authority or acceptance effect.
    """
    release = pinned_sha(release_sha256)
    uid = _uid(sender_uid)
    require(type(kind) is str and kind in _SETTLEMENT_WAKE_TYPES and callable(receive)
            and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_settlement_wake_binding')

    def serve(connection):
        started = time.monotonic()
        recorded = False
        try:
            with connection:
                require(connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM,
                        'ordinary_owner_transport_socket')
                _peer_equals(connection, uid)
                body = _read_deadline(connection, timeout)
                if body == b'':
                    _transport_diagnostic('eof', 'empty_response', started)
                    recorded = True
                signal = _hint(body, kind, release)
                receive(signal)
                connection.sendall(_ACK)
        except Exception as exc:
            if not recorded:
                _transport_diagnostic(*_transport_refusal(exc), started)
            raise
        _transport_diagnostic('authenticated', 'response_verified', started)

    return serve


def native_owner_ports(*, admission, completion, release_sha256, timeout=5, reviewer=None,
                       admission_timeout=None, candidate_batch=False):
    """Client-only callbacks for the exact generated native launcher."""

    release = pinned_sha(release_sha256)
    admission_timeout = timeout if admission_timeout is None else admission_timeout
    require(type(admission) is type(completion) is OwnerEndpoint and admission.path != completion.path
            and type(timeout) is int and 1 <= timeout <= 60
            and type(admission_timeout) is int and 1 <= admission_timeout <= 60,
            'ordinary_owner_transport_binding')
    require(type(candidate_batch) is bool, 'ordinary_owner_transport_batch_binding')
    require(reviewer is None or (type(reviewer) is OwnerEndpoint
            and reviewer.path not in (admission.path, completion.path)
            and reviewer.uid not in (admission.uid, completion.uid)),
            'ordinary_owner_transport_review_independence')

    async def admit(hint):
        await asyncio.to_thread(_notify, admission, release, _ADMISSION, hint, admission_timeout)

    if candidate_batch:
        async def admit_batch(hints):
            body = _admission_batch(release, hints)
            await asyncio.to_thread(_notify_body, admission, body, admission_timeout)

        admit.batch = admit_batch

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


def request_assess_admission(*, endpoint, release_sha256, hint, timeout=50):
    """Notify the existing enrolled Control admission socket; never dispatch."""
    require(type(endpoint) is OwnerEndpoint and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_admin_assess_sender')
    _notify(endpoint, pinned_sha(release_sha256), _ASSESS_ADMISSION, hint, timeout)


def owner_ingress(*, kind, native_uid, release_sha256, receive, timeout=5, batch_consume=None,
                  assess_consume=None):
    """Serve one connected AF_UNIX stream from an existing owner listener.

    The existing mounted resolver supplies authority and independently
    verified inputs. This framing does not authorize the hinted operation.
    """
    release = pinned_sha(release_sha256)
    uid = _uid(native_uid)
    require(kind in {_ADMISSION, _COMPLETION, _REVIEW} and callable(receive)
            and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_owner_transport_binding')
    require(batch_consume is None or (kind == _ADMISSION and callable(batch_consume)),
            'ordinary_owner_transport_batch_binding')
    require(assess_consume is None or (kind == _ADMISSION and callable(assess_consume)),
            'ordinary_admin_assess_ingress')

    def serve(connection):
        started = time.monotonic()
        recorded = False
        try:
            with connection:
                require(connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM,
                        'ordinary_owner_transport_socket')
                _peer_equals(connection, uid)
                body = _read_deadline(connection, timeout)
                if body == b'':
                    _transport_diagnostic('eof', 'empty_response', started)
                    recorded = True
                record = decode(body, limit=_LIMIT) if (batch_consume or assess_consume) else None
                variant = record.get('kind') if type(record) is dict else None
                if assess_consume is not None and variant == _ASSESS_ADMISSION:
                    assess_consume(_hint(body, _ASSESS_ADMISSION, release))
                elif batch_consume is not None and variant == _ADMISSION_BATCH:
                    batch_consume(_batch_hints(body, record, release))
                else:
                    receive(_hint(body, kind, release))
                connection.sendall(_ACK)
        except Exception as exc:
            if not recorded:
                _transport_diagnostic(*_transport_refusal(exc), started)
            raise
        _transport_diagnostic('authenticated', 'response_verified', started)

    return serve
