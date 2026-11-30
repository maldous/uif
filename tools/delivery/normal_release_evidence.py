"""Pure evidence projection for one normal upgrade, never an installer or a gate."""

from dataclasses import asdict, dataclass
from pathlib import PurePosixPath

from commit_commissioned_normal_upgrade import UpgradeOriginal, _target, encode_upgrade_original
from commissioned_normal_service import UNIT
from guarded_service_upgrade import digest, encode, hash_pin, require
from install_commissioned_normal_selection import _MANAGER_RESULTS

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import wire
from uif.quota_handoff import token
from uif.stokowski_cloudflare.startup_control_original import NormalActivationOriginal, _acknowledged


@dataclass(frozen=True)
class ControlObservation:
    """Verified same-original Control readback, supplied by its existing reader."""

    original: NormalActivationOriginal
    fingerprint: str
    installation_sha256: str
    identity: AuthorityIdentity
    manager_observation: dict
    reply: dict


@dataclass(frozen=True)
class NativeStartupObservation:
    """Independent effective manager and native startup evidence for one invocation."""

    invocation_id: str
    selector_sha256: str
    installation_sha256: str
    manager_observation_sha256: str
    native_observation_sha256: str
    unit: str
    stage: str
    identity: AuthorityIdentity
    coordinator_epoch: int


@dataclass(frozen=True)
class NativePollObservation:
    """A separate tracker poll readback, not configured roster or dispatch proof."""

    project: str
    invocation_id: str
    installation_sha256: str
    coordinator_epoch: int
    poll_observation_sha256: str


def render_release_evidence(original, selector, dropin, *, enabled_projects=(),
                            installed=None, control=None, startup=None, polls=()):
    """Return canonical bytes for the supplied prefix of release observations.

    Callers supply independently retained observations and their pins through
    established readers. This function does not obtain or authenticate them,
    check current liveness, decide release acceptance, or authorize anything.
    Rebuild from the same immutable original as observations arrive. Missing
    evidence stays absent rather than turning into a success flag.
    """
    require(type(original) is UpgradeOriginal and type(selector) is bytes and type(dropin) is bytes,
            'release_evidence_original_shape')
    selected = _target(original, selector, dropin)
    original_sha = digest(encode_upgrade_original(original))
    require(type(enabled_projects) is tuple and len(enabled_projects) <= 64
            and all(type(name) is str for name in enabled_projects)
            and len(set(enabled_projects)) == len(enabled_projects)
            and type(polls) is tuple and len(polls) <= 64,
            'release_evidence_projects_shape')
    for name in enabled_projects:
        token(name)
    evidence = {'schema': 'uif.foo-normal-release-evidence/1',
                'candidate': {'operation_id': original.operation_id, 'original_sha256': original_sha,
                              'archive_sha256': original.staged.archive_sha256,
                              'selector_sha256': original.approved_normal_selector_sha256,
                              'dropin_sha256': original.approved_normal_dropin_sha256,
                              'selected': selected, 'enabled_projects': sorted(enabled_projects)},
                'disk': None, 'control': None, 'native_startup': None, 'native_polls': []}
    if installed is not None:
        stage_receipt = encode({'schema': 'uif.foo-normal-runtime-staged/1', **vars(original.staged)})
        selection_receipt = encode({'schema': 'uif.foo-normal-upgrade-disk-commit/1',
                                    'operation_id': original.operation_id, 'intent_sha256': original_sha})
        exact = {'status': 'normal_pair_committed_on_disk', 'operation_id': original.operation_id,
                 'release_sha256': original.staged.members_sha256,
                 'staging_receipt_sha256': digest(stage_receipt),
                 'selection_receipt_sha256': digest(selection_receipt),
                 'installation_accepted': False, 'native_startup_verified': False}
        require(type(installed) is dict and installed.keys() == exact.keys() | {'manager_status'}
                and all(installed[k] == v for k, v in exact.items())
                and installed['installation_accepted'] is False and installed['native_startup_verified'] is False
                and type(installed['manager_status']) is str and installed['manager_status'] in _MANAGER_RESULTS,
                'release_evidence_disk_binding')
        evidence['disk'] = installed

    if control is not None:
        require(type(control) is ControlObservation and type(control.original) is NormalActivationOriginal
                and installed is not None and type(control.identity) is AuthorityIdentity
                and hash_pin(control.installation_sha256)
                and control.original.fingerprint() == control.fingerprint
                and control.original.stage == PurePosixPath(selected['stage']).name
                and control.original.session_id != control.identity.session_id, 'release_evidence_control_binding')
        manager = control.manager_observation
        require(type(manager) is dict and manager == {
                    'status':'effective_normal_stopped_same_original_observation', 'unit':UNIT,
                    'native_startup_verified':False, 'installation_accepted':False}
                and manager['native_startup_verified'] is False and manager['installation_accepted'] is False
                and control.original.evidence_sha256 == digest(wire({'installation':installed, 'manager':manager})),
                'release_evidence_control_observation')
        ack = _acknowledged(control.original, control.reply)
        evidence['control'] = {'original_fingerprint': control.fingerprint,
                               'installation_sha256': control.installation_sha256,
                               'identity': asdict(control.identity), 'manager_observation': manager,
                               'acknowledgement': ack}

    if startup is not None:
        require(type(startup) is NativeStartupObservation and control is not None
                and startup.unit == UNIT and startup.stage == control.original.stage
                and type(startup.identity) is AuthorityIdentity
                and startup.identity.session_id == control.original.session_id
                and all(getattr(startup.identity, name) == getattr(control.identity, name)
                        for name in ('authority_id', 'deployment_sha256', 'policy_sha256'))
                and type(startup.coordinator_epoch) is int and startup.coordinator_epoch == control.original.startup_epoch
                and startup.installation_sha256 == control.installation_sha256
                and startup.selector_sha256 == original.approved_normal_selector_sha256
                and hash_pin(startup.manager_observation_sha256) and hash_pin(startup.native_observation_sha256)
                and startup.manager_observation_sha256 != startup.native_observation_sha256,
                'release_evidence_native_startup_binding')
        token(startup.invocation_id)
        evidence['native_startup'] = asdict(startup)

    for poll in polls:
        require(type(poll) is NativePollObservation and startup is not None
                and poll.project in enabled_projects and poll.invocation_id == startup.invocation_id
                and poll.installation_sha256 == startup.installation_sha256
                and type(poll.coordinator_epoch) is int and poll.coordinator_epoch == startup.coordinator_epoch
                and hash_pin(poll.poll_observation_sha256)
                and poll.poll_observation_sha256 not in (
                    startup.native_observation_sha256, startup.manager_observation_sha256),
                'release_evidence_poll_binding')
    require(len({poll.project for poll in polls}) == len(polls)
            and len({poll.poll_observation_sha256 for poll in polls}) == len(polls),
            'release_evidence_poll_duplicate')
    evidence['native_polls'] = [asdict(poll) for poll in sorted(polls, key=lambda p:p.project)]
    return encode(evidence)
