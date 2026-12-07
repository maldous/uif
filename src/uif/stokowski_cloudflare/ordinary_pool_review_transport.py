"""UID-879 controller to UID-1000 Native Pool review bridge."""

import asyncio
from dataclasses import asdict
import os
import socket

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..native_model_adapter import TurnKey
from ..provider_pool import ProviderRoute
from ..shared_issue_coordinator import _fence
from .native_composition import OrdinaryCompletionSignal
from .ordinary_guarded_evaluator import PreparedGuardedEvaluation
from .ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .ordinary_review_worker import ReviewEvaluationRequest

_SCHEMA = 'uif.ordinary-pool-review/1'
_LIMIT = 64 * 1024
_CORE_LOOKUPS = {
    'core-lookup': 'lookup_core_review',
    'core-lookup-active': 'lookup_active_core_review',
    'core-lookup-retirement': 'retire_core_review',
}
_CORE_ACTIONS = {*_CORE_LOOKUPS, 'core-settle'}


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


def _core_request(value, profile_sha256):
    from ..stokowski_native_guarded_review import GuardedNativeReviewRequest

    try:
        request = GuardedNativeReviewRequest(**{**value, 'turn': TurnKey(**value['turn'])})
    except (KeyError, TypeError, ValueError):
        require(False, 'ordinary_pool_review_transport_core_request')
    require(asdict(request) == value and request.reviewer_profile_sha256 == profile_sha256
            and (request.turn.stage, request.turn.runner) == ('independent-review', 'codex'),
            'ordinary_pool_review_transport_core_request')
    return request


def _core_runner(value, request):
    original = request.original()
    require(type(value) is dict and set(value) == {
        'lease_id', 'launch_sha256', 'slot', 'workspace_key', 'role_policy_sha256',
    } and value['lease_id'] == 'ordinary-review-' + original
        and value['slot'] == digest({'schema':'uif-role-slot/2', 'lease_id':value['lease_id']})
        and value['workspace_key'] == 'ledger-' + digest({'original_id':original}),
        'ordinary_pool_review_transport_core_runner')
    pinned_sha(value['launch_sha256'])
    pinned_sha(value['role_policy_sha256'])
    return value


def _core_reply(body, action, request, owner, route):
    if action in _CORE_LOOKUPS:
        require(body['terminal'] is None, 'ordinary_pool_review_transport_core_request')
        reader = getattr(owner, _CORE_LOOKUPS[action])
        runner = reader(request, route=route)
        return {'schema':_SCHEMA, 'prepared':None if runner is None else _core_runner(runner, request), 'ack':None}
    owner.settle_core_review(request, _terminal(body['terminal']), route=route)
    return {'schema':_SCHEMA, 'prepared':None, 'ack':'settled'}


def _read_request(connection, controller_uid, release_sha256, profile_sha256, timeout):
    _peer_equals(connection, controller_uid)
    raw = _read_deadline(connection, timeout, limit=_LIMIT)
    body = decode(raw, limit=_LIMIT)
    require(raw == wire(body) and set(body) == {
        'schema','release_sha256','profile_sha256','action','request','terminal'},
        'ordinary_pool_review_transport_request')
    require(body['schema'] == _SCHEMA and body['release_sha256'] == release_sha256
            and body['profile_sha256'] == profile_sha256, 'ordinary_pool_review_transport_pin')
    return body


def bind_current_native_pool_review_ingress(*, release_sha256, profile_sha256, core_owner,
                                            core_route, timeout=10, enable_retirement=False):
    """Serve only the current Core owner's retained lookup and settlement."""
    from .ordinary_pool_owner_review import OrdinaryPoolReviewOwner

    require(type(core_owner) is OrdinaryPoolReviewOwner and type(core_route) is ProviderRoute
            and core_owner._core_route == core_route and core_owner.trust.owner_uid == 1000
            and core_owner.trust.profile_sha256 == pinned_sha(profile_sha256)
            and pinned_sha(release_sha256) == release_sha256 and type(enable_retirement) is bool,
            'ordinary_pool_review_transport_core_binding')

    async def serve(connection):
        with connection:
            require(os.getuid() == os.geteuid() == 1000, 'ordinary_pool_review_transport_role')
            body = await asyncio.to_thread(_read_request, connection, 879, release_sha256, profile_sha256, timeout)
            action = body['action']
            require(type(action) is str and action in _CORE_ACTIONS, 'ordinary_pool_review_transport_core_action')
            require(action != 'core-lookup-retirement' or enable_retirement,
                    'ordinary_pool_review_transport_retirement_not_enrolled')
            request = _core_request(body['request'], profile_sha256)
            # The owner and its fences are shared with the running Core loop.
            # Only socket I/O belongs in the helper thread.
            reply = _core_reply(body, action, request, core_owner, core_route)
            await asyncio.to_thread(connection.sendall, wire(reply))

    return serve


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
            body = _read_request(connection, controller_uid, release_sha256, profile_sha256, timeout)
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


