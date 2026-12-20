"""Canonical read-only input for a planned normal-upgrade recovery stop.

This module intentionally records only bounded observations made by existing
owners.  It does not inspect a live authority, contact a provider, operate a
Pool, stop a unit, or call an installer.  In particular, its checkpoint is not
the ``effective_normal_stopped_same_original_observation`` that the protected
normal installer still requires.
"""

from dataclasses import asdict, dataclass
import re

import guarded_service_upgrade as guard


_SCHEMA = 'uif.foo-normal-upgrade-pending-checkpoint/1'
_HISTORICAL_CLAIM_REQUIRED = 'HistoricalClaimRequired'
_ADMISSION_ONLY = 'historical-admission-only-no-provider-send'
_UNIT = 'stokowski-foo.service'
_ADMISSION_ONLY_ORIGINALS = frozenset((
    '8a501081acb6ab64004ff510f04072ed9787bc99f1fcb4b0434feef759838b4f',
    '7dbdfa81d1e6429578eeacc2fb73654bf5aa71c724fef093ef0528c6c4102c47',
    '6eec7eb9a022354f039ac7f7a98e4ba7ab84ab537e68513c64da8c28c9f6e1c3',
    '1151d525da31b67cf9770ee615f0e3719f59b67ca177dff2ecd1c85107ef9ceb',
))
_ADMISSION_START_MARKERS = {
    '8a501081acb6ab64004ff510f04072ed9787bc99f1fcb4b0434feef759838b4f':
        '7abd8f9906a88cfe895cfd29f7c373565875f39c7dd8efb185cbee3982e7f593',
    '7dbdfa81d1e6429578eeacc2fb73654bf5aa71c724fef093ef0528c6c4102c47':
        '3ba44a0d04e1772a2624e2232aff00a44deb0e94e630e1ad0b249949dae3d9b4',
    '6eec7eb9a022354f039ac7f7a98e4ba7ab84ab537e68513c64da8c28c9f6e1c3':
        'b9adb6b2ef57dc81bc31ecd6fb57397c1a5994decb5aa71ec876940e12d1d5e0',
    '1151d525da31b67cf9770ee615f0e3719f59b67ca177dff2ecd1c85107ef9ceb':
        '21978c4df71ddd84af3a36ec0684026287b766cc56d963b2047f2d361177ece6',
}
_SETTLEMENT_ORIGINALS = frozenset((
    '5d124290c03b99f50b19ae782efe3dfe8901b09d10d17e22971f0790c04d1e55',
    '732e6a6bfe605a4bbd2f56359148c35b8dbcd6db07a383092a84bde6aca95475',
    '929dadf8316d971a411d30fbdada6421f8ac9499dbe3760e0df59a84df123563',
))
_CONTROL_HISTORICAL_READBACK = '01a2347c-5b0f-a6cb-8ff4-d4eb3d81d604'


def _pin(value, reason):
    guard.require(type(value) is str and guard.hash_pin(value), reason)
    return value


def _invocation(value):
    guard.require(type(value) is str and re.fullmatch(r'[0-9a-f]{32}', value) is not None
                  and int(value, 16) != 0, 'pending_checkpoint_manager_invocation')
    return value


@dataclass(frozen=True)
class RetainedSettlement:
    """One original with an existing durable author result, never a verdict."""

    original_id: str
    author_result_sha256: str
    custody_sha256: str
    native_disposition: str

    def __post_init__(self):
        _pin(self.original_id, 'pending_checkpoint_settlement_original')
        _pin(self.author_result_sha256, 'pending_checkpoint_settlement_result')
        _pin(self.custody_sha256, 'pending_checkpoint_settlement_custody')
        guard.require(self.native_disposition == _HISTORICAL_CLAIM_REQUIRED,
                      'pending_checkpoint_settlement_disposition')


