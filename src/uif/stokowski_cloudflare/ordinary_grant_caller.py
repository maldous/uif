"""First ordinary, non-writing grant through the existing Control owner."""

from dataclasses import asdict, dataclass
from pathlib import Path
from time import monotonic

from ..effect_authority import AuthorityIdentity, Scope, SourcePin, pinned_sha, wire_seconds
from ..handoff_store import Hold, decode, digest, require, wire
from ..quota_handoff import token
from ..stokowski_diagnostics import record_diagnostic
from .native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .remote_authority import AuthorityUnavailable, is_authority_transport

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

    def __post_init__(self):
        require(type(self.scope) is Scope and type(self.source) is SourcePin,
                'ordinary_grant_scope')
        for value in (self.request_id, self.worker_session, self.attempt_id):
            token(value)
        pinned_sha(self.reconstruction_sha256)
        pinned_sha(self.retention_evidence_sha256)
        wire_seconds(self.valid_until)
        require(type(self.max_response_bytes) is int and 0 < self.max_response_bytes <= 256 * 1024,
                'ordinary_grant_response_bound')

    def body(self):
        return {'request_id': self.request_id, 'previous_sha256': None, 'grant': {
            'scope': asdict(self.scope), 'source': asdict(self.source),
            'sessions': [self.worker_session], 'attempt_ids': [self.attempt_id],
            'reconstruction_sha256': self.reconstruction_sha256,
            'valid_until': self.valid_until, 'allow_comments': False,
            'allow_uploads': False, 'allow_provider': True, 'review_of': {},
            'result_retention': {'max_response_bytes': self.max_response_bytes,
                                 'max_retained_results': 1, 'readers': [self.worker_session],
                                 'evidence_sha256': self.retention_evidence_sha256},
        }}


