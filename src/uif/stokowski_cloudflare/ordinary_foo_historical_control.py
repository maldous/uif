"""Settle the one sealed historical review through the enrolled Control role.

This is a recovery launcher, not a generic completion endpoint.  It reads one
root-pinned configuration and one root-sealed packet, then uses the same
historical completion original on every retry.
"""

from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, digest, require, wire
from ..shared_issue_coordinator import _fence
from .historical_completion_caller import (
    FixedHistoricalCompletionCaller,
    ReviewedHistoricalCompletion,
)
from .native_composition import OrdinaryCompletionSignal
from .ordinary_completion_recovery_transport import (
    bind_native_completion_result_client,
)
from .ordinary_foo_reviewer_host_binding import read_foo_historical_review_packet
from .ordinary_review_journal import ReviewCustody, verified_review_verdict
from .ordinary_review_read_transport import bind_reviewer_verdict_read_client
from .ordinary_role_assembly import load_enrolled_assembly
from .ordinary_owner_transport import OwnerEndpoint
from .remote_authority import AccessTransport, protected_record


_CONFIG = Path('/etc/uif/ordinary-uif1348/recovery/control.json')
_PIN_ENV = 'UIF_FOO_HISTORICAL_CONTROL_CONFIG_SHA256'
_UNIT = 'uif1353-historical-control.service'
_RUNTIME = Path('/run/uif-1353-review-recovery')
_SCHEMA = 'uif.ordinary-foo-historical-control/1'


def _path(value):
    require(type(value) is str, 'ordinary_historical_control_path')
    path = Path(value)
    require(path.is_absolute() and path != Path('/') and '..' not in path.parts,
            'ordinary_historical_control_path')
    return path


def _identity(value):
    require(type(value) is dict and set(value) == {
        'authority_id', 'deployment_sha256', 'policy_sha256', 'session_id',
    }, 'ordinary_historical_control_identity')
    return AuthorityIdentity(**value)


def _endpoint(value, *, relative, uid):
    require(type(value) is dict and set(value) == {'path', 'uid'} and value['uid'] == uid
            and value['path'] == str(_RUNTIME / relative),
            'ordinary_historical_control_endpoint')
    return OwnerEndpoint(_RUNTIME / relative, uid)


@dataclass(frozen=True)
class HistoricalControlConfig:
    release_sha256: str
    installation_sha256: str
    coordinator_epoch: int
    control_uid: int
    control_gid: int
    control_identity: AuthorityIdentity
    authority_origin: str
    credential_file: Path
    systemd_credential_unit: str
    control_manifest: Path
    control_manifest_sha256: str
    historical_packet_sha256: str
    native_completion_endpoint: OwnerEndpoint
    reviewer_verdict_endpoint: OwnerEndpoint
    completion_root: Path
    custody: ReviewCustody

    def __post_init__(self):
        require((self.control_uid, self.control_gid) == (983, 975)
                and type(self.coordinator_epoch) is int and self.coordinator_epoch > 0
                and self.systemd_credential_unit == _UNIT
                and self.credential_file == Path('/run/credentials') / _UNIT / 'authority-access.json'
                and self.control_manifest == Path('/etc/uif/ordinary-uif1348/control-role.json')
                and self.native_completion_endpoint.uid == self.custody.native_uid == 1000
                and self.reviewer_verdict_endpoint.uid == self.custody.reviewer_uid == 883
                and self.completion_root.is_absolute() and self.completion_root != Path('/')
                and self.custody.native_uid != self.control_uid
                and self.custody.reviewer_uid != self.control_uid,
                'ordinary_historical_control_config')
        for pin in (self.release_sha256, self.installation_sha256,
                    self.control_manifest_sha256, self.historical_packet_sha256):
            pinned_sha(pin)
        require(self.authority_origin.startswith('https://'),
                'ordinary_historical_control_config')


def _config():
    expected = pinned_sha(os.environ.get(_PIN_ENV, ''))
    value = protected_record(_CONFIG)
    require(type(value) is dict and value.get('schema') == _SCHEMA
            and digest(value) == expected, 'ordinary_historical_control_pin')
    try:
        require(set(value) == {
            'schema', 'release_binding_sha256', 'installation_sha256', 'coordinator_epoch',
            'control_uid', 'control_gid', 'control_identity', 'authority_origin',
            'credential_file', 'systemd_credential_unit', 'control_manifest',
            'control_manifest_sha256', 'historical_packet_sha256',
            'native_completion_endpoint', 'reviewer_verdict_endpoint',
            'completion_root', 'custody',
        }, 'ordinary_historical_control_shape')
        custody = value['custody']
        require(type(custody) is dict and set(custody) == {
            'directory', 'reviewer', 'reviewer_uid', 'native_uid',
        }, 'ordinary_historical_control_custody')
        return HistoricalControlConfig(
            pinned_sha(value['release_binding_sha256']),
            pinned_sha(value['installation_sha256']),
            value['coordinator_epoch'],
            value['control_uid'],
            value['control_gid'],
            _identity(value['control_identity']),
            value['authority_origin'],
            _path(value['credential_file']),
            value['systemd_credential_unit'],
            _path(value['control_manifest']),
            pinned_sha(value['control_manifest_sha256']),
            pinned_sha(value['historical_packet_sha256']),
            _endpoint(value['native_completion_endpoint'], relative='native/control-read.sock', uid=1000),
            _endpoint(value['reviewer_verdict_endpoint'], relative='reviewer/verdict-read.sock', uid=883),
            _path(value['completion_root']),
            ReviewCustody(_path(custody['directory']), _identity(custody['reviewer']),
                          custody['reviewer_uid'], custody['native_uid']),
        )
    # ``Hold`` is deliberately not normalized here: callers must retain the
    # precise fixed-binding refusal instead of treating a wrong endpoint as an
    # interchangeable malformed configuration.
    except (KeyError, TypeError):
        raise Hold('ordinary_historical_control_shape') from None


