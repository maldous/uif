"""Receiver-local authorization for a separately observed Author terminal."""
from dataclasses import dataclass
import os

from foo_assess_settlement_pins import (
    AssessSettlementPins, _SHA, _ID, _UUID, _alias, _digest, _file, _match,
    _need, _once, _primary, _read, _release, _wire,
)

REGISTER = '/v1/completion/author-only/register'
ATTEST = '/v1/completion/author-only/attest'
SCHEMA = 'uif.foo-author-terminal-binding/1'


@dataclass(frozen=True)
class _Prepared:
    owner: object
    original: bytes


def _request(packet, native_session):
    _need(type(packet) is dict and set(packet) == {'schema', 'lease', 'completion', 'attestation'}
          and packet['schema'] == SCHEMA)
    lease, req = packet['lease'], packet['attestation']
    _need(type(lease) is dict and set(lease) == {'fence', 'expires_at'}
          and type(lease['expires_at']) is int and 0 < lease['expires_at'] < 2**53
          and type(req) is dict and set(req) == {'schema', 'request_id', 'fence', 'attempt_id',
              'claim_request_id', 'grant_sha256', 'original_sha256', 'candidate_sha256',
              'receipt_sha256'} and req['schema'] == 'uif.author-only-attestation/1'
          and _match(_ID, req['attempt_id'])
          and all(_match(_SHA, req[k]) for k in ('request_id', 'claim_request_id', 'grant_sha256',
                    'original_sha256', 'candidate_sha256', 'receipt_sha256')))
    fence = lease['fence']
    _need(type(fence) is dict and _wire(fence) == _wire(req['fence'])
          and fence['owner_session'] == native_session and _match(_ID, fence['lease_id'])
          and _match(_UUID, fence['scope']['key']['issue_id'])
          and fence['scope']['key']['project_id'] == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
          and fence['scope']['repository_id'] == '1447590493'
          and (fence['source']['repository'], fence['source']['branch']) == ('maldous/uif', 'develop'))
    core = {k: req[k] for k in ('fence', 'attempt_id', 'claim_request_id', 'grant_sha256',
                               'original_sha256', 'candidate_sha256')}
    _need(req['request_id'] == _digest({k:v for k,v in req.items() if k != 'request_id'})
          and req['receipt_sha256'] == _digest(dict(core, schema='uif.author-only-completion/1',
                                                   successor=None))
          and _wire(packet['completion']) == _wire({'fence': fence, 'accepted': True,
                                                    'receipt_sha256': req['receipt_sha256']}))
    return req


class AuthorSettlementPins(AssessSettlementPins):
    """Separate fixed, root-owned custody; no Assess pin can authorize Author."""

    def prepare(self, data, *, uid, session):
        _need(uid == self._control_uid and session == self._control_session
              and type(data) is bytes and 0 < len(data) <= 8192)
        packet = _read(data)
        req = _request(packet, self._native_session)
        fd = self._open()
        try:
            previous = _file(fd, _primary(req['fence']))
            if previous is not None:
                _need(previous == data)
                return _Prepared(self._authority, data)
        finally:
            os.close(fd)
        # This callback belongs to the root receiver, not to the Control request.
        evidence = self._reader(req['attempt_id'], req['original_sha256'])
        _need(type(evidence) is dict and _wire(evidence) == _wire({
            'claim': {'project': 'UIF', 'attempt_id': req['attempt_id'], 'lease': packet['lease']},
            **{k: req[k] for k in ('claim_request_id', 'grant_sha256',
                                    'original_sha256', 'candidate_sha256')},
        }))
        return _Prepared(self._authority, data)

    def publish(self, prepared, *, observe_claim):
        _need(type(prepared) is _Prepared and prepared.owner is self._authority)
        packet = _read(prepared.original)
        req = _request(packet, self._native_session)
        fd = self._open()
        try:
            name = _primary(req['fence'])
            previous = _file(fd, name)
            if previous is None:
                observed = observe_claim({'project':'UIF', 'by_attempt':True,
                                          'identifier':req['attempt_id']})
                _need(_wire(observed) == _wire({'project':'UIF', 'attempt_id':req['attempt_id'],
                                               'lease':packet['lease']})
                      and self._clock() < packet['lease']['expires_at'])
                _once(fd, _alias(req['request_id']), prepared.original)
                _once(fd, _alias(_release(packet)), prepared.original)
                _once(fd, name, prepared.original)
            else:
                _need(previous == prepared.original)
            return {'attestation_sha256': _digest(req)}
        finally:
            os.close(fd)

    def lookup(self, path, uid, data, role_session):
        control = uid == self._control_uid and role_session == self._control_session
        native = uid == self._native_uid and role_session == self._native_session
        if not (control or native):
            return None
        try:
            _need(type(data) is bytes and 0 < len(data) <= 8192)
            query = _read(data)
            if path == ATTEST and control:
                name = _primary(query['fence'])
            elif path == '/v1/completion/read' and native:
                name = _primary(query['current']['fence'])
            elif path == '/v1/release' and native:
                name = _primary(query['completion']['fence'])
            elif path == '/v1/transition/original':
                name = _alias(query['request_id'])
            else:
                return None
            fd = self._open()
            try:
                raw = _file(fd, name)
                if raw is None:
                    return None
                packet = _read(raw)
                req = _request(packet, self._native_session)
                _need(_file(fd, _primary(req['fence'])) == raw)
            finally:
                os.close(fd)
            if control:
                expected = {ATTEST: req, '/v1/transition/original': {
                    'installation_sha256':self._realm, 'session_id':self._control_session,
                    'request_id':req['request_id']}}.get(path)
            else:
                release = _release(packet)
                expected = {'/v1/completion/read':{'current':packet['lease']},
                    '/v1/release':{'request_id':release,'completion':packet['completion']},
                    '/v1/transition/original':{'installation_sha256':self._realm,
                    'session_id':self._native_session,'request_id':release}}.get(path)
            return packet if expected is not None and _wire(expected) == data else None
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None
