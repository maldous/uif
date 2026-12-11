"""Read an existing Native Author candidate through the enrolled Control peer."""
from dataclasses import asdict
from hashlib import sha256
import os
import socket

from .effect_authority import pinned_sha
from .handoff_store import decode, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_control_normal_delivery import ApprovedNormalDeliveryPlan, NativeNormalDeliveryCandidate, _candidate
from .stokowski_native_git_publisher import validated_git_publication_binding

_SCHEMA = 'uif.foo-native-normal-candidate-read/1'
_LIMIT = 32768


def _request(release, hint):
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
            'foo_normal_candidate_locator')
    return wire({'schema': _SCHEMA, 'release_sha256': release, 'hint': asdict(hint)})


def _document(candidate, hint):
    require(type(candidate) is NativeNormalDeliveryCandidate
            and (candidate.binding.issue_id, candidate.binding.scope_sha256,
                 candidate.binding.repo, candidate.binding.base, candidate.binding.state)
            == (hint.issue_id, hint.scope_sha256, 'maldous/uif', 'develop', 'independent-review'),
            'foo_normal_candidate_scope')
    return asdict(candidate)


def bind_foo_native_normal_candidate_ingress(*, native_uid, control_uid, release_sha256, observe,
                                               prior=None):
    release = pinned_sha(release_sha256)
    require(type(native_uid) is int and type(control_uid) is int
            and min(native_uid, control_uid) > 0 and native_uid != control_uid
            and callable(observe) and (prior is None or callable(prior)),
            'foo_normal_candidate_ingress')

    def receive(sock, raw, record):
        if type(record) is not dict or record.get('schema') != _SCHEMA:
            return prior(sock, raw, record) if prior is not None else False
        require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                and sock.type == socket.SOCK_STREAM, 'foo_normal_candidate_native_role')
        _peer_equals(sock, control_uid)
        require(set(record) == {'schema', 'release_sha256', 'hint'}
                and type(record['hint']) is dict
                and set(record['hint']) == {'project', 'issue_id', 'scope_sha256'},
                'foo_normal_candidate_request')
        hint = OrdinaryAdmissionCandidate(**record['hint'])
        require(raw == _request(release, hint), 'foo_normal_candidate_request')
        result = _document(observe(hint), hint)
        reply = wire({'schema': _SCHEMA, 'request_sha256': sha256(raw).hexdigest(), 'candidate': result})
        require(len(reply) <= _LIMIT, 'foo_normal_candidate_size')
        sock.sendall(reply)
        return True

    return receive


def bind_foo_control_normal_candidate_reader(*, endpoint, control_uid, release_sha256):
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and type(control_uid) is int
            and min(endpoint.uid, control_uid) > 0 and endpoint.uid != control_uid,
            'foo_normal_candidate_control_binding')

    def observe(plan):
        require(os.geteuid() == control_uid and type(plan) is ApprovedNormalDeliveryPlan,
                'foo_normal_candidate_control_role')
        assignment = plan.assignment()
        hint = OrdinaryAdmissionCandidate('UIF', assignment.scope.key.issue_id, assignment.scope_sha256)
        raw = _request(release, hint)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(25)
            peer.connect(str(endpoint.path))
            _peer_equals(peer, endpoint.uid)
            peer.sendall(raw)
            peer.shutdown(socket.SHUT_WR)
            response = _read_deadline(peer, 25, limit=_LIMIT)
        record = decode(response, limit=_LIMIT)
        require(type(record) is dict and set(record) == {'schema', 'request_sha256', 'candidate'}
                and record['schema'] == _SCHEMA and record['request_sha256'] == sha256(raw).hexdigest()
                and response == wire(record), 'foo_normal_candidate_reply')
        row = dict(record['candidate'])
        row.update(binding=validated_git_publication_binding(row['binding']),
                   workspace_directory=tuple(row['workspace_directory']))
        result = NativeNormalDeliveryCandidate(**row)
        require(wire(_document(result, hint)) == wire(record['candidate']), 'foo_normal_candidate_reply')
        _candidate(plan, result)
        return result

    return observe
