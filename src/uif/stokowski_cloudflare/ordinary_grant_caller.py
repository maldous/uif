"""First ordinary, non-writing grant through the existing Control owner."""

from dataclasses import asdict, dataclass
from pathlib import Path

from ..effect_authority import AuthorityIdentity, Scope, SourcePin, pinned_sha, wire_seconds
from ..handoff_store import Hold, decode, digest, require, wire
from ..quota_handoff import token
from .native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .remote_authority import AccessTransport, AuthorityUnavailable

_NAME = 'ordinary-grant.original'
_LIMIT = 16_384


@dataclass(frozen=True)
class FirstOrdinaryGrant:
    """Resolved by the existing owner from authorized exact-source evidence."""

    request_id: str
    scope: Scope
    source: SourcePin
    worker_session: str
    attempt_id: str
    reconstruction_sha256: str
    valid_until: int
    retention_evidence_sha256: str
    max_response_bytes: int
    worker_sessions: tuple[str, ...] | None = None
    morgan_dispatch: 'MorganDispatch | None' = None

    def __post_init__(self):
        require(type(self.scope) is Scope and type(self.source) is SourcePin,
                'ordinary_grant_scope')
        for value in (self.request_id, self.worker_session, self.attempt_id):
            token(value)
        sessions = (self.worker_session,) if self.worker_sessions is None else self.worker_sessions
        # Canonical JSON decodes the retained tuple as a list; accept only
        # that bounded representation before re-canonicalizing it below.
        require(type(sessions) in (tuple, list) and 1 <= len(sessions) <= 2,
                'ordinary_grant_worker_sessions')
        sessions = tuple(sessions)
        for value in sessions:
            token(value)
        require(self.worker_session in sessions and len(set(sessions)) == len(sessions),
                'ordinary_grant_worker_sessions')
        # The authority receives a set of already enrolled authenticated
        # sessions. Canonicalize that set before retaining the first-control
        # original, so a harmless caller ordering difference cannot create a
        # different grant or a second issuance attempt.
        object.__setattr__(self, 'worker_sessions', tuple(sorted(sessions)))
        require(self.morgan_dispatch is None or
                (type(self.morgan_dispatch) is MorganDispatch
                 and self.morgan_dispatch.session_id in self.worker_sessions),
                'ordinary_grant_morgan_dispatch')
        pinned_sha(self.reconstruction_sha256)
        pinned_sha(self.retention_evidence_sha256)
        wire_seconds(self.valid_until)
        require(type(self.max_response_bytes) is int and 0 < self.max_response_bytes <= 256 * 1024,
                'ordinary_grant_response_bound')

    def body(self):
        body = {'request_id': self.request_id, 'previous_sha256': None, 'grant': {
            'scope': asdict(self.scope), 'source': asdict(self.source),
            'sessions': list(self.worker_sessions), 'attempt_ids': [self.attempt_id],
            'reconstruction_sha256': self.reconstruction_sha256,
            'valid_until': self.valid_until, 'allow_comments': False,
            'allow_uploads': False, 'allow_provider': True, 'review_of': {},
            'result_retention': {'max_response_bytes': self.max_response_bytes,
                                 'max_retained_results': 1, 'readers': list(self.worker_sessions),
                                 'evidence_sha256': self.retention_evidence_sha256},
        }}
        if self.morgan_dispatch is not None:
            body['morgan_dispatch'] = asdict(self.morgan_dispatch)
        return body


@dataclass(frozen=True)
class MorganDispatch:
    """Control-retained Morgan launch selector for this exact fresh grant."""

    dispatch_id: str
    session_id: str

    def __post_init__(self):
        pinned_sha(self.dispatch_id)
        token(self.session_id)