class FixedOrdinaryGrantCaller:
    """Use the enrolled Control identity and one existing private original directory.

    Does not discover credentials, resolve eligibility, produce a claim, or
    dispatch a turn. The installing owner supplies the exact input and retains
    it unchanged for recovery. The receiver remains authoritative for scope
    and the initial grant CAS; this action cannot replace an existing grant.
    """

    def __init__(self, transport, *, control_identity, installation_sha256, original_directory):
        require(is_authority_transport(transport) and type(control_identity) is AuthorityIdentity,
                'ordinary_grant_owner_binding')
        self._transport = transport
        self._control = control_identity
        self._installation = pinned_sha(installation_sha256)
        self._directory = Path(original_directory)

    @staticmethod
    def _diagnostic(original, outcome, reason, started, *, operation=None):
        """Emit a bounded local observation after a grant boundary."""
        try:
            correlation = (digest(original.body()) if type(original) is FirstOrdinaryGrant else operation)
            record_diagnostic('control', 'grant', outcome, reason, started, operation=correlation)
        except Exception:
            pass

    def verify_enrolled_project(self, project, scope, source, coordinator_epoch):
        """Re-read exact enrollment from the existing authenticated Control runtime."""
        started = monotonic()
        correlation = digest({'project': project, 'scope': asdict(scope),
                              'source': asdict(source), 'coordinator_epoch': coordinator_epoch})
        try:
            status = self._transport.request('/v1/status')
            require(type(status) is dict and status.get('role') == 'control'
                    and all(status.get(k) == v for k, v in asdict(self._control).items())
                    and status.get('installation_sha256') == status.get('commissioned_sha256') == self._installation
                    and status.get('coordinator_epoch') == coordinator_epoch and status.get('stopped') is False,
                    'ordinary_grant_control_status_changed')
        except AuthorityUnavailable:
            self._diagnostic(None, 'unavailable', 'grant_control_status_unavailable', started, operation=correlation)
            raise
        except Hold:
            self._diagnostic(None, 'hold', 'grant_control_status_refused', started, operation=correlation)
            raise
        self._diagnostic(None, 'authenticated', 'grant_control_status_verified', started, operation=correlation)
        try:
            result = self._transport.request('/v1/project/read', {'project': project})
            require(type(result) is dict and result.keys() == {'binding', 'evidence_sha256'}
                    and result['binding'] == {'project': project, 'workspace_id': scope.key.workspace_id,
                        'project_id': scope.key.project_id, 'repository_id': scope.repository_id,
                        'repository': source.repository}, 'ordinary_grant_project_binding_changed')
            if project != 'OffMenu' or result['evidence_sha256'] is not None:
                pinned_sha(result['evidence_sha256'])
        except AuthorityUnavailable:
            self._diagnostic(None, 'unavailable', 'grant_project_unavailable', started, operation=correlation)
            raise
        except Hold:
            self._diagnostic(None, 'hold', 'grant_project_refused', started, operation=correlation)
            raise
        self._diagnostic(None, 'authenticated', 'grant_project_verified', started, operation=correlation)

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
        require(type(original) is FirstOrdinaryGrant and original.worker_session != self._control.session_id,
                'ordinary_grant_original_required')
        return self._call_verified_original(original)

    def _call_verified_original(self, original, *, path="/v1/grant"):
        require(path in ("/v1/grant", "/v1/ordinary/delivery/continue"), "ordinary_grant_route")
        started = monotonic()
        diagnostic = lambda outcome, reason: self._diagnostic(original, outcome, reason, started)
        # Separate enrolled owner actions validate their exact approved types.
        # Public ordinary entry remains first-only.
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
            try:
                reply = self._after_reservation(original)
            except AuthorityUnavailable:
                diagnostic('unavailable', 'grant_initial_original_unknown')
                raise
            diagnostic('observed', 'grant_initial_original_verified')
            return reply

        try:
            status = self._transport.request('/v1/status')
            require(type(status) is dict and status.get('role') == 'control'
                    and all(status.get(k) == v for k, v in asdict(self._control).items())
                    and status.get('installation_sha256') == status.get('commissioned_sha256') == self._installation,
                    'ordinary_grant_control_status_changed')
        except AuthorityUnavailable:
            diagnostic('unavailable', 'grant_control_status_unavailable')
            raise
        except Hold:
            diagnostic('hold', 'grant_control_status_refused')
            raise
        diagnostic('authenticated', 'grant_control_status_verified')
        try:
            prior = self._observe(original)
        except AuthorityUnavailable:
            diagnostic('unavailable', 'grant_initial_original_unknown')
            raise
        diagnostic('observed' if prior is not None else 'absent',
                   'grant_initial_original_verified' if prior is not None else 'grant_initial_original_absent')
        with _handoff_directory(self._directory) as fd:
            try:
                diagnostic('observed', 'grant_original_prepublish')
                _publish_private_original(fd, _NAME, record, prefix='.ordinary-grant-')
            except FileExistsError:
                won = False
            else:
                won = True
            require(_retained_handoff_bytes(fd, _NAME, _LIMIT) == record,
                    'ordinary_grant_original_changed')
        diagnostic('authenticated', 'grant_original_published' if won else 'grant_original_retained')
        if prior is not None:
            diagnostic('authenticated', 'grant_acknowledged')
            return prior
        if not won:
            try:
                reply = self._after_reservation(original)
            except AuthorityUnavailable:
                diagnostic('unavailable', 'grant_acknowledgement_unknown')
                raise
            diagnostic('authenticated', 'grant_acknowledged')
            return reply
        try:
            diagnostic('observed', 'grant_submit')
            reply = self._transport.request(path, original.body())
        except AuthorityUnavailable:
            try:
                reply = self._after_reservation(original)
            except Hold:
                diagnostic('unavailable', 'grant_acknowledgement_unknown')
                raise AuthorityUnavailable('ordinary_grant_original_outcome_unknown') from None
        try:
            receipt = self._receipt(original, reply)
        except Hold:
            diagnostic('hold', 'grant_receipt_refused')
            raise
        diagnostic('authenticated', 'grant_acknowledged')
        return receipt

class StandingFirstOrdinaryGrantCaller(FixedOrdinaryGrantCaller):
    """Selected normal edition only; typed fresh absence is scope authenticated."""
    def _observe(self, original):
        require(type(original) is FirstOrdinaryGrant,'ordinary_grant_original_required')
        reply=self._transport.request('/v1/ordinary/delivery/initial-original',
            {'original':original.body()},allow_absent=True)
        if reply=={'reserved':True}:
            raise AuthorityUnavailable('ordinary_grant_original_outcome_unknown')
        return None if reply is None else self._receipt(original,reply)
