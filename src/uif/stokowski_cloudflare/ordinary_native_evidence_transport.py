"""Authenticated Control reads from the enrolled Native workspace listener."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import os
import socket
from time import monotonic
from contextlib import contextmanager
from pathlib import Path
import re

from ..effect_authority import Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, decode, require, wire
from ..stokowski_diagnostics import record_diagnostic
from ..quota_handoff import LinearKey
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from .ordinary_candidate_authority_batch import (
    InstalledProjectBinding, RawOrdinaryCandidateExpectation,
)
from .ordinary_owner_transport import OwnerEndpoint, _ADMISSION, _hint, _packet, _peer_equals, _read_deadline, _uid

_SCHEMA = 'uif.ordinary-native-evidence/1'
_LIMIT = 32_768
_KINDS = frozenset(('scope', 'issue', 'source', 'candidate', 'candidates'))
_BATCH_LIMIT = 16
_HOLD = re.compile(r'[a-z][a-z0-9_-]{0,127}')


_CHECKS = frozenset({
    "identity", "peer", "kind", "release", "request", "connect", "send", "receive",
    "empty", "decode", "schema", "request_digest", "reply_kind", "shape", "result",
    "observe", "canonical", "tracker_identity", "tracker_eligibility", "tracker_wait",
    "tracker_read", "verified",
})


@contextmanager
def _evidence(role, kind, request):
    """Observe the original transaction without another read, send or decode."""
    started = monotonic()
    check = ["identity"]
    try:
        yield check
    except Exception as error:
        _event(role, kind, request, check[0], started, error)
        raise
    else:
        _event(role, kind, request, "verified", started)


def _event(role, kind, request, check, started, error=None):
    try:
        code = (error.args[0] if isinstance(error, Hold) and len(error.args) == 1
                and type(error.args[0]) is str else None)
        if code in {"ordinary_native_raw_candidate_tracker_" + part
                    for part in ("identity", "eligibility", "wait", "read")}:
            check = "tracker_" + code.rsplit("_", 1)[-1]
        if type(kind) is not str or kind not in _KINDS:
            kind = "unknown"
        if check not in _CHECKS:
            return
        if error is None:
            outcome = "observed"
        elif isinstance(error, TimeoutError) or code == "ordinary_owner_transport_timeout":
            outcome = "timeout"
        elif check == "empty" or isinstance(error, EOFError):
            outcome = "eof"
        elif check in ("decode", "shape", "kind"):
            outcome = "invalid_response"
        elif isinstance(error, Hold):
            outcome = "hold"
        else:
            outcome = "unavailable"
        record_diagnostic(role, "owner_transport", outcome, "evidence_" + check, started,
                          operation=sha256(request).hexdigest(), error=error, kind=kind)
    except Exception:
        pass


def _exchange(endpoint, timeout, sent, check):
    check[0] = "connect"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(endpoint.path))
        check[0] = "peer"
        _peer_equals(sock, endpoint.uid)
        check[0] = "send"
        sock.sendall(sent)
        sock.shutdown(socket.SHUT_WR)
        check[0] = "receive"
        return _read_deadline(sock, timeout)


def _decode_evidence(raw, sent, kind, check):
    check[0] = "decode" if raw else "empty"
    reply = decode(raw, limit=_LIMIT)
    # The caller still verifies the complete envelope and result.
    if type(reply) is not dict or set(reply) != {"schema", "request_sha256", "kind", "result"}:
        check[0] = "shape"
    elif reply["schema"] != _SCHEMA:
        check[0] = "schema"
    elif reply["request_sha256"] != sha256(sent).hexdigest():
        check[0] = "request_digest"
    elif reply["kind"] != kind:
        check[0] = "reply_kind"
    else:
        check[0] = "result"
    return reply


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


@dataclass(frozen=True)
class RawOrdinaryCandidateResult:
    """Ordered Native outcome for one raw candidate; never a policy approval."""

    expectation: RawOrdinaryCandidateExpectation
    current: CurrentOrdinaryIssue | None
    hold: str | None

    def __post_init__(self):
        require(type(self.expectation) is RawOrdinaryCandidateExpectation
                and ((type(self.current) is CurrentOrdinaryIssue and self.hold is None)
                     or (self.current is None and type(self.hold) is str
                         and _HOLD.fullmatch(self.hold) is not None)),
                'ordinary_native_evidence_candidates')


def _candidate_expectation(value, release):
    try:
        hint = _hint(wire(value['hint']), _ADMISSION, release)
        source = _source(value['source'])
        installed = value['installed_binding']
        expectation = RawOrdinaryCandidateExpectation(
            hint, source, None if installed is None else InstalledProjectBinding(**installed))
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_native_evidence_candidates') from None
    require(value == _candidate_expectation_record(expectation, release),
            'ordinary_native_evidence_candidates')
    return expectation


def _candidate_expectation_record(value, release):
    require(type(value) is RawOrdinaryCandidateExpectation, 'ordinary_native_evidence_candidates')
    return {'hint': decode(_packet(_ADMISSION, release, value.hint), limit=_LIMIT),
            'source': asdict(value.source),
            'installed_binding': None if value.installed_binding is None else asdict(value.installed_binding)}


def _candidate_expectations(value, release):
    require(type(value) is list and 1 <= len(value) <= _BATCH_LIMIT,
            'ordinary_native_evidence_candidates')
    expected = tuple(_candidate_expectation(item, release) for item in value)
    keys = _candidate_keys(expected)
    require(len(keys) == len(set(keys)) and value == [
        _candidate_expectation_record(item, release) for item in expected],
        'ordinary_native_evidence_candidates')
    return expected


def _candidate_keys(expectations):
    return tuple((item.hint.project, item.hint.issue_id)
                 for item in expectations)


def _candidate_result_record(value, release):
    require(type(value) is RawOrdinaryCandidateResult, 'ordinary_native_evidence_candidates')
    return {'expectation': _candidate_expectation_record(value.expectation, release),
            'current': None if value.current is None else _issue_record(value.current),
            'hold': value.hold}


def _candidate_result(value, expected, release):
    try:
        expectation = _candidate_expectation(value['expectation'], release)
        current = value['current']
        if current is not None:
            current = CurrentOrdinaryIssue(current['project'], _scope(current['scope']),
                current['issue_identifier'], current['scope_sha256'], current['eligible'],
                current['claim_disposition'], current['coordinator_epoch'], current['installation_sha256'])
        result = RawOrdinaryCandidateResult(expectation, current, value['hold'])
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_native_evidence_candidates') from None
    require(value == _candidate_result_record(result, release) and result.expectation == expected,
            'ordinary_native_evidence_candidates')
    if result.current is not None:
        require((result.current.project, result.current.scope.key.issue_id,
                 result.current.scope_sha256) == (expected.hint.project, expected.hint.issue_id,
                                                   pinned_sha(expected.hint.scope_sha256)),
                'ordinary_native_evidence_candidates')
    return result


def _expected(value):
    try:
        expected = ApprovedNativeScope(_scope(value['scope']), _source(value['source']),
            value['installation_sha256'], value['coordinator_epoch'], value['eligible'])
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_native_evidence_expectation') from None
    require(asdict(expected) == value, 'ordinary_native_evidence_expectation')
    return expected


def _current_issue(value):
    try:
        current = CurrentOrdinaryIssue(value['project'], _scope(value['scope']),
            value['issue_identifier'], value['scope_sha256'], value['eligible'],
            value['claim_disposition'], value['coordinator_epoch'], value['installation_sha256'])
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_native_evidence_issue') from None
    require(_issue_record(current) == value
            and type(current.issue_identifier) is str and bool(current.issue_identifier)
            and current.scope_sha256 == pinned_sha(current.scope_sha256)
            and type(current.eligible) is bool
            and current.claim_disposition in ('claim_absent', 'claim_present')
            and type(current.coordinator_epoch) is int and current.coordinator_epoch > 0
            and current.installation_sha256 == pinned_sha(current.installation_sha256),
            'ordinary_native_evidence_issue')
    return current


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
    elif kind == 'candidates':
        require(expected is None and type(value) is tuple and 1 <= len(value) <= _BATCH_LIMIT
                and all(type(item) is RawOrdinaryCandidateExpectation for item in value),
                'ordinary_native_evidence_candidates')
        require(len(_candidate_keys(value)) == len(set(_candidate_keys(value))),
                'ordinary_native_evidence_candidates')
        body = {'schema': _SCHEMA, 'release_sha256': release, 'kind': kind,
                'expectations': [_candidate_expectation_record(item, release) for item in value]}
    else:
        require(type(value) is OrdinaryAdmissionCandidate, 'ordinary_native_evidence_hint')
        body = {'schema': _SCHEMA, 'release_sha256': release, 'kind': kind,
                'hint': decode(_packet(_ADMISSION, release, value), limit=_LIMIT)}
        if kind == 'scope' and expected is not None:
            require(type(expected) is CurrentOrdinaryIssue
                    and (expected.project, expected.scope.key.issue_id, expected.scope_sha256) ==
                    (value.project, value.issue_id, pinned_sha(value.scope_sha256)),
                    'ordinary_native_evidence_issue')
            body['expected_issue'] = _issue_record(expected)
        elif kind == 'issue':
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
    elif kind == 'candidates':
        require(type(value) is tuple and 1 <= len(value) <= _BATCH_LIMIT
                and all(type(item) is RawOrdinaryCandidateResult for item in value),
                'ordinary_native_evidence_candidates')
        request_body = decode(request, limit=_LIMIT)
        release = request_body.get('release_sha256') if type(request_body) is dict else None
        release = pinned_sha(release)
        body = {'results': [_candidate_result_record(item, release) for item in value]}
    else:
        body = _source_record(value)
    raw = wire({'schema': _SCHEMA, 'request_sha256': sha256(request).hexdigest(),
                'kind': kind, 'result': body})
    require(len(raw) <= _LIMIT, 'ordinary_native_evidence_size')
    return raw


def bind_native_control_evidence_ingress(*, native_uid, control_uid, release_sha256,
                                         observe_native_scope, observe_authority_issue,
                                         observe_source, observe_raw_candidate=None,
                                         observe_raw_candidates=None):
    """Serve three exact Native evidence reads over the existing workspace socket."""
    release = pinned_sha(release_sha256)
    require(_uid(native_uid) != _uid(control_uid) and all(callable(item) for item in (
        observe_native_scope, observe_authority_issue, observe_source)),
        'ordinary_native_evidence_binding')

    def serve(sock, raw, record):
        if type(record) is not dict or record.get('schema') != _SCHEMA:
            return False
        kind = record.get('kind')
        with _evidence("native", kind, raw) as check:
            require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                    and sock.type == socket.SOCK_STREAM, 'ordinary_native_evidence_role')
            check[0] = "peer"
            _peer_equals(sock, control_uid)
            check[0] = 'kind' if type(kind) is not str or kind not in _KINDS else 'release'
            require(kind in _KINDS and record.get('release_sha256') == release,
                    'ordinary_native_evidence_request')
            check[0] = 'request'
            if kind == 'source':
                require(set(record) == {'schema', 'release_sha256', 'kind', 'source'},
                        'ordinary_native_evidence_request')
                source = _source(record['source'])
                require(raw == _request(release, kind, source), 'ordinary_native_evidence_request')
                check[0] = "observe"
                result = observe_source(source)
                check[0] = "result"
                require(type(result) is CurrentOrdinarySource and result.source == source,
                        'ordinary_native_evidence_source')
            elif kind == 'candidates':
                require(set(record) == {'schema', 'release_sha256', 'kind', 'expectations'}
                        and callable(observe_raw_candidates), 'ordinary_native_evidence_candidates')
                expectations = _candidate_expectations(record['expectations'], release)
                require(raw == _request(release, kind, expectations),
                        'ordinary_native_evidence_candidates')
                check[0] = "observe"
                result = observe_raw_candidates(expectations)
                check[0] = "result"
                require(type(result) is tuple and len(result) == len(expectations)
                        and all(type(item) is RawOrdinaryCandidateResult for item in result)
                        and all(item.expectation == expected for item, expected in zip(result, expectations)),
                        'ordinary_native_evidence_candidates')
            else:
                expected = None
                expected_keys = {'schema', 'release_sha256', 'kind', 'hint'}
                if kind == 'scope' and 'expected_issue' in record:
                    expected_keys.add('expected_issue')
                    expected = _current_issue(record.get('expected_issue'))
                elif kind == 'issue':
                    expected_keys.add('expected')
                    expected = _expected(record.get('expected'))
                elif kind == 'candidate':
                    expected_keys.add('source')
                    expected = _source(record.get('source'))
                    require(callable(observe_raw_candidate), 'ordinary_native_evidence_candidate')
                require(set(record) == expected_keys,
                        'ordinary_native_evidence_request')
                hint = _hint(wire(record['hint']), _ADMISSION, release)
                if kind == 'scope' and expected is not None:
                    require((expected.project, expected.scope.key.issue_id, expected.scope_sha256) ==
                            (hint.project, hint.issue_id, pinned_sha(hint.scope_sha256)),
                            'ordinary_native_evidence_issue')
                require(raw == _request(release, kind, hint, expected), 'ordinary_native_evidence_request')
                check[0] = "observe"
                result = (observe_native_scope(hint, expected) if kind == 'scope' and expected is not None
                          else observe_native_scope(hint) if kind == 'scope'
                          else observe_authority_issue(hint, expected) if kind == 'issue'
                          else observe_raw_candidate(hint, expected))
                check[0] = 'result'
                if kind == 'scope':
                    require(type(result) is dict and set(result) == {'issue_id', 'identifier', 'scope_sha256'}
                            and result['issue_id'] == hint.issue_id
                            and result['scope_sha256'] == pinned_sha(hint.scope_sha256)
                            and (expected is None or result['identifier'] == expected.issue_identifier),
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
            reply = _reply(raw, kind, result)
            check[0] = "send"
            sock.sendall(reply)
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
        with _evidence("control", kind, sent) as check:
            raw = _exchange(endpoint, timeout, sent, check)
            reply = _decode_evidence(raw, sent, kind, check)
            require(type(reply) is dict and set(reply) == {'schema', 'request_sha256', 'kind', 'result'}
                    and reply['schema'] == _SCHEMA and reply['request_sha256'] == sha256(sent).hexdigest()
                    and reply['kind'] == kind, 'ordinary_native_evidence_reply')
            result = reply['result']
            if kind == 'scope':
                require(type(result) is dict and set(result) == {'issue_id','identifier','scope_sha256'}
                        and result['issue_id'] == value.issue_id
                        and result['scope_sha256'] == pinned_sha(value.scope_sha256)
                        and (expected is None or (type(expected) is CurrentOrdinaryIssue
                            and result['identifier'] == expected.issue_identifier)),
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
            check[0] = "canonical"
            require(raw == _reply(sent, kind, parsed), 'ordinary_native_evidence_reply')
        return parsed

    return (lambda hint, current=None: read('scope', hint, current),
            lambda hint, expected: read('issue', hint, expected),
            lambda source: read('source', source))


def _publisher_source_allowed(source):
    require(type(source) is SourcePin and source.repository == 'maldous/uif'
            and source.branch == 'develop', 'foo_publisher_source_scope')


def bind_native_publisher_source_ingress(*, native_uid, release_sha256, observe_source):
    """Read one canonical UIF source for the root publisher; no other evidence RPC."""
    release = pinned_sha(release_sha256)
    require(_uid(native_uid) > 0 and callable(observe_source), 'foo_publisher_source_binding')

    def receive(sock, raw, record):
        if type(record) is not dict or record.get('schema') != _SCHEMA:
            return False
        require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                and sock.type == socket.SOCK_STREAM, 'foo_publisher_source_role')
        _peer_equals(sock, 0)
        require(set(record) == {'schema', 'release_sha256', 'kind', 'source'}
                and record.get('kind') == 'source' and record.get('release_sha256') == release,
                'foo_publisher_source_request')
        source = _source(record['source'])
        _publisher_source_allowed(source)
        require(raw == _request(release, 'source', source), 'foo_publisher_source_request')
        result = observe_source(source)
        require(type(result) is CurrentOrdinarySource and result.source == source
                and result.current_develop == source.base,
                'foo_publisher_source_observation')
        sock.sendall(_reply(raw, 'source', result))
        return True

    return receive


def bind_native_publisher_source_client(*, endpoint, release_sha256):
    _, _, read = bind_native_control_evidence_client(endpoint=endpoint, control_uid=0,
                                                    release_sha256=release_sha256, timeout=20)

    def observe(source):
        _publisher_source_allowed(source)
        result = read(source)
        require(result.current_develop == source.base, 'foo_publisher_source_observation')
        return result

    return observe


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
        with _evidence("control", 'candidate', sent) as check:
            raw = _exchange(endpoint, timeout, sent, check)
            reply = _decode_evidence(raw, sent, 'candidate', check)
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


def bind_native_raw_candidates_client(*, endpoint, control_uid, release_sha256, timeout=5):
    """Read 1..16 ordered unapproved Native candidate observations once."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(control_uid)
            and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_native_evidence_binding')

    def read_raw(expectations):
        require(type(expectations) is tuple and 1 <= len(expectations) <= _BATCH_LIMIT
                and all(type(item) is RawOrdinaryCandidateExpectation for item in expectations),
                'ordinary_native_evidence_candidates')
        keys = _candidate_keys(expectations)
        require(len(keys) == len(set(keys)) and os.geteuid() == control_uid,
                'ordinary_native_evidence_candidates')
        sent = _request(release, 'candidates', expectations)
        with _evidence("control", 'candidates', sent) as check:
            raw = _exchange(endpoint, timeout, sent, check)
            reply = _decode_evidence(raw, sent, 'candidates', check)
            require(type(reply) is dict and set(reply) == {'schema', 'request_sha256', 'kind', 'result'}
                    and reply['schema'] == _SCHEMA and reply['request_sha256'] == sha256(sent).hexdigest()
                    and reply['kind'] == 'candidates' and type(reply['result']) is dict
                    and set(reply['result']) == {'results'} and type(reply['result']['results']) is list
                    and len(reply['result']['results']) == len(expectations),
                    'ordinary_native_evidence_candidates')
            results = tuple(_candidate_result(item, expected, release)
                            for item, expected in zip(reply['result']['results'], expectations))
            check[0] = "canonical"
            require(raw == _reply(sent, 'candidates', results), 'ordinary_native_evidence_candidates')
        return results

    return read_raw