class FixedOrdinaryGrantCaller:
    """Use the enrolled Control identity and one existing private original directory.

    Does not discover credentials, resolve eligibility, produce a claim, or
    dispatch a turn. The installing owner supplies the exact input and retains
    it unchanged for recovery. The receiver remains authoritative for scope
    and the initial grant CAS; this action cannot replace an existing grant.
    """

    def __init__(self, transport, *, control_identity, installation_sha256, original_directory):
        require(type(transport) is AccessTransport and type(control_identity) is AuthorityIdentity,
                'ordinary_grant_owner_binding')
        self._transport = transport
        self._control = control_identity
        self._installation = pinned_sha(installation_sha256)
        self._directory = Path(original_directory)

    def verify_enrolled_project(self, project, scope, source, coordinator_epoch):
        """Re-read exact enrollment from the existing authenticated Control runtime."""
        status = self._transport.request('/v1/status')
        require(type(status) is dict and status.get('role') == 'control'
                and all(status.get(k) == v for k, v in asdict(self._control).items())
                and status.get('installation_sha256') == status.get('commissioned_sha256') == self._installation
                and status.get('coordinator_epoch') == coordinator_epoch and status.get('stopped') is False,
                'ordinary_grant_control_status_changed')
        result = self._transport.request('/v1/project/read', {'project': project})
        require(type(result) is dict and result.keys() == {'binding', 'evidence_sha256'}
                and result['binding'] == {'project': project, 'workspace_id': scope.key.workspace_id,
                    'project_id': scope.key.project_id, 'repository_id': scope.repository_id,
                    'repository': source.repository}, 'ordinary_grant_project_binding_changed')
        if project != 'OffMenu' or result['evidence_sha256'] is not None:
            pinned_sha(result['evidence_sha256'])

    def _receipt(self, original, reply):
        require(reply == {'grant_sha256': digest(original.body()['grant'])},
                'ordinary_grant_receipt_unverified')
        return reply

    def _observe(self, original):
        reply = self._transport.request('/v1/transition/original', {
            'installation_sha256': self._installation, 'session_id': self._control.session_id,
            'request_id': original.request_id,
        }, allow_absent=True)
        return None if reply is None else self._receipt(original, reply)

    def observe_retained(self, *, request_id, expected_grant_sha256):
        """Resolve one owner-selected reservation after restart, without sending.

        Both selectors come from protected owner custody. An unavailable
        receipt stays unknown; the method cannot reserve or issue a grant.
        """
        request_id = token(request_id)
        expected = {'grant_sha256': pinned_sha(expected_grant_sha256)}
        with _handoff_directory(self._directory) as fd:
            try:
                raw = _retained_handoff_bytes(fd, _NAME, _LIMIT)
            except FileNotFoundError:
                raise Hold('ordinary_grant_original_unretained') from None
        record = decode(raw, limit=_LIMIT)
        require(type(record) is dict and record.keys() == {'body', 'control', 'installation_sha256'}
                and raw == wire(record) and record['control'] == asdict(self._control)
                and record['installation_sha256'] == self._installation,
                'ordinary_grant_original_changed')
        body = record['body']
        require(type(body) is dict and body.keys() == {'request_id', 'previous_sha256', 'grant'}
                and body['request_id'] == request_id and body['previous_sha256'] is None
                and type(body['grant']) is dict and digest(body['grant']) == expected['grant_sha256'],
                'ordinary_grant_original_changed')
        reply = self._transport.request('/v1/transition/original', {
            'installation_sha256': self._installation, 'session_id': self._control.session_id,
            'request_id': request_id,
        }, allow_absent=True)
        if reply is None:
            raise AuthorityUnavailable('ordinary_grant_original_outcome_unknown')
        require(reply == expected, 'ordinary_grant_receipt_unverified')
        return reply

    def _after_reservation(self, original):
        reply = self._observe(original)
        if reply is None:
            raise AuthorityUnavailable('ordinary_grant_original_outcome_unknown')
        return reply

    def __call__(self, original):
        require(type(original) is FirstOrdinaryGrant
                and self._control.session_id not in original.worker_sessions,
                'ordinary_grant_original_required')
        record = wire({'body': original.body(), 'control': asdict(self._control),
                       'installation_sha256': self._installation})
        require(len(record) <= _LIMIT, 'ordinary_grant_original_size')
        with _handoff_directory(self._directory) as fd:
            try:
                raw = _retained_handoff_bytes(fd, _NAME, _LIMIT)
            except FileNotFoundError:
                raw = None
        if raw is not None:
            require(raw == record, 'ordinary_grant_original_changed')
            return self._after_reservation(original)

        status = self._transport.request('/v1/status')
        require(type(status) is dict and status.get('role') == 'control'
                and all(status.get(k) == v for k, v in asdict(self._control).items())
                and status.get('installation_sha256') == status.get('commissioned_sha256') == self._installation,
                'ordinary_grant_control_status_changed')
        prior = self._observe(original)
        with _handoff_directory(self._directory) as fd:
            try:
                _publish_private_original(fd, _NAME, record, prefix='.ordinary-grant-')
            except FileExistsError:
                won = False
            else:
                won = True
            require(_retained_handoff_bytes(fd, _NAME, _LIMIT) == record,
                    'ordinary_grant_original_changed')
        if prior is not None:
            return prior
        if not won:
            return self._after_reservation(original)
        try:
            reply = self._transport.request('/v1/grant', original.body())
        except AuthorityUnavailable:
            try:
                return self._after_reservation(original)
            except Hold:
                raise AuthorityUnavailable('ordinary_grant_original_outcome_unknown') from None
        return self._receipt(original, reply)
