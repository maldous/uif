"""UID-879 controller to UID-1000 Native Pool review bridge."""

from dataclasses import asdict
import os
import socket

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..shared_issue_coordinator import _fence
from .native_composition import OrdinaryCompletionSignal
from .ordinary_guarded_evaluator import PreparedGuardedEvaluation
from .ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .ordinary_review_worker import ReviewEvaluationRequest

_SCHEMA = 'uif.ordinary-pool-review/1'
_LIMIT = 64 * 1024


def _review(value):
    try:
        signal = value['signal']
        return ReviewEvaluationRequest(value['original_id'], value['evidence_sha256'],
            OrdinaryCompletionSignal(**{**signal, 'fence': _fence(signal['fence'])}),
            AuthorityIdentity(**value['reviewer']), value['evaluator_profile_sha256'])
    except (KeyError, TypeError, ValueError):
        require(False, 'ordinary_pool_review_transport_request')


def _prepared(value):
    try:
        result = PreparedGuardedEvaluation(_review(value['evaluation']), value['reviewer_uid'],
            value['guard_sha256'], value['dropper_sha256'], value['runtime_sha256'],
            value['role_policy_sha256'], value['workspace'], value['directory'],
            value['runner_request'], value['runner_request_sha256'])
    except (KeyError, TypeError, ValueError):
        require(False, 'ordinary_pool_review_transport_prepared')
    require(value == asdict(result), 'ordinary_pool_review_transport_prepared')
    return result


def _terminal(value):
    require(type(value) is dict and set(value) == {
        'state', 'request_sha256', 'receipt_sha256', 'exit_code', 'terminal'},
        'ordinary_pool_review_transport_terminal')
    terminal = value['terminal']
    clean = (value.get('state') == 'exited-clean' and type(value.get('exit_code')) is int
             and type(terminal) is dict and terminal.get('state') == 'exited-clean'
             and terminal.get('exit_code') == value.get('exit_code'))
    refused = (value.get('state') == 'refused-before-fork' and value.get('exit_code') is None
               and type(terminal) is dict and terminal.get('state') == 'refused-before-fork'
               and terminal.get('exit_code') is None)
    require((clean or refused)
        and terminal.get('request') == pinned_sha(value['request_sha256'])
        and digest(terminal) == pinned_sha(value['receipt_sha256']),
        'ordinary_pool_review_transport_terminal')
    return value


def bind_native_pool_review_ingress(*, native_uid, controller_uid, release_sha256, profile_sha256,
                                    prepare, lookup, settle, timeout=10):
    """Native-owned prepare/Pool settlement; controller selects neither result nor path."""
    require(all(callable(item) for item in (prepare, lookup, settle))
            and (native_uid, controller_uid) == (1000, 879)
            and pinned_sha(release_sha256) == release_sha256
            and pinned_sha(profile_sha256) == profile_sha256,
            'ordinary_pool_review_transport_binding')
    def serve(connection):
        with connection:
            require(os.geteuid() == native_uid, 'ordinary_pool_review_transport_role')
            _peer_equals(connection, controller_uid)
            raw = _read_deadline(connection, timeout, limit=_LIMIT); body = decode(raw, limit=_LIMIT)
            require(raw == wire(body) and set(body) == {
                'schema','release_sha256','profile_sha256','action','request','terminal'},
                'ordinary_pool_review_transport_request')
            require(body['schema'] == _SCHEMA and body['release_sha256'] == release_sha256
                    and body['profile_sha256'] == profile_sha256, 'ordinary_pool_review_transport_pin')
            request = _review(body['request'])
            require(asdict(request) == body['request'] and request.evaluator_profile_sha256 == profile_sha256,
                    'ordinary_pool_review_transport_request')
            if body['action'] in ('prepare', 'lookup'):
                require(body['terminal'] is None, 'ordinary_pool_review_transport_request')
                lookup_only = body['action'] == 'lookup'
                prepared = lookup(request) if lookup_only else prepare(request)
                require((lookup_only and prepared is None)
                        or (type(prepared) is PreparedGuardedEvaluation and prepared.evaluation == request),
                        'ordinary_pool_review_transport_prepared')
                reply = {'schema': _SCHEMA, 'prepared': None if prepared is None else asdict(prepared), 'ack': None}
            else:
                require(body['action'] == 'settle', 'ordinary_pool_review_transport_request')
                settle(request, _terminal(body['terminal']))
                reply = {'schema':_SCHEMA, 'prepared':None, 'ack':'settled'}
            connection.sendall(wire(reply))
    return serve


def bind_native_pool_review_client(*, endpoint, controller_uid, native_uid, release_sha256,
                                   profile_sha256, timeout=10):
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == native_uid
            and (native_uid, controller_uid) == (1000, 879)
            and pinned_sha(release_sha256) == release_sha256
            and pinned_sha(profile_sha256) == profile_sha256,
            'ordinary_pool_review_transport_binding')
    def call(action, request, terminal=None):
        require(type(request) is ReviewEvaluationRequest and request.evaluator_profile_sha256 == profile_sha256
                and os.getuid() == os.geteuid() == controller_uid, 'ordinary_pool_review_transport_request')
        sent = wire({'schema':_SCHEMA, 'release_sha256':release_sha256, 'profile_sha256':profile_sha256,
                     'action':action, 'request':asdict(request), 'terminal':terminal})
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout); connection.connect(str(endpoint.path)); _peer_equals(connection, native_uid)
            connection.sendall(sent); connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
        reply = decode(raw, limit=_LIMIT)
        require(raw == wire(reply) and set(reply) == {'schema','prepared','ack'} and reply['schema'] == _SCHEMA,
                'ordinary_pool_review_transport_reply')
        return reply
    def prepare(request):
        reply = call('prepare', request)
        prepared = _prepared(reply['prepared'])
        require(reply['ack'] is None and prepared.evaluation == request, 'ordinary_pool_review_transport_reply')
        return prepared

    def lookup(request):
        reply = call('lookup', request)
        prepared = None if reply['prepared'] is None else _prepared(reply['prepared'])
        require(reply['ack'] is None and (prepared is None or prepared.evaluation == request),
                'ordinary_pool_review_transport_reply')
        return prepared

    def settle(request, terminal):
        reply = call('settle', request, _terminal(terminal))
        require(reply['ack'] == 'settled' and reply['prepared'] is None, 'ordinary_pool_review_transport_reply')

    return prepare, lookup, settle
