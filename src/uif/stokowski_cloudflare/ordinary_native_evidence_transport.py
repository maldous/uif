"""Authenticated Control reads from the enrolled Native workspace listener."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import os
import socket
from pathlib import Path

from ..effect_authority import Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, decode, require, wire
from ..quota_handoff import LinearKey
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from .ordinary_owner_transport import OwnerEndpoint, _ADMISSION, _hint, _packet, _peer_equals, _read_deadline, _uid

_SCHEMA = 'uif.ordinary-native-evidence/1'
_LIMIT = 32_768
_KINDS = frozenset(('scope', 'issue', 'source', 'candidate'))


@dataclass(frozen=True)
class ApprovedNativeScope:
    """Existing snapshot-approved pins carried to Native for one exact hint."""

    scope: Scope
    source: SourcePin
    installation_sha256: str
    coordinator_epoch: int
    eligible: bool

    def __post_init__(self):
        require(type(self.scope) is Scope and type(self.source) is SourcePin
                and type(self.coordinator_epoch) is int and self.coordinator_epoch > 0
                and type(self.eligible) is bool, 'ordinary_native_evidence_expectation')
        pinned_sha(self.installation_sha256)


def _expected(value):
    try:
        expected = ApprovedNativeScope(_scope(value['scope']), _source(value['source']),
            value['installation_sha256'], value['coordinator_epoch'], value['eligible'])
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_native_evidence_expectation') from None
    require(asdict(expected) == value, 'ordinary_native_evidence_expectation')
    return expected


def _source(value):
    try:
        source = SourcePin(**value)
    except (TypeError, ValueError):
        raise Hold('ordinary_native_evidence_source') from None
    require(asdict(source) == value, 'ordinary_native_evidence_source')
    return source


def _scope(value):
    try:
        scope = Scope(value['repository_id'], LinearKey(**value['key']))
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_native_evidence_scope') from None
    require(asdict(scope) == value, 'ordinary_native_evidence_scope')
    return scope


def _request(release, kind, value, expected=None):
    require(kind in _KINDS, 'ordinary_native_evidence_kind')
    if kind == 'source':
        require(type(value) is SourcePin, 'ordinary_native_evidence_source')
        body = {'schema': _SCHEMA, 'release_sha256': release, 'kind': kind, 'source': asdict(value)}
    else:
        require(type(value) is OrdinaryAdmissionCandidate, 'ordinary_native_evidence_hint')
        body = {'schema': _SCHEMA, 'release_sha256': release, 'kind': kind,
                'hint': decode(_packet(_ADMISSION, release, value), limit=_LIMIT)}
        if kind == 'issue':
            require(type(expected) is ApprovedNativeScope, 'ordinary_native_evidence_expectation')
            body['expected'] = asdict(expected)
        elif kind == 'candidate':
            require(type(expected) is SourcePin, 'ordinary_native_evidence_source')
            body['source'] = asdict(expected)
    return wire(body)


def _issue_record(value):
    require(type(value) is CurrentOrdinaryIssue, 'ordinary_native_evidence_issue')
    return {**asdict(value), 'scope': asdict(value.scope)}


def _source_record(value):
    require(type(value) is CurrentOrdinarySource and isinstance(value.bundle, Path)
            and value.bundle.is_absolute() and '..' not in value.bundle.parts,
            'ordinary_native_evidence_source')
    return {'source': asdict(value.source), 'current_develop': value.current_develop,
            'bundle': str(value.bundle), 'bundle_sha256': value.bundle_sha256}


def _reply(request, kind, value):
    if kind == 'scope':
        require(type(value) is dict and set(value) == {'issue_id', 'identifier', 'scope_sha256'},
                'ordinary_native_evidence_scope')
        body = value
    elif kind in ('issue', 'candidate'):
        body = _issue_record(value)
    else:
        body = _source_record(value)
    raw = wire({'schema': _SCHEMA, 'request_sha256': sha256(request).hexdigest(),
                'kind': kind, 'result': body})
    require(len(raw) <= _LIMIT, 'ordinary_native_evidence_size')
    return raw


def bind_native_control_evidence_ingress(*, native_uid, control_uid, release_sha256,
                                         observe_native_scope, observe_authority_issue,
                                         observe_source, observe_raw_candidate=None):
    """Serve three exact Native evidence reads over the existing workspace socket."""
    release = pinned_sha(release_sha256)
    require(_uid(native_uid) != _uid(control_uid) and all(callable(item) for item in (
        observe_native_scope, observe_authority_issue, observe_source)),
        'ordinary_native_evidence_binding')

    def serve(sock, raw, record):
        if type(record) is not dict or record.get('schema') != _SCHEMA:
            return False
        require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                and sock.type == socket.SOCK_STREAM, 'ordinary_native_evidence_role')
        _peer_equals(sock, control_uid)
        kind = record.get('kind')
        require(kind in _KINDS and record.get('release_sha256') == release,
                'ordinary_native_evidence_request')
        if kind == 'source':
            require(set(record) == {'schema', 'release_sha256', 'kind', 'source'},
                    'ordinary_native_evidence_request')
            source = _source(record['source'])
            require(raw == _request(release, kind, source), 'ordinary_native_evidence_request')
            result = observe_source(source)
            require(type(result) is CurrentOrdinarySource and result.source == source,
                    'ordinary_native_evidence_source')
        else:
            expected = None
            expected_keys = {'schema', 'release_sha256', 'kind', 'hint'}
            if kind == 'issue':
                expected_keys.add('expected')
                expected = _expected(record.get('expected'))
            elif kind == 'candidate':
                expected_keys.add('source')
                expected = _source(record.get('source'))
                require(callable(observe_raw_candidate), 'ordinary_native_evidence_candidate')
            require(set(record) == expected_keys,
                    'ordinary_native_evidence_request')
            hint = _hint(wire(record['hint']), _ADMISSION, release)
            require(raw == _request(release, kind, hint, expected), 'ordinary_native_evidence_request')
            result = (observe_native_scope(hint) if kind == 'scope'
                      else observe_authority_issue(hint, expected) if kind == 'issue'
                      else observe_raw_candidate(hint, expected))
            if kind == 'scope':
                require(type(result) is dict and set(result) == {'issue_id', 'identifier', 'scope_sha256'}
                        and result['issue_id'] == hint.issue_id
                        and result['scope_sha256'] == pinned_sha(hint.scope_sha256),
                        'ordinary_native_evidence_scope')
            else:
                require(type(result) is CurrentOrdinaryIssue
                        and (result.project, result.scope.key.issue_id, result.scope_sha256) ==
                        (hint.project, hint.issue_id, pinned_sha(hint.scope_sha256)),
                        'ordinary_native_evidence_issue')
                if kind == 'issue':
                    require(result.scope == expected.scope
                            and result.installation_sha256 == expected.installation_sha256
                            and result.coordinator_epoch == expected.coordinator_epoch
                            and result.eligible == expected.eligible,
                            'ordinary_native_evidence_issue')
        sock.sendall(_reply(raw, kind, result))
        return True

    return serve


def bind_native_control_evidence_client(*, endpoint, control_uid, release_sha256, timeout=5):
    """Return Control callbacks authenticated to the enrolled Native peer."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(control_uid)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_native_evidence_binding')

    def read(kind, value, expected=None):
        require(os.geteuid() == control_uid, 'ordinary_native_evidence_role')
        sent = _request(release, kind, value, expected)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(endpoint.path))
            _peer_equals(sock, endpoint.uid)
            sock.sendall(sent)
            sock.shutdown(socket.SHUT_WR)
            raw = _read_deadline(sock, timeout)
        reply = decode(raw, limit=_LIMIT)
        require(type(reply) is dict and set(reply) == {'schema', 'request_sha256', 'kind', 'result'}
                and reply['schema'] == _SCHEMA and reply['request_sha256'] == sha256(sent).hexdigest()
                and reply['kind'] == kind, 'ordinary_native_evidence_reply')
        result = reply['result']
        if kind == 'scope':
            require(type(result) is dict and set(result) == {'issue_id','identifier','scope_sha256'}
                    and result['issue_id'] == value.issue_id
                    and result['scope_sha256'] == pinned_sha(value.scope_sha256),
                    'ordinary_native_evidence_scope')
            parsed = result
        elif kind in ('issue', 'candidate'):
            try:
                parsed = CurrentOrdinaryIssue(result['project'], _scope(result['scope']),
                    result['issue_identifier'], result['scope_sha256'], result['eligible'],
                    result['claim_disposition'], result['coordinator_epoch'], result['installation_sha256'])
            except (KeyError, TypeError, ValueError):
                raise Hold('ordinary_native_evidence_issue') from None
            require(_issue_record(parsed) == result and
                    (parsed.project, parsed.scope.key.issue_id, parsed.scope_sha256) ==
                    (value.project, value.issue_id, pinned_sha(value.scope_sha256)),
                    'ordinary_native_evidence_issue')
            if kind == 'issue':
                require(type(expected) is ApprovedNativeScope and parsed.scope == expected.scope
                        and parsed.installation_sha256 == expected.installation_sha256
                        and parsed.coordinator_epoch == expected.coordinator_epoch
                        and parsed.eligible == expected.eligible,
                        'ordinary_native_evidence_issue')
            else:
                require(type(expected) is SourcePin and parsed.claim_disposition == 'claim_absent'
                        and parsed.eligible is True, 'ordinary_native_evidence_issue')
        else:
            try:
                parsed = CurrentOrdinarySource(_source(result['source']), result['current_develop'],
                    Path(result['bundle']), result['bundle_sha256'])
            except (KeyError, TypeError, ValueError):
                raise Hold('ordinary_native_evidence_source') from None
            require(_source_record(parsed) == result and parsed.source == value,
                    'ordinary_native_evidence_source')
        require(raw == _reply(sent, kind, parsed), 'ordinary_native_evidence_reply')
        return parsed

    return (lambda hint: read('scope', hint), lambda hint, expected: read('issue', hint, expected),
            lambda source: read('source', source))