def _bind_review_pool_client(*, endpoint, controller_uid, native_uid, release_sha256,
                             profile_sha256, timeout, expected_pid=None):
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == native_uid
            and (native_uid, controller_uid) == (1000, 879)
            and pinned_sha(release_sha256) == release_sha256
            and pinned_sha(profile_sha256) == profile_sha256,
            'ordinary_pool_review_transport_binding')
    def call(action, request, terminal=None):
        require(os.getuid() == os.geteuid() == controller_uid, 'ordinary_pool_review_transport_request')
        sent = wire({'schema':_SCHEMA, 'release_sha256':release_sha256, 'profile_sha256':profile_sha256,
                     'action':action, 'request':request, 'terminal':terminal})
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            if expected_pid is None:
                _peer_equals(connection, native_uid)
            else:
                _peer_equals(connection, native_uid, expected_pid)
            connection.sendall(sent); connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
        reply = decode(raw, limit=_LIMIT)
        require(raw == wire(reply) and set(reply) == {'schema','prepared','ack'} and reply['schema'] == _SCHEMA,
                'ordinary_pool_review_transport_reply')
        return reply
    return call


def bind_native_pool_review_client(*, endpoint, controller_uid, native_uid, release_sha256,
                                   profile_sha256, timeout=10, expected_pid=None):
    send = _bind_review_pool_client(endpoint=endpoint, controller_uid=controller_uid, native_uid=native_uid,
                                    release_sha256=release_sha256, profile_sha256=profile_sha256, timeout=timeout,
                                    expected_pid=expected_pid)

    def call(action, request, terminal=None):
        require(type(request) is ReviewEvaluationRequest and request.evaluator_profile_sha256 == profile_sha256,
                'ordinary_pool_review_transport_request')
        return send(action, asdict(request), terminal)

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


def bind_current_native_pool_review_client(*, endpoint, controller_uid, native_uid, release_sha256,
                                           profile_sha256, timeout=10, include_active=False, include_retirement=False):
    """Let UID 879 read an owner-prepared current slot and settle its typed terminal."""
    from ..stokowski_native_guarded_review import GuardedNativeReviewRequest

    require(type(include_active) is bool and type(include_retirement) is bool
            and (not include_retirement or include_active), 'ordinary_pool_review_transport_core_binding')
    send = _bind_review_pool_client(endpoint=endpoint, controller_uid=controller_uid, native_uid=native_uid,
                                    release_sha256=release_sha256, profile_sha256=profile_sha256, timeout=timeout)

    def call(action, request, terminal=None):
        require(type(request) is GuardedNativeReviewRequest, 'ordinary_pool_review_transport_core_request')
        value = asdict(request)
        _core_request(value, profile_sha256)
        return send(action, value, terminal)

    def read(action, request):
        reply = call(action, request)
        require(reply['ack'] is None, 'ordinary_pool_review_transport_reply')
        value = reply['prepared']
        return None if value is None else _core_runner(value, request)

    def lookup(request):
        return read('core-lookup', request)

    def lookup_active(request):
        return read('core-lookup-active', request)

    def settle(request, terminal):
        reply = call('core-settle', request, _terminal(terminal))
        require(reply['ack'] == 'settled' and reply['prepared'] is None, 'ordinary_pool_review_transport_reply')

    if include_retirement:
        def lookup_retirement(request):
            return read('core-lookup-retirement', request)

        return lookup, settle, lookup_active, lookup_retirement
    if include_active:
        return lookup, settle, lookup_active
    return lookup, settle
