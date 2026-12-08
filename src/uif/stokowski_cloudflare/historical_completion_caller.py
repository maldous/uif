"""Fixed enrolled Control caller for an independently reviewed historical original."""

from dataclasses import asdict, dataclass
from pathlib import Path

from ..effect_authority import AuthorityIdentity, ClaimFence, Operation, pinned_sha
from ..handoff_store import Hold, digest, require, wire
from ..quota_handoff import token
from .native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .read_only_settlement import accepted_completion, completion_digest, verified_native_result
from .remote_authority import AuthorityUnavailable, is_authority_transport

_NAME = 'historical-completion.original'
_LIMIT = 16_384
_ATTEST = '/v1/completion/historical/attest'


@dataclass(frozen=True)
class ReviewedHistoricalCompletion:
    """Output of the installed owner resolver, never request-body input.

    The resolver must obtain independently accepted pins from protected
    custody, bind them to this retained claim, and verify the original
    report binding or documented suppression. It must not infer absence
    from a timeout or accept candidate-supplied pins as review.
    """

    request_id: str
    fence: ClaimFence
    attempt_id: str
    claim_request_id: str
    grant_sha256: str
    run: int
    native_original_id: str
    intent_raw: bytes
    result_raw: bytes
    result_text: str
    accepted_intent_sha256: str
    accepted_result_sha256: str
    report_operation: Operation | None
    accepted_report_sha256: str

    def request(self):
        require(type(self.fence) is ClaimFence, 'historical_completion_fence')
        for value in (self.request_id, self.attempt_id, self.claim_request_id, self.native_original_id):
            token(value)
        require(type(self.run) is int and 0 < self.run <= (1 << 53) - 1,
                'historical_completion_run')
        intent, result = verified_native_result(self.intent_raw, self.result_raw, self.fence,
            self.attempt_id, self.native_original_id, self.result_text)
        require(intent == pinned_sha(self.accepted_intent_sha256)
                and result == pinned_sha(self.accepted_result_sha256),
                'historical_completion_reviewed_bytes_changed')
        report = self.report_operation
        disposition = {'kind': 'suppressed'}
        if report is not None:
            expected = digest({'attempt': self.attempt_id, 'issue': self.fence.scope.key.issue_id,
                               'slot': '_publish_run_report', 'kind': 'comment'})
            require(type(report) is Operation and report.fence == self.fence
                    and report.original_id == expected, 'historical_completion_report_changed')
            disposition = {'kind': 'exact-original-absent', 'operation_sha256': digest(asdict(report))}
        require(digest(disposition) == pinned_sha(self.accepted_report_sha256),
                'historical_completion_reviewed_report_changed')
        body = {'request_id': self.request_id, 'fence': asdict(self.fence), 'attempt_id': self.attempt_id,
                'claim_request_id': self.claim_request_id, 'grant_sha256': pinned_sha(self.grant_sha256),
                'run': self.run, 'intent_sha256': intent, 'result_sha256': result,
                'report_operation': None if report is None else asdict(report)}
        receipt = completion_digest(fence=self.fence, attempt_id=self.attempt_id, run=self.run,
            intent_sha256=intent, result_sha256=result, report_disposition=disposition)
        return body, receipt


class FixedHistoricalCompletionCaller:
    """One protected original directory per operation; no release or publication."""

    def __init__(self, transport, *, control_identity, installation_sha256, original_directory,
                 resolve_reviewed_original):
        require(is_authority_transport(transport) and type(control_identity) is AuthorityIdentity
                and callable(resolve_reviewed_original), 'historical_completion_owner_binding')
        self._transport = transport
        self._control = control_identity
        self._installation = pinned_sha(installation_sha256)
        self._directory = Path(original_directory)
        self._resolve = resolve_reviewed_original

    def __call__(self):
        original = self._resolve()
        require(type(original) is ReviewedHistoricalCompletion, 'historical_completion_original_required')
        body, expected = original.request()
        identity = asdict(self._control)
        require(original.fence.owner_session != self._control.session_id
                and all(body['fence'][key] == identity[key] for key in (
                    'authority_id', 'deployment_sha256', 'policy_sha256')),
                'historical_completion_control_realm')
        record = wire({'route': _ATTEST, 'body': body, 'control': identity,
                       'installation_sha256': self._installation})
        require(len(record) <= _LIMIT, 'historical_completion_original_size')

        def verified(reply):
            require(type(reply) is dict and reply.keys() == {'completion'}
                    and accepted_completion(reply['completion'], original.fence, expected),
                    'historical_completion_receipt_unverified')
            return reply

        def observe():
            reply = self._transport.request('/v1/transition/original', {
                'installation_sha256': self._installation, 'session_id': self._control.session_id,
                'request_id': original.request_id,
            }, allow_absent=True)
            return None if reply is None else verified(reply)

        def after_reservation():
            observed = observe()
            if observed is None:
                raise AuthorityUnavailable('historical_completion_original_outcome_unknown')
            return observed

        with _handoff_directory(self._directory) as fd:
            try:
                raw = _retained_handoff_bytes(fd, _NAME, _LIMIT)
            except FileNotFoundError:
                raw = None
        if raw is not None:
            require(raw == record, 'historical_completion_original_changed')
            return after_reservation()

        status = self._transport.request('/v1/status')
        epoch = status.get('coordinator_epoch') if type(status) is dict else None
        require(type(status) is dict and status.get('role') == 'control' and status.get('stopped') is False
                and all(status.get(key) == value for key, value in identity.items())
                and status.get('installation_sha256') == status.get('commissioned_sha256') == self._installation
                and type(epoch) is int and epoch == original.fence.coordinator_epoch,
                'historical_completion_control_status_changed')
        prior = observe()
        # Only an authenticated, exact historical proof can authorize first
        # submission. Worker independently rechecks claim and report state.
        proof_body = {key: body[key] for key in ('fence', 'attempt_id', 'claim_request_id', 'grant_sha256')}
        if prior is None:
            proof = self._transport.request('/v1/claim/historical', proof_body)
            require(type(proof) is dict and proof.keys() == {'no_write', 'historical_binding_sha256'}
                    and proof['no_write'] is True and proof['historical_binding_sha256'] == digest({
                        'schema': 'uif.historical-no-write-claim/1', **proof_body}),
                    'historical_completion_claim_proof_unverified')

        with _handoff_directory(self._directory) as fd:
            try:
                _publish_private_original(fd, _NAME, record, prefix='.historical-completion-')
            except FileExistsError:
                won = False
            else:
                won = True
            require(_retained_handoff_bytes(fd, _NAME, _LIMIT) == record,
                    'historical_completion_original_changed')
        if prior is not None:
            return prior
        if not won:
            return after_reservation()
        try:
            return verified(self._transport.request(_ATTEST, body))
        except Hold:
            return after_reservation()
