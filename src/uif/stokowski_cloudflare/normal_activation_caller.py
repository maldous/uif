"""Fixed normal-activation action inside the existing trusted control owner.

The owner supplies its already-configured transport and verified installation
resolver. This library neither locates credentials nor verifies host installation.
One private operation directory retains one original forever: after reservation,
all invocations only observe it, including crashes before the first network send.
An acknowledgement remains distinct from native startup or useful runtime.
"""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import decode, require, wire
from .native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .remote_authority import is_authority_transport
from .startup_control_original import (
    NormalActivationOriginal, UNIT, observe_original, submit_original_attempt,
)

_ORIGINAL = 'normal-activation.original'
_LIMIT = 16_384


class FixedNormalActivationCaller:
    """One owner-bound action, with no endpoint, credential or command arguments.

    ``resolve_verified_installation`` is an existing trusted owner port. It must
    verify the exact installed stage/native binding and original commissioning
    evidence, returning (NormalActivationOriginal, exact evidence bytes,
    expected_stopped). Its evidence bytes contain the actual existing installer
    receipt and independent manager readback as ``installation`` and ``manager``.
    Shape/hash checks here do not authenticate those observations or grant access.
    ``original_directory`` is the owner's existing private, operation-scoped
    receipt directory; it must already exist. Never delete it to retry a send.
    """

    def __init__(self, control_transport, *, control_identity, native_identity,
                 installation_sha256, original_directory, resolve_verified_installation):
        require(is_authority_transport(control_transport)
                and type(control_identity) is AuthorityIdentity
                and type(native_identity) is AuthorityIdentity
                and control_identity.session_id != native_identity.session_id
                and all(getattr(control_identity, k) == getattr(native_identity, k)
                        for k in ('authority_id', 'deployment_sha256', 'policy_sha256'))
                and callable(resolve_verified_installation), 'normal_control_owner_binding')
        pinned_sha(installation_sha256)
        self._transport = control_transport
        self._control = control_identity
        self._native = native_identity
        self._installation = installation_sha256
        self._directory = Path(original_directory)
        self._resolve = resolve_verified_installation

    def _record(self, original):
        return {'original': asdict(original), 'fingerprint': original.fingerprint(),
                'control_identity': asdict(self._control), 'native_identity': asdict(self._native),
                'installation_sha256': self._installation}

    def _retained(self, raw):
        record = decode(raw, limit=_LIMIT)
        require(type(record) is dict and record.keys() == {
            'original', 'fingerprint', 'control_identity', 'native_identity', 'installation_sha256'},
            'normal_control_retained_original')
        try:
            original = NormalActivationOriginal(**record['original'])
        except (TypeError, KeyError):
            require(False, 'normal_control_retained_original')
        require(original.session_id == self._native.session_id and wire(self._record(original)) == raw,
                'normal_control_retained_original')
        return original

    def _observe(self, original):
        return observe_original(original, recorded_fingerprint=original.fingerprint(),
                                installation_sha256=self._installation,
                                control_session_id=self._control.session_id,
                                read=self._transport.request)

    def _fresh(self):
        original, evidence, stopped = self._resolve()
        require(type(original) is NormalActivationOriginal and original.session_id == self._native.session_id
                and type(evidence) is bytes and 0 < len(evidence) <= _LIMIT and type(stopped) is bool
                and sha256(evidence).hexdigest() == original.evidence_sha256,
                'normal_control_installation_evidence')
        facts = decode(evidence, limit=_LIMIT)
        require(type(facts) is dict and facts.keys() == {'installation', 'manager'},
                'normal_control_installation_evidence')
        installed, manager = facts['installation'], facts['manager']
        require(type(installed) is dict and installed.keys() == {
            'status', 'operation_id', 'release_sha256', 'staging_receipt_sha256',
            'selection_receipt_sha256', 'manager_status', 'installation_accepted', 'native_startup_verified'}
            and installed['status'] == 'normal_pair_committed_on_disk'
            and installed['installation_accepted'] is False and installed['native_startup_verified'] is False
            and type(manager) is dict and manager == {
                'status': 'effective_normal_stopped_same_original_observation', 'unit': UNIT,
                'installation_accepted': False, 'native_startup_verified': False}
            and manager['installation_accepted'] is False and manager['native_startup_verified'] is False
            and type(installed['manager_status']) is str and installed['manager_status'] in {
                'disk_release_differs', 'manager_observation_changed', 'manager_readback_unavailable',
                'disk_matches_manager_reload_needed', 'disk_matches_effective_manager_differs',
                'effective_normal_not_stopped', 'effective_normal_start_history_changed',
                'effective_normal_stopped_same_original_observation'}, 'normal_control_installation_evidence')
        for key in ('operation_id', 'release_sha256', 'staging_receipt_sha256', 'selection_receipt_sha256'):
            pinned_sha(installed[key])
        status = self._transport.request('/v1/status')
        require(type(status) is dict and all(status.get(k) == v for k, v in asdict(self._control).items())
                and status.get('role') == 'control'
                and status.get('installation_sha256') == status.get('commissioned_sha256') == self._installation
                and type(status.get('coordinator_epoch')) is int
                and status['coordinator_epoch'] == original.expected_coordinator_epoch
                and type(status.get('stopped')) is bool and status['stopped'] is stopped
                and 'normal_startup_request_id' in status
                and status['normal_startup_request_id'] == original.previous_request_id
                and original.startup_epoch == original.expected_coordinator_epoch + int(stopped),
                'normal_control_status_changed')
        return original

    def __call__(self):
        # Inspect the original before consulting mutable installation/status.
        # A missing response, changed host, or health failure never reopens send.
        with _handoff_directory(self._directory) as fd:
            try:
                raw = _retained_handoff_bytes(fd, _ORIGINAL, _LIMIT)
            except FileNotFoundError:
                raw = None
        if raw is not None:
            return self._observe(self._retained(raw))
        original = self._fresh()
        raw = wire(self._record(original))
        with _handoff_directory(self._directory) as fd:
            try:
                _publish_private_original(fd, _ORIGINAL, raw, prefix='.normal-activation-')
            except FileExistsError:
                winner = self._retained(_retained_handoff_bytes(fd, _ORIGINAL, _LIMIT))
            else:
                require(_retained_handoff_bytes(fd, _ORIGINAL, _LIMIT) == raw,
                        'normal_control_retained_original')
                winner = None
        if winner is not None:
            return self._observe(winner)
        return submit_original_attempt(original, recorded_fingerprint=original.fingerprint(),
                                       installation_sha256=self._installation,
                                       control_session_id=self._control.session_id,
                                       request=self._transport.request)