def bind_native_raw_candidate_client(*, endpoint, control_uid, release_sha256, timeout=5):
    """Read one raw Native candidate observation without a policy approval."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(control_uid)
            and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_native_evidence_binding')
    def candidate(hint, source):
        require(type(hint) is OrdinaryAdmissionCandidate and type(source) is SourcePin,
                'ordinary_native_evidence_candidate')
        sent = _request(release, 'candidate', hint, source)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout); sock.connect(str(endpoint.path)); _peer_equals(sock, endpoint.uid)
            sock.sendall(sent); sock.shutdown(socket.SHUT_WR); raw = _read_deadline(sock, timeout)
        reply = decode(raw, limit=_LIMIT)
        require(type(reply) is dict and reply.get('schema') == _SCHEMA
                and reply.get('request_sha256') == sha256(sent).hexdigest()
                and reply.get('kind') == 'candidate' and set(reply) == {'schema','request_sha256','kind','result'},
                'ordinary_native_evidence_reply')
        result = reply['result']
        parsed = CurrentOrdinaryIssue(result['project'], _scope(result['scope']), result['issue_identifier'],
            result['scope_sha256'], result['eligible'], result['claim_disposition'],
            result['coordinator_epoch'], result['installation_sha256'])
        require(_issue_record(parsed) == result and parsed.project == hint.project
                and parsed.scope.key.issue_id == hint.issue_id and parsed.scope_sha256 == hint.scope_sha256
                and parsed.eligible is True and parsed.claim_disposition == 'claim_absent',
                'ordinary_native_evidence_candidate')
        return parsed
    return candidate