@dataclass(frozen=True)
class AdmissionOnlyOriginal:
    """A retained admission original with explicit zero provider sends."""

    original_id: str
    start_marker_sha256: str
    observation_sha256: str
    disposition: str
    provider_send_count: int
    provider_intent_sha256: str | None
    codex_intent_or_result_count: int
    settlement_present: bool

    def __post_init__(self):
        _pin(self.original_id, 'pending_checkpoint_admission_original')
        _pin(self.start_marker_sha256, 'pending_checkpoint_admission_custody')
        _pin(self.observation_sha256, 'pending_checkpoint_admission_observation')
        guard.require(self.disposition == _ADMISSION_ONLY
                      and type(self.provider_send_count) is int and self.provider_send_count == 0
                      and self.provider_intent_sha256 is None
                      and type(self.codex_intent_or_result_count) is int
                      and self.codex_intent_or_result_count == 0
                      and self.settlement_present is False
                      and self.start_marker_sha256 == _ADMISSION_START_MARKERS.get(self.original_id),
                      'pending_checkpoint_admission_provider_send')


@dataclass(frozen=True)
class ManagerInvocationObservation:
    """Two matching bounded manager samples for the still-running predecessor."""

    unit: str
    invocation_id: str
    stage_sha256: str
    selector_sha256: str
    before_sha256: str
    after_sha256: str
    active_state: str
    sub_state: str

    def __post_init__(self):
        guard.require(self.unit == _UNIT, 'pending_checkpoint_manager_unit')
        _invocation(self.invocation_id)
        for value in (self.stage_sha256, self.selector_sha256, self.before_sha256, self.after_sha256):
            _pin(value, 'pending_checkpoint_manager_hash')
        # This is a consistency guard around the observation.  It deliberately
        # does not reinterpret an active process as stopped.
        guard.require(self.before_sha256 == self.after_sha256
                      and (self.active_state, self.sub_state) == ('active', 'running'),
                      'pending_checkpoint_manager_changed')


@dataclass(frozen=True)
class PoolObservation:
    """Pinned current Pool inventory supplied by the existing Pool owner."""

    observation_sha256: str
    active_count: int
    unknown_count: int

    def __post_init__(self):
        _pin(self.observation_sha256, 'pending_checkpoint_pool_observation')
        guard.require(type(self.active_count) is type(self.unknown_count) is int
                      and self.active_count == self.unknown_count == 0,
                      'pending_checkpoint_pool_not_empty')


@dataclass(frozen=True)
class PendingCheckpointInput:
    """Fixed bounded recovery facts, supplied by a protected owner later."""

    upgrade_original_sha256: str
    staged_pair_sha256: str
    predecessor_selector_sha256: str
    manager: ManagerInvocationObservation
    pool: PoolObservation
    settlements: tuple
    admissions: tuple
    control_historical_readback_id: str
    control_historical_readback_sha256: str
    work_inventory_sha256: str
    active_or_unknown_originals: tuple

    def __post_init__(self):
        for value in (self.upgrade_original_sha256, self.staged_pair_sha256,
                      self.predecessor_selector_sha256, self.work_inventory_sha256):
            _pin(value, 'pending_checkpoint_input_pin')
        guard.require(self.control_historical_readback_id == _CONTROL_HISTORICAL_READBACK,
                      'pending_checkpoint_control_readback')
        _pin(self.control_historical_readback_sha256, 'pending_checkpoint_control_readback')
        guard.require(type(self.manager) is ManagerInvocationObservation and type(self.pool) is PoolObservation
                      and self.manager.selector_sha256 == self.predecessor_selector_sha256
                      and type(self.settlements) is tuple and type(self.admissions) is tuple
                      and len(self.settlements) == 3 and len(self.admissions) == 4
                      and all(type(item) is RetainedSettlement for item in self.settlements)
                      and all(type(item) is AdmissionOnlyOriginal for item in self.admissions)
                      and type(self.active_or_unknown_originals) is tuple
                      and not self.active_or_unknown_originals,
                      'pending_checkpoint_input_shape')
        all_ids = tuple(item.original_id for item in self.settlements + self.admissions)
        guard.require(len(set(all_ids)) == 7
                      and {item.original_id for item in self.settlements} == _SETTLEMENT_ORIGINALS
                      and {item.original_id for item in self.admissions} == _ADMISSION_ONLY_ORIGINALS,
                      'pending_checkpoint_original_overlap')


