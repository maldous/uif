"""Fixed UID-883 to UID-879 transport for typed guarded review records.

The controller alone owns the typed helper and creates/observes a role slot.
The reviewer can request preparation for its exact Native evidence or observe
that same reservation; it cannot select a helper action, slot, credential, or
role executable.
"""

from base64 import b64decode, b64encode
from dataclasses import asdict
import os
import socket

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from ..shared_issue_coordinator import _fence
from .native_composition import OrdinaryCompletionSignal
from .ordinary_evaluator_finalizer import GuardedNoWriteExit, GuardedNoWriteLaunch
from .ordinary_guarded_evaluator import PreparedGuardedEvaluation
from .ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .ordinary_reviewer_decision import GuardedProjectionObservation
from .ordinary_review_worker import ReviewEvaluationRequest

_SCHEMA = 'uif.foo-review-guard/1'
_LIMIT = 512 * 1024


def _request(value):
    require(type(value) is dict and value.get('schema') == _SCHEMA, 'ordinary_review_guard_transport')
    return wire(value)


def _review(value):
    try:
        signal = value['signal']
        return ReviewEvaluationRequest(
            value['original_id'], value['evidence_sha256'],
            OrdinaryCompletionSignal(**{**signal, 'fence': _fence(signal['fence'])}),
            AuthorityIdentity(**value['reviewer']), value['evaluator_profile_sha256'])
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_review_guard_transport_request') from None


def _prepared(value):
    try:
        evaluation = _review(value['evaluation'])
        out = PreparedGuardedEvaluation(evaluation, value['reviewer_uid'], value['guard_sha256'],
            value['dropper_sha256'], value['runtime_sha256'], value['role_policy_sha256'],
            value['workspace'], value['directory'], value['runner_request'], value['runner_request_sha256'])
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_review_guard_transport_prepared') from None
    require(value == asdict(out), 'ordinary_review_guard_transport_prepared')
    return out


def _projection(value):
    try:
        launch = GuardedNoWriteLaunch(_review(value['launch']['request']),
            value['launch']['launch_sha256'], value['launch']['lease_id'], value['launch']['role_policy_sha256'])
        stopped = GuardedNoWriteExit(**value['stopped'])
        out = GuardedProjectionObservation(launch, stopped, value['source_projection_sha256'],
            value['returned_projection_sha256'], b64decode(value['output_manifest'], validate=True),
            b64decode(value['launch_record'], validate=True), b64decode(value['terminal_record'], validate=True),
            b64decode(value['decision_event'], validate=True))
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_review_guard_transport_projection') from None
    return out


def _projection_wire(value):
    require(type(value) is GuardedProjectionObservation, 'ordinary_review_guard_transport_projection')
    return {'launch': asdict(value.launch), 'stopped': asdict(value.stopped),
            'source_projection_sha256': value.source_projection_sha256,
            'returned_projection_sha256': value.returned_projection_sha256,
            'output_manifest': b64encode(value.output_manifest).decode(),
            'launch_record': b64encode(value.launch_record).decode(),
            'terminal_record': b64encode(value.terminal_record).decode(),
            'decision_event': b64encode(value.decision_event).decode()}


