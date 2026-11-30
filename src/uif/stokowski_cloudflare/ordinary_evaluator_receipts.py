"""Terminal no-write evaluator receipts from the enrolled local evaluator peer."""

from dataclasses import asdict, dataclass
import os
import socket

from ..effect_authority import pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from .native_composition import OrdinaryCompletionSignal, _retained_handoff_bytes, _retain_handoff_original
from .ordinary_guarded_evaluator import read_registered_guarded_profile
from .ordinary_owner_transport import _peer_equals, _read_deadline
from .ordinary_review_journal import ReviewCustody, _directory, _same_realm
from .ordinary_review_worker import ReviewEvaluationReceipt, ReviewEvaluationRequest

_SCHEMA = 'uif.guarded-evaluator-terminal/1'
_INTENT_SCHEMA = 'uif.ordinary-review-evaluation/1'
_LIMIT = 8192
_ACK = b'{"retained":true}'


@dataclass(frozen=True)
class GuardedEvaluatorReservation:
    """The enrolled guard's independently retained assignment of one runner ID."""

    request: ReviewEvaluationRequest
    evaluator_run_id: str

    def __post_init__(self):
        require(type(self.request) is ReviewEvaluationRequest,
                'ordinary_evaluator_receipt_request')
        token(self.evaluator_run_id)


def _connected(connection, peer_uid):
    require(type(connection) is socket.socket and connection.family == socket.AF_UNIX
            and connection.type == socket.SOCK_STREAM,
            'ordinary_evaluator_receipt_transport')
    _peer_equals(connection, peer_uid)


def _packet(binding, request, run_id, accepted):
    require(type(request) is ReviewEvaluationRequest and type(accepted) is bool,
            'ordinary_evaluator_receipt_terminal')
    return wire({'schema': _SCHEMA, 'binding_sha256': pinned_sha(binding),
                 'request': asdict(request), 'evaluator_run_id': token(run_id),
                 'accepted': accepted})


def publish_guarded_evaluator_terminal(connection, *, binding_sha256, reviewer_uid, receipt,
                                       timeout=5):
    """Send the enrolled evaluator's actual terminal event over its connected route.

    The installed evaluator invokes this only after authenticating its own
    authoritative terminal decision for this reservation. Neither an exit code
    nor untrusted model text is a terminal event. Retention ACK is not a verdict.
    """
    require(type(receipt) is ReviewEvaluationReceipt and type(reviewer_uid) is int
            and 0 < reviewer_uid < 2**32 - 1 and type(timeout) is int
            and 1 <= timeout <= 60, 'ordinary_evaluator_receipt_transport')
    with connection:
        connection.settimeout(timeout)
        _connected(connection, reviewer_uid)
        raw = _packet(binding_sha256, receipt.request, receipt.evaluator_run_id, receipt.accepted)
        require(len(raw) <= _LIMIT, 'ordinary_evaluator_receipt_size')
        connection.sendall(raw)
        connection.shutdown(socket.SHUT_WR)
        require(_read_deadline(connection, timeout) == _ACK,
                'ordinary_evaluator_receipt_not_retained')


def bind_guarded_evaluator_receipts(*, custody, profile_sha256, binding_sha256,
                                    evaluator_uid, resolve_reserved, timeout=5):
    """Return evaluator-facing ingress and reviewer-side exact-original observer.

    Enrolled maintenance supplies the protected route, evaluator peer UID and
    a read-only resolver for the guard's retained request and runner ID.
    The ingress also checks the worker-owned immutable intent in custody
    before persisting a receipt. No endpoint, role or run is created.
    """
    profile = read_registered_guarded_profile(custody, profile_sha256)
    binding = pinned_sha(binding_sha256)
    require(type(custody) is ReviewCustody and callable(resolve_reserved)
            and type(evaluator_uid) is int and 0 < evaluator_uid < 2**32 - 1
            and evaluator_uid != custody.native_uid
            and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_evaluator_receipt_binding')

    def reservation(request, fd):
        require(type(request) is ReviewEvaluationRequest
                and type(request.signal) is OrdinaryCompletionSignal
                and request.reviewer == custody.reviewer
                and request.evaluator_profile_sha256 == profile.fingerprint()
                and os.geteuid() == custody.reviewer_uid,
                'ordinary_evaluator_receipt_request')
        _same_realm(custody, request.signal)
        pinned_sha(request.evidence_sha256)
        expected_id = digest({'schema': 'uif.ordinary-review-run/1',
                              'signal': asdict(request.signal)})
        require(request.original_id == expected_id, 'ordinary_evaluator_receipt_request')
        try:
            intent = _retained_handoff_bytes(fd, expected_id + '.evaluation-intent', _LIMIT)
        except FileNotFoundError:
            return None
        require(intent == wire({'schema': _INTENT_SCHEMA, 'request': asdict(request)}),
                'ordinary_evaluator_receipt_intent')
        return expected_id + '.evaluator-terminal'

    def decode_terminal(raw, guarded):
        request = guarded.request
        val = decode(raw, limit=_LIMIT)
        require(type(val) is dict and val.keys() == {
            'schema', 'binding_sha256', 'request', 'evaluator_run_id', 'accepted',
        } and val['schema'] == _SCHEMA and val['binding_sha256'] == binding
                and val['request'] == asdict(request) and type(val['accepted']) is bool
                and val['evaluator_run_id'] == guarded.evaluator_run_id
                and raw == _packet(binding, request, val['evaluator_run_id'], val['accepted']),
                'ordinary_evaluator_receipt_mismatch')
        return ReviewEvaluationReceipt(request, val['evaluator_run_id'], val['accepted'])

    def serve(connection):
        with connection:
            _connected(connection, evaluator_uid)
            raw = _read_deadline(connection, timeout)
            val = decode(raw, limit=_LIMIT)
            require(type(val) is dict and type(val.get('request')) is dict,
                    'ordinary_evaluator_receipt_request')
            original_id = pinned_sha(val['request'].get('original_id'))
            guarded = resolve_reserved(original_id)
            require(type(guarded) is GuardedEvaluatorReservation
                    and guarded.request.original_id == original_id,
                    'ordinary_evaluator_receipt_request')
            request = guarded.request
            decode_terminal(raw, guarded)
            fd = _directory(custody)
            try:
                name = reservation(request, fd)
                require(name is not None, 'ordinary_evaluator_receipt_unreserved')
                _retain_handoff_original(custody.directory, name, raw, _LIMIT)
                require(_retained_handoff_bytes(fd, name, _LIMIT) == raw,
                        'ordinary_evaluator_receipt_changed')
            finally:
                os.close(fd)
            connection.sendall(_ACK)

    def observe(request):
        fd = _directory(custody)
        try:
            name = reservation(request, fd)
            if name is None:
                return None
            try:
                raw = _retained_handoff_bytes(fd, name, _LIMIT)
            except FileNotFoundError:
                return None
            guarded = resolve_reserved(request.original_id)
            require(type(guarded) is GuardedEvaluatorReservation and guarded.request == request,
                    'ordinary_evaluator_receipt_request')
            return decode_terminal(raw, guarded)
        finally:
            os.close(fd)

    return serve, observe
