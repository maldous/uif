"""Foo-local receiver pins one independently observed no-write Assess original.

This module does not read a workspace pathname supplied by a requester,
submit an assessment, or attest/release a claim. Receiver startup supplies
the installed Native result read port and enrolled Control/Native identities.
"""
import ctypes
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time


REGISTER = '/v1/completion/assess-only/register'
ATTEST = '/v1/completion/assess-only/attest'
SCHEMA = 'uif.foo-engineering-settlement-binding/2'
_PORTAL_SCHEMA = 'uif.foo-assess-only-original-pin/1'
_PACKET_LIMIT = 8192
_ORIGINAL_LIMIT = 512 * 1024
_SHA = re.compile(r'[0-9a-f]{64}')
_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}')
_FAILURE_DISPOSITION = 'provider-terminal-failure'
_FAILURE_SCHEMA = 'uif.assess-only-failed-original/1'
_FAILURE_ATTESTATION = 'uif.assess-only-failure-attestation/1'
_FAILURE_COMPLETION = 'uif.assess-only-no-write-failure-completion/1'
_INVOCATION = re.compile(r'[A-Za-z0-9_-]{1,240}')
_UUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')


def _need(ok):
    if not ok:
        raise ValueError('assess-only original unverified')


def _wire(doc):
    return json.dumps(doc, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _digest(doc):
    return sha256(_wire(doc)).hexdigest()


def _read(raw):
    def unique(pairs):
        result = dict(pairs)
        _need(len(result) == len(pairs))
        return result
    result = json.loads(raw, object_pairs_hook=unique)
    _need(type(result) is dict and _wire(result) == raw)
    return result


def _match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _request(packet, native_session):
    _need(set(packet) == {'schema', 'lease', 'completion', 'attestation', 'attestation_sha256'}
          and packet['schema'] == SCHEMA)
    lease, request, completion = packet['lease'], packet['attestation'], packet['completion']
    failed = type(request) is dict and request.get('disposition') == _FAILURE_DISPOSITION
    completion_fields = ('fence', 'attempt_id', 'run', 'intent_sha256', 'result_sha256')
    if failed:
        completion_fields += ('disposition',)
    _need(type(lease) is dict and set(lease) == {'fence', 'expires_at'}
          and type(lease['expires_at']) is int and 0 < lease['expires_at'] <= 2**53-1
          and type(request) is dict and set(request) == set(completion_fields) | {
            'request_id', 'claim_request_id', 'grant_sha256'
          } and type(request['run']) is int and 0 < request['run'] <= 2**53-1
          and all(_match(_SHA, request[name]) for name in (
              'claim_request_id', 'grant_sha256', 'request_id', 'intent_sha256', 'result_sha256'))
          and _match(_ID, request['attempt_id']) and _digest(request) == packet['attestation_sha256'])
    fence = lease['fence']
    scope, source = fence['scope'], fence['source']
    _need(type(fence) is dict and fence == request['fence']
          and fence['owner_session'] == native_session
          and _match(_ID, fence['lease_id'])
          and _match(_UUID, scope['key']['issue_id'])
          and scope['repository_id'] == '1447590493'
          and scope['key']['project_id'] == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
          and source['repository'] == 'maldous/uif' and source['branch'] == 'develop')
    unsigned = {name: value for name, value in request.items() if name != 'request_id'}
    schema = _FAILURE_ATTESTATION if failed else 'uif.assess-only-attestation/1'
    _need(request['request_id'] == _digest({'schema': schema, **unsigned}))
    computed = {'schema': _FAILURE_COMPLETION if failed else 'uif.assess-only-no-write-completion/1',
                **{key: request[key] for key in completion_fields},
                'report': {'kind': 'suppressed'}}
    _need(_wire(completion) == _wire(
        {'fence': fence, 'accepted': True, 'receipt_sha256': _digest(computed)}))
    return request


@dataclass(frozen=True)
class NativeRetainedAssess:
    """Observation of retained bytes and exact lease, from enrolled Native read port."""
    raw: bytes
    original_sha256: str
    lease: dict


@dataclass(frozen=True)
class PreparedAssessPin:
    """Opaque receiver preparation; must not be instantiated from a request."""
    _owner: object
    _envelope: bytes


def _verify_native(observation, packet, request):
    _need(type(observation) is NativeRetainedAssess and type(observation.raw) is bytes
          and 0 < len(observation.raw) <= _ORIGINAL_LIMIT
          and sha256(observation.raw).hexdigest() == observation.original_sha256
          and observation.lease == packet['lease'])
    doc = _read(observation.raw)
    if request.get('disposition') == _FAILURE_DISPOSITION:
        _need(set(doc) == {'schema', 'control_request', 'intent', 'failure'}
              and doc['schema'] == _FAILURE_SCHEMA and doc['control_request'] == request)
        intent, failure = doc['intent'], doc['failure']
        route = intent.get('selected_route') if type(intent) is dict else None
        _need(type(route) is dict and intent.get('role') == 'assess'
              and intent.get('client') == route.get('client') == 'responses'
              and type(failure) is dict and set(failure) == {
                  'provider', 'operation', 'model', 'attempt_key', 'original',
                  'http_status', 'response_sha256', 'reason'}
              and failure['provider'] == route.get('provider') == 'openai-responses-capped'
              and _match(_INVOCATION, failure['operation'])
              and failure['operation'] == intent.get('invocation')
              and type(failure['model']) is str and 0 < len(failure['model']) <= 256
              and failure['model'] == intent.get('model') == route.get('model')
              and all(_match(_SHA, failure[key]) for key in ('attempt_key', 'original', 'response_sha256'))
              and type(failure['http_status']) is int
              and ((failure['reason'] == 'http-error' and 300 <= failure['http_status'] <= 599)
                   or (failure['reason'] in ('provider-failed', 'provider-incomplete')
                       and failure['http_status'] == 200))
              and _digest(failure) == request['result_sha256']
              and _digest(intent) == request['intent_sha256'])
        return
    _need(set(doc) == {'schema', 'control_request', 'intent', 'provider_receipt', 'result_text'}
          and doc['schema'] == 'uif.assess-only-result/1'
          and doc['control_request'] == request)
    text, intent, provider = doc['result_text'], doc['intent'], doc['provider_receipt']
    _need(type(text) is str and type(intent) is dict and intent.get('role') == 'assess'
          and type(provider) is dict and type(provider.get('session_id')) is str
          and bool(provider['session_id'])
          and provider == dict(intent, session_id=provider['session_id'])
          and _digest(intent) == request['intent_sha256'])
    raw_text = text.encode('utf-8')
    _need(0 < len(raw_text) <= 256 * 1024 and sha256(raw_text).hexdigest() == request['result_sha256'])


def _file(directory, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        st = os.fstat(stream.fileno())
        _need(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and st.st_nlink == 1
              and stat.S_IMODE(st.st_mode) == 0o600 and 0 < st.st_size <= _PACKET_LIMIT)
        raw = stream.read(_PACKET_LIMIT + 1)
        after = os.fstat(stream.fileno())
        live = os.stat(name, dir_fd=directory, follow_symlinks=False)
        version = lambda row: (row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns, row.st_ctime_ns)
        _need(len(raw) == st.st_size and version(st) == version(after) == version(live))
        return raw


def _once(directory, name, raw):
    current = _file(directory, name)
    if current is not None:
        _need(raw == current)
        return
    temporary = '.pending-' + secrets.token_hex(16)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fchmod(stream.fileno(), 0o600)
            os.fsync(stream.fileno())
        try:
            rename = ctypes.CDLL(None, use_errno=True).renameat2
            rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
            rename.restype = ctypes.c_int
            if rename(directory, os.fsencode(temporary), directory, os.fsencode(name), 1):
                raise OSError(ctypes.get_errno(), 'create-only assessment pin rename')
        except FileExistsError:
            pass
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass
    _need(_file(directory, name) == raw)
    os.fsync(directory)


def _primary(fence):
    return 'fence-' + _digest(fence) + '.json'


def _alias(request_id):
    _need(_match(_SHA, request_id))
    return 'request-' + request_id + '.json'


def _release(packet):
    return _digest({'release': packet['completion']})


class AssessSettlementPins:
    """Root-owned fixed directory; request aliases become valid at primary commit."""

    def __init__(self, directory, *, native_uid, control_uid, native_session, control_session, realm,
                 read_retained_native, clock=time.time):
        _need(isinstance(directory, Path) and directory.is_absolute() and '..' not in directory.parts
              and all(type(uid) is int and uid > 0 for uid in (native_uid, control_uid))
              and native_uid != control_uid and _match(_ID, native_session)
              and _match(_ID, control_session) and native_session != control_session
              and _match(_SHA, realm) and callable(read_retained_native) and callable(clock))
        self._path = directory
        self._native_uid, self._control_uid = native_uid, control_uid
        self._native_session, self._control_session = native_session, control_session
        self._realm, self._reader, self._clock = realm, read_retained_native, clock
        self._authority = object()

    def _open(self):
        flags = os.O_DIRECTORY | os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
        fd = os.open('/', flags)
        try:
            for entry in self._path.parts[1:]:
                child = os.open(entry, flags, dir_fd=fd)
                os.close(fd)
                fd = child
                st = os.fstat(fd)
                _need(st.st_uid == 0 and not st.st_mode & 0o022)
            _need(stat.S_IMODE(os.fstat(fd).st_mode) == 0o700)
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _packet(self, envelope):
        doc = _read(envelope)
        _need(set(doc) == {'schema', 'control_session', 'native_original_sha256', 'packet'}
              and doc['schema'] == _PORTAL_SCHEMA and doc['control_session'] == self._control_session
              and _match(_SHA, doc['native_original_sha256']))
        return doc['packet']

    def prepare(self, data, *, uid, session):
        """Perform Native socket read outside the receiver's engine lock."""
        _need(uid == self._control_uid and session == self._control_session
              and type(data) is bytes and 0 < len(data) < _PACKET_LIMIT)
        packet = _read(data)
        request = _request(packet, self._native_session)
        directory = self._open()
        try:
            prior = _file(directory, _primary(request['fence']))
            if prior is not None:
                _need(self._packet(prior) == packet)
                return PreparedAssessPin(self._authority, prior)
        finally:
            os.close(directory)
        observation = self._reader(request['attempt_id'], request['claim_request_id'])
        _verify_native(observation, packet, request)
        envelope = _wire({'schema': _PORTAL_SCHEMA, 'control_session': self._control_session,
                          'native_original_sha256': observation.original_sha256, 'packet': packet})
        _need(0 < len(envelope) <= _PACKET_LIMIT)
        return PreparedAssessPin(self._authority, envelope)

    def publish(self, prepared, *, observe_claim, observe_no_write):
        """Under the existing engine lock, verify exact Native authority then pin.

        The callbacks use the enrolled Native peer inside the receiver, not a
        Control-provided reply. No claim transition is sent by either reader.
        """
        _need(type(prepared) is PreparedAssessPin and prepared._owner is self._authority
              and callable(observe_claim) and callable(observe_no_write))
        packet = self._packet(prepared._envelope)
        request = _request(packet, self._native_session)
        ready = {'attestation_sha256': packet['attestation_sha256']}
        name = _primary(request['fence'])
        directory = self._open()
        try:
            prior = _file(directory, name)
            if prior is not None:
                _need(prior == prepared._envelope)
                return ready  # Idempotent even after same original releases.
            from_authority = observe_claim({'project': 'UIF', 'by_attempt': True,
                                            'identifier': request['attempt_id']})
            _need(_wire(from_authority) == _wire({'project': 'UIF', 'attempt_id': request['attempt_id'],
                                                   'lease': packet['lease']})
                  and self._clock() < packet['lease']['expires_at'])
            _need(_wire(observe_no_write({'fence': request['fence'], 'attempt_id': request['attempt_id']}))
                  == b'{"no_write":true}')
            # Aliases are unreachable until the exact primary pin commits.
            _once(directory, _alias(request['request_id']), prepared._envelope)
            _once(directory, _alias(_release(packet)), prepared._envelope)
            _once(directory, name, prepared._envelope)
            return ready
        finally:
            os.close(directory)

    def lookup(self, path, uid, data, role_session):
        if uid not in (self._native_uid, self._control_uid):
            return None
        try:
            _need(type(data) is bytes and 0 < len(data) <= _PACKET_LIMIT)
            request = _read(data)
            if path == ATTEST and uid == self._control_uid:
                name = _primary(request['fence'])
            elif path == '/v1/completion/read' and uid == self._native_uid:
                name = _primary(request['current']['fence'])
            elif path == '/v1/release' and uid == self._native_uid:
                name = _primary(request['completion']['fence'])
            elif path == '/v1/transition/original':
                name = _alias(request['request_id'])
            else:
                return None
            directory = self._open()
            try:
                envelope = _file(directory, name)
                if envelope is None:
                    return None
                packet = self._packet(envelope)
                attestation = _request(packet, self._native_session)
                fence = attestation['fence']
                _need(_file(directory, _primary(fence)) == envelope)
            finally:
                os.close(directory)
            if uid == self._control_uid and role_session == self._control_session:
                expected = {
                    ATTEST: attestation,
                    '/v1/transition/original': {'installation_sha256': self._realm,
                        'session_id': self._control_session, 'request_id': attestation['request_id']},
                }.get(path)
            elif uid == self._native_uid and role_session == self._native_session:
                expected = {
                    '/v1/completion/read': {'current': packet['lease']},
                    '/v1/transition/original': {'installation_sha256': self._realm,
                        'session_id': self._native_session, 'request_id': _release(packet)},
                    '/v1/release': {'request_id': _release(packet), 'completion': packet['completion']},
                }.get(path)
            else:
                return None
            return packet if expected is not None and _wire(request) == _wire(expected) else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