def bind_controller_review_guard_ingress(*, control_uid, reviewer_uid, release_sha256,
                                         profile_sha256, prepare, observe, start,
                                         observe_prefork=None, resume_prefork=None, timeout=10):
    """Controller endpoint: expose only sealed preparation and observation."""
    require(type(control_uid) is int and type(reviewer_uid) is int and control_uid != reviewer_uid
            and callable(prepare) and callable(observe) and callable(start)
            and (observe_prefork is None or callable(observe_prefork))
            and (resume_prefork is None or callable(resume_prefork) and callable(observe_prefork))
            and pinned_sha(release_sha256) == release_sha256
            and pinned_sha(profile_sha256) == profile_sha256, 'ordinary_review_guard_transport_binding')

    def serve(connection):
        with connection:
            require(os.geteuid() == control_uid, 'ordinary_review_guard_transport_role')
            _peer_equals(connection, reviewer_uid)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
            body = decode(raw, limit=_LIMIT)
            require(raw == _request(body) and set(body) == {
                'schema', 'release_sha256', 'profile_sha256', 'action', 'request', 'current'},
                'ordinary_review_guard_transport_request')
            require(body['release_sha256'] == release_sha256 and body['profile_sha256'] == profile_sha256,
                    'ordinary_review_guard_transport_pin')
            request = _review(body['request'])
            require(asdict(request) == body['request'] and request.evaluator_profile_sha256 == profile_sha256,
                    'ordinary_review_guard_transport_profile')
            if body['action'] == 'prepare':
                # Controller independently resolves the exact Native result;
                # reviewer bytes cannot select or replace that source.
                require(body['current'] is None, 'ordinary_review_guard_transport_request')
                result = prepare(request)
                require(type(result) is PreparedGuardedEvaluation and result.evaluation == request,
                        'ordinary_review_guard_transport_prepared')
                reply = {'schema': _SCHEMA, 'prepared': asdict(result), 'projection': None}
            elif body['action'] == 'start':
                require(body['current'] is None, 'ordinary_review_guard_transport_request')
                # Start is idempotent only for this exact controller-sealed
                # original; the controller owns the durable one-shot fence.
                result = start(request)
                require(result is None, 'ordinary_review_guard_transport_start')
                reply = {'schema': _SCHEMA, 'prepared': None, 'projection': None}
            elif body['action'] == 'observe-prefork':
                require(observe_prefork is not None and body['current'] is None,
                        'ordinary_review_guard_transport_prefork')
                result = observe_prefork(request)
                require(type(result) is bool, 'ordinary_review_guard_transport_prefork')
                reply = {'schema': _SCHEMA, 'prepared': None, 'projection': None,
                         'prefork': result}
            elif body['action'] == 'resume-prefork':
                require(resume_prefork is not None and body['current'] is None,
                        'ordinary_review_guard_transport_prefork')
                require(resume_prefork(request) is None, 'ordinary_review_guard_transport_start')
                reply = {'schema': _SCHEMA, 'prepared': None, 'projection': None}
            else:
                require(body['action'] == 'observe' and body['current'] is None,
                        'ordinary_review_guard_transport_request')
                result = observe(request)
                require(result is None or type(result) is GuardedProjectionObservation,
                        'ordinary_review_guard_transport_projection')
                reply = {'schema': _SCHEMA, 'prepared': None,
                         'projection': None if result is None else _projection_wire(result)}
            connection.sendall(_request(reply))
    return serve


def bind_controller_review_guard_client(*, endpoint, reviewer_uid, control_uid, release_sha256,
                                        profile_sha256, timeout=10, include_prefork=False,
                                        include_resume=False):
    """Reviewer client for its one exact controller-owned guarded run."""
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == control_uid
            and type(reviewer_uid) is int and reviewer_uid != control_uid,
            'ordinary_review_guard_transport_binding')
    require(type(include_prefork) is bool and type(include_resume) is bool
            and (not include_resume or include_prefork), 'ordinary_review_guard_transport_binding')
    require(pinned_sha(release_sha256) == release_sha256
            and pinned_sha(profile_sha256) == profile_sha256,
            'ordinary_review_guard_transport_binding')

    def call(action, request, current=None):
        require(type(request) is ReviewEvaluationRequest and current is None,
                'ordinary_review_guard_transport_request')
        sent = _request({'schema': _SCHEMA, 'release_sha256': release_sha256,
                         'profile_sha256': profile_sha256, 'action': action,
                         'request': asdict(request), 'current': None})
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout); connection.connect(str(endpoint.path)); _peer_equals(connection, control_uid)
            connection.sendall(sent); connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
        reply = decode(raw, limit=_LIMIT)
        expected = ({'schema', 'prepared', 'projection', 'prefork'}
                    if action == 'observe-prefork' else {'schema', 'prepared', 'projection'})
        require(raw == _request(reply) and set(reply) == expected and reply.get('schema') == _SCHEMA,
                'ordinary_review_guard_transport_reply')
        return reply

    def prepare_guarded(request, current):
        # ``bind_guarded_evaluator`` already authenticates this value locally.
        # It is deliberately not transmitted to the controller.
        del current
        return _prepared(call('prepare', request)['prepared'])

    def observe(request):
        result = call('observe', request)['projection']
        return None if result is None else _projection(result)

    def start(request):
        require(call('start', request)['prepared'] is None, 'ordinary_review_guard_transport_start')

    def observe_prefork(request):
        reply = call('observe-prefork', request)
        require(reply['prepared'] is None and reply['projection'] is None
                and type(reply['prefork']) is bool,
                'ordinary_review_guard_transport_prefork')
        return reply['prefork']

    def resume_prefork(request):
        reply = call('resume-prefork', request)
        require(reply['prepared'] is None and reply['projection'] is None,
                'ordinary_review_guard_transport_start')

    if include_resume:
        return prepare_guarded, observe, start, observe_prefork, resume_prefork
    if include_prefork:
        return prepare_guarded, observe, start, observe_prefork
    return prepare_guarded, observe, start


_CURRENT_SCHEMA = 'uif.current-controller-review-guard/1'