def _attestation_original(*, review_original, native_original, signal):
    return digest({
        'schema': 'uif.historical-review-attestation/1',
        'review_original': review_original,
        'native_original': native_original,
        'signal': asdict(signal),
    })


def _load(config):
    require(os.getuid() == os.geteuid() == config.control_uid
            and os.getegid() == config.control_gid
            and Path(os.environ.get('CREDENTIALS_DIRECTORY', '')) ==
                Path('/run/credentials') / _UNIT,
            'ordinary_historical_control_identity')
    assembly = load_enrolled_assembly(
        config.control_manifest, expected_sha256=config.control_manifest_sha256)
    require(assembly.role == 'control' and assembly.uid == config.control_uid
            and assembly.gid == config.control_gid
            and assembly.release_sha256 == config.release_sha256
            and assembly.installation_sha256 == config.installation_sha256,
            'ordinary_historical_control_assembly')
    packet, request, proof, native = read_foo_historical_review_packet(
        config.historical_packet_sha256)
    signal_data = native.get('signal')
    require(type(signal_data) is dict, 'ordinary_historical_control_signal')
    signal = OrdinaryCompletionSignal(**{**signal_data, 'fence': _fence(signal_data['fence'])})
    review_original = packet['review_original']
    native_original = native.get('native_original')
    require(type(native_original) is str and native.get('schema') ==
                'uif.bootstrap-historical-review-input/1'
            and native.get('review_original') == review_original
            and native.get('signal_sha256') == digest(asdict(signal))
            and digest({'schema': 'uif.ordinary-review-run/1', 'signal': asdict(signal)}) ==
                review_original
            and request.get('original_id') == review_original
            and signal.project == 'UIF'
            and native.get('realm_epoch') == signal.fence.coordinator_epoch == config.coordinator_epoch
            and native.get('authority_installation_sha256') == config.installation_sha256
            and proof.get('schema') == 'uif.bootstrap-historical-review-proof/1'
            and proof.get('review_original') == review_original
            and proof.get('native_input_sha256') == digest(native)
            and proof.get('claim_request_id') == signal.claim_request_id
            and proof.get('no_write') is True
            and proof.get('control_identity') == asdict(config.control_identity),
            'ordinary_historical_control_packet')
    pinned_sha(native_original)
    return native, signal, review_original, native_original


def run(mode):
    """Read or attest the one sealed review original through current Control."""
    require(mode in {'check', 'attest'}, 'ordinary_historical_control_mode')
    config = _config()
    native, signal, review_original, native_original = _load(config)
    transport = AccessTransport(config.authority_origin, config.credential_file,
                                systemd_credential_unit=config.systemd_credential_unit)
    status = transport.request('/v1/status')
    require(type(status) is dict and status.get('role') == 'control'
            and status.get('stopped') is False
            and status.get('installation_sha256') == config.installation_sha256
            and status.get('commissioned_sha256') == config.installation_sha256
            and status.get('coordinator_epoch') == config.coordinator_epoch
            and all(status.get(key) == value for key, value in
                    asdict(config.control_identity).items()),
            'ordinary_historical_control_authority')
    request_id = _attestation_original(
        review_original=review_original, native_original=native_original, signal=signal)
    read_verdict = bind_reviewer_verdict_read_client(
        endpoint=config.reviewer_verdict_endpoint, reviewer=config.custody.reviewer,
        control_uid=config.control_uid, release_sha256=config.release_sha256)
    verdict = read_verdict(signal)
    if mode == 'check' or verdict is None or verdict.accepted is not True:
        return {
            'review_original': review_original,
            'attestation_original': request_id,
            'verdict': None if verdict is None else verdict.accepted,
        }
    read_native = bind_native_completion_result_client(
        endpoint=config.native_completion_endpoint, owner_uid=config.control_uid,
        release_sha256=config.release_sha256)
    result = read_native(signal)
    require(result is not None and result.native_original_id == native_original
            and sha256(result.intent_raw).hexdigest() == native['intent_sha256']
            and sha256(result.result_raw).hexdigest() == native['result_sha256']
            and verified_review_verdict(config.custody, result, verdict=True) == verdict,
            'ordinary_historical_control_reviewed_result')
    reviewed = ReviewedHistoricalCompletion(
        request_id, signal.fence, signal.attempt_id, signal.claim_request_id,
        signal.grant_sha256, signal.run, native_original, result.intent_raw,
        result.result_raw, result.result_text, verdict.intent_sha256,
        result.report_operation, verdict.report_sha256)
    require(reviewed.request()[1] == signal.completion_sha256,
            'ordinary_historical_control_completion_changed')
    journal = config.completion_root / ('historical-' + request_id)
    journal.mkdir(exist_ok=True, mode=0o700)
    receipt = FixedHistoricalCompletionCaller(
        transport, control_identity=config.control_identity,
        installation_sha256=config.installation_sha256,
        original_directory=journal, resolve_reviewed_original=lambda: reviewed)()
    return {
        'review_original': review_original,
        'attestation_original': request_id,
        'completion_receipt': receipt['completion']['receipt_sha256'],
    }


def main(argv=None):
    import sys
    values = sys.argv[1:] if argv is None else argv
    require(values in (['check'], ['attest']), 'ordinary_historical_control_arguments')
    print(wire(run(values[0])).decode())


if __name__ == '__main__':
    main()
