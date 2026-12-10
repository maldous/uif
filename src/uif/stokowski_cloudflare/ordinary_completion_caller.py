"""Existing Control owner's once-only attestation of a current ordinary result."""
from dataclasses import asdict
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from ..quota_handoff import token
from ..shared_issue_coordinator import _fence
from .historical_completion_caller import ReviewedHistoricalCompletion
from .native_composition import _handoff_directory, _publish_private_original, _retained_handoff_bytes
from .read_only_settlement import accepted_completion, completion_digest
from .remote_authority import AuthorityUnavailable, is_authority_transport


class ReviewedOrdinaryCompletion(ReviewedHistoricalCompletion):
    """Exact independently accepted bytes from the protected owner resolver.

    The shared input grammar is the same as historical completion; the
    receiver authorizes only a current claim for this path.
    """


_ROUTE = '/v1/completion/ordinary/attest'
_NAME = 'ordinary-completion.original'
_LIMIT = 16_384


class FixedOrdinaryCompletionCaller:
    """Private Control mount for one immutable original; no other effects."""

    def __init__(self, transport, *, control_identity, installation_sha256,
                 original_directory, resolve_reviewed_original):
        require(is_authority_transport(transport) and type(control_identity) is AuthorityIdentity
                and callable(resolve_reviewed_original), 'ordinary_completion_owner_binding')
        self._transport = transport
        self._control = control_identity
        self._installation = pinned_sha(installation_sha256)
        self._directory = Path(original_directory)
        self._resolve = resolve_reviewed_original

    def __call__(self, *, expected_retained=None):
        identity = asdict(self._control)

        def record(body):
            return wire({'route': _ROUTE, 'body': body, 'control': identity,
                         'installation_sha256': self._installation})

        def retained():
            with _handoff_directory(self._directory) as fd:
                try:
                    return _retained_handoff_bytes(fd, _NAME, _LIMIT)
                except FileNotFoundError:
                    return None

        def verified(body, reply):
            fence = _fence(body['fence'])
            operation = body['report_operation']
            disposition = ({'kind': 'suppressed'} if operation is None else
                           {'kind': 'exact-original-absent', 'operation_sha256': digest(operation)})
            expected = completion_digest(fence=fence, attempt_id=body['attempt_id'], run=body['run'],
                intent_sha256=body['intent_sha256'], result_sha256=body['result_sha256'],
                report_disposition=disposition)
            require(type(reply) is dict and reply.keys() == {'completion'}
                    and accepted_completion(reply['completion'], fence, expected),
                    'ordinary_completion_receipt_unverified')
            return reply

        def observe(body, *, missing_allowed=False):
            token(body['request_id'])
            reply = self._transport.request('/v1/transition/original', {
                'installation_sha256': self._installation, 'session_id': self._control.session_id,
                'request_id': body['request_id'],
            }, allow_absent=True)
            if reply is not None:
                return verified(body, reply)
            if not missing_allowed:
                raise AuthorityUnavailable('ordinary_completion_original_outcome_unknown')
            return None

        prior = retained()
        if expected_retained is not None:
            require(type(expected_retained) is bytes and prior == expected_retained,
                    'ordinary_completion_retained_original_changed')
        if prior is not None:
            # The live workspace may already be settled. No new review or
            # mutable result input is needed to reconcile a reserved original.
            body = decode(prior, limit=_LIMIT)['body']
            require(prior == record(body), 'ordinary_completion_original_changed')
            return observe(body)

        reviewed = self._resolve()
        require(type(reviewed) is ReviewedOrdinaryCompletion, 'ordinary_completion_original_required')
        body, _ = reviewed.request()
        require(reviewed.fence.owner_session != self._control.session_id
                and all(body['fence'][key] == identity[key] for key in (
                    'authority_id', 'deployment_sha256', 'policy_sha256')),
                'ordinary_completion_control_realm')
        raw = record(body)
        require(len(raw) <= _LIMIT, 'ordinary_completion_original_size')
        reply = observe(body, missing_allowed=True)
        if reply is None:
            status = self._transport.request('/v1/status')
            epoch = status.get('coordinator_epoch') if type(status) is dict else None
            require(type(status) is dict and status.get('role') == 'control' and status.get('stopped') is False
                    and all(status.get(key) == value for key, value in identity.items())
                    and status.get('installation_sha256') == status.get('commissioned_sha256') == self._installation
                    and type(epoch) is int and epoch == reviewed.fence.coordinator_epoch,
                    'ordinary_completion_control_status_changed')

        with _handoff_directory(self._directory) as fd:
            try:
                _publish_private_original(fd, _NAME, raw, prefix='.ordinary-completion-')
            except FileExistsError:
                won = False
            else:
                won = True
            require(_retained_handoff_bytes(fd, _NAME, _LIMIT) == raw, 'ordinary_completion_original_changed')
        if reply is not None:
            return reply
        if not won:
            return observe(body)
        try:
            return verified(body, self._transport.request(_ROUTE, body))
        except Hold:
            return observe(body)