def bind_current_controller_review_guard_ingress(*, release_sha256, profile_sha256,
                                                lookup, start, observe, prefork_absent=None,
                                                retire_prefork=None, timeout=10):
    """UID879 accepts only an exact Core request from the enrolled reviewer."""
    from ..stokowski_native_guarded_review import _matches_result
    from .ordinary_pool_review_transport import _core_request

    pinned_sha(release_sha256)
    pinned_sha(profile_sha256)
    require(all(callable(item) for item in (lookup, start, observe))
            and (prefork_absent is None or callable(prefork_absent))
            and (retire_prefork is None or callable(retire_prefork)), 'current_controller_review_binding')

    def serve(connection):
        with connection:
            require(os.getuid() == os.geteuid() == 879, 'current_controller_review_role')
            _peer_equals(connection, 883)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
            body = decode(raw, limit=_LIMIT)
            require(type(body) is dict and raw == wire(body) and set(body) == {
                'schema', 'release_sha256', 'profile_sha256', 'action', 'request',
            } and (body['schema'], body['release_sha256'], body['profile_sha256'])
                == (_CURRENT_SCHEMA, release_sha256, profile_sha256), 'current_controller_review_request')
            request = _core_request(body['request'], profile_sha256)
            action = body['action']
            if action == 'lookup':
                value = lookup(request)
                require(type(value) is bool, 'current_controller_review_admission')
            elif action == 'prefork-absent':
                require(prefork_absent is not None, 'current_controller_review_action')
                value = prefork_absent(request)
                require(type(value) is bool, 'current_controller_review_prefork')
            elif action == 'retire-prefork':
                require(retire_prefork is not None, 'current_controller_review_action')
                value = retire_prefork(request)
                require(type(value) is bool, 'current_controller_review_retirement')
            elif action == 'start':
                value = start(request)
                require(value is None, 'current_controller_review_start')
            else:
                require(action == 'observe', 'current_controller_review_action')
                result = observe(request)
                require(result is None or _matches_result(request, result), 'current_controller_review_result')
                value = None if result is None else {'session': result.evaluator_session_id, 'report': result.report}
            connection.sendall(wire({'schema': _CURRENT_SCHEMA, 'action': action,
                                     'request_sha256': digest(body['request']), 'result': value}))
    return serve


def bind_current_controller_review_guard_client(*, endpoint, reviewer_uid, control_uid, release_sha256,
                                               profile_sha256, timeout=20, include_prefork=False,
                                               include_retirement=False):
    """Authenticated current lookup, start and full-report observer for UID883."""
    from ..stokowski_native_guarded_review import GuardedNativeReviewRequest, GuardedNativeReviewResult, _matches_result
    from .ordinary_guarded_stock_child import NATIVE_REPORT_LIMIT, check_native_report

    require(type(endpoint) is OwnerEndpoint and endpoint.uid == control_uid
            and (reviewer_uid, control_uid) == (883, 879)
            and type(include_prefork) is bool and type(include_retirement) is bool,
            'current_controller_review_binding')
    pinned_sha(release_sha256)
    pinned_sha(profile_sha256)

    def call(action, request):
        require(os.getuid() == os.geteuid() == reviewer_uid and type(request) is GuardedNativeReviewRequest
                and request.reviewer_profile_sha256 == profile_sha256, 'current_controller_review_role')
        fields = asdict(request)
        packet = wire({'schema': _CURRENT_SCHEMA, 'release_sha256': release_sha256,
                       'profile_sha256': profile_sha256, 'action': action, 'request': fields})
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            _peer_equals(connection, control_uid)
            connection.sendall(packet)
            connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
        reply = decode(raw, limit=_LIMIT)
        require(type(reply) is dict and raw == wire(reply) and set(reply) == {
            'schema', 'action', 'request_sha256', 'result',
        } and (reply['schema'], reply['action'], reply['request_sha256'])
            == (_CURRENT_SCHEMA, action, digest(fields)), 'current_controller_review_reply')
        return reply['result']

    def lookup(request):
        result = call('lookup', request)
        require(type(result) is bool, 'current_controller_review_admission')
        return result

    def start(request):
        require(call('start', request) is None, 'current_controller_review_start')

    def observe(request):
        value = call('observe', request)
        if value is None:
            return None
        require(type(value) is dict and set(value) == {'session', 'report'}, 'current_controller_review_result')
        result = GuardedNativeReviewResult(request, value['session'], value['report'])
        require(_matches_result(request, result), 'current_controller_review_result')
        raw = result.report.encode()
        report = decode(raw, limit=NATIVE_REPORT_LIMIT)
        require(wire(report) == raw, 'current_controller_review_result')
        check_native_report(report, request.candidate)
        return result

    def prefork_absent(request):
        result = call('prefork-absent', request)
        require(type(result) is bool, 'current_controller_review_prefork')
        return result

    def retire_prefork(request):
        result = call('retire-prefork', request)
        require(type(result) is bool, 'current_controller_review_retirement')
        return result

    callbacks = (lookup, start, observe)
    if include_prefork:
        callbacks += (prefork_absent,)
    if include_retirement:
        callbacks += (retire_prefork,)
    return callbacks