def render_pending_checkpoint(checkpoint):
    """Render a canonical proposed-stop checkpoint, never an installer receipt.

    A protected installer may choose to consume this exact record through a
    separately reviewed contract.  It must independently authenticate the
    supplied observations, reconcile each original, and obtain its existing
    stopped-manager proof before any selection/install action.
    """
    guard.require(type(checkpoint) is PendingCheckpointInput,
                  'pending_checkpoint_input')
    settlements = sorted(checkpoint.settlements, key=lambda item: item.original_id)
    admissions = sorted(checkpoint.admissions, key=lambda item: item.original_id)
    body = {
        'schema': _SCHEMA,
        'candidate': {
            'upgrade_original_sha256': checkpoint.upgrade_original_sha256,
            'staged_pair_sha256': checkpoint.staged_pair_sha256,
            'predecessor_selector_sha256': checkpoint.predecessor_selector_sha256,
        },
        'manager': asdict(checkpoint.manager),
        'pool': asdict(checkpoint.pool),
        'retained_settlements': [asdict(item) for item in settlements],
        'historical_admission_only': [asdict(item) for item in admissions],
        'control_historical_readback': {
            'receipt_id': checkpoint.control_historical_readback_id,
            'receipt_sha256': checkpoint.control_historical_readback_sha256,
        },
        'work_inventory_sha256': checkpoint.work_inventory_sha256,
        'active_or_unknown_originals': [],
        'planned_stop_condition': {
            'checkpoint_consistent': True,
            'zero_active_pool': True,
            'no_active_or_unknown_work': True,
            'same_original_authority_reconciliation_required': True,
            'protected_installer_acceptance_required': True,
            'effective_normal_stopped_same_original_observation_required': True,
            'safe_to_plan_stop': True,
            'safe_to_install': False,
        },
        'not_independently_proven': [
            'current_authority_claim_outcome',
            'same_original_settlement_or_release',
            'protected_installer_checkpoint_acceptance',
            'effective_normal_stopped_same_original_observation',
        ],
    }
    return guard.encode(body)


def verify_pending_checkpoint(raw, expected_sha256):
    """Read one exact checkpoint back as facts, without authorizing any effect."""
    guard.require(type(raw) is bytes and 0 < len(raw) <= guard.MAX_RECORD
                  and guard.hash_pin(expected_sha256) and guard.digest(raw) == expected_sha256,
                  'pending_checkpoint_pin')
    body = guard.record(raw, (
        'schema', 'candidate', 'manager', 'pool', 'retained_settlements',
        'historical_admission_only', 'control_historical_readback', 'work_inventory_sha256',
        'active_or_unknown_originals', 'planned_stop_condition',
        'not_independently_proven',
    ))
    guard.require(body['schema'] == _SCHEMA and type(body['candidate']) is dict
                  and body['candidate'].keys() == {
                      'upgrade_original_sha256', 'staged_pair_sha256', 'predecessor_selector_sha256'}
                  and type(body['manager']) is dict and type(body['pool']) is dict
                  and type(body['retained_settlements']) is list
                  and type(body['historical_admission_only']) is list
                  and type(body['control_historical_readback']) is dict
                  and body['control_historical_readback'].keys() == {'receipt_id', 'receipt_sha256'}
                  and body['active_or_unknown_originals'] == [],
                  'pending_checkpoint_read_shape')
    try:
        checkpoint = PendingCheckpointInput(
            **body['candidate'], manager=ManagerInvocationObservation(**body['manager']),
            pool=PoolObservation(**body['pool']),
            settlements=tuple(RetainedSettlement(**item) for item in body['retained_settlements']),
            admissions=tuple(AdmissionOnlyOriginal(**item)
                             for item in body['historical_admission_only']),
            control_historical_readback_id=body['control_historical_readback']['receipt_id'],
            control_historical_readback_sha256=body['control_historical_readback']['receipt_sha256'],
            work_inventory_sha256=body['work_inventory_sha256'],
            active_or_unknown_originals=tuple(body['active_or_unknown_originals']),
        )
    except (KeyError, TypeError, ValueError):
        raise guard.Held('pending_checkpoint_read_shape') from None
    guard.require(raw == render_pending_checkpoint(checkpoint), 'pending_checkpoint_not_canonical')
    return checkpoint

