"""Protected one-use isolation originals; no ordinary-preflight exemption.

The installed owner supplies authenticated readers and reviewed effects. An
unknown old Accounting epoch remains unknown, with its feed gap and direct
observation pinned. An entered action is never retried, even after a lost reply.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import os
from pathlib import Path
from time import time

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .quota_handoff import token
from .stokowski_foo_held_installer import _port_identity
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_cutover import HeldOverlayIntent
from .stokowski_foo_isolated_startup import IsolatedStartupOwners
from .stokowski_foo_held_transport import HeldReadBinding


@dataclass(frozen=True)
class IsolationProjectInventory:
    """Current authenticated enrolled inventory, supplied by its existing owner."""
    installation_sha256: str
    enrollment_sha256: str
    projects: tuple[str, ...]
    paused_projects: tuple[str, ...]
    admission_closed: bool
    observed_at: int

    def __post_init__(self):
        pinned_sha(self.installation_sha256)
        pinned_sha(self.enrollment_sha256)
        require(type(self.projects) is tuple and len(self.projects) == 6
                and self.projects == tuple(sorted(set(self.projects)))
                and all(token(project) for project in self.projects) and 'UIF' in self.projects
                and type(self.paused_projects) is tuple
                and self.paused_projects == self.projects
                and self.admission_closed is True
                and type(self.observed_at) is int and self.observed_at > 0,
                'foo_isolation_inventory')

    @property
    def pin(self):
        return digest(dict(installation_sha256=self.installation_sha256,
                           enrollment_sha256=self.enrollment_sha256, projects=self.projects))


def _inventory(read, intent, projects, clock):
    def checked(inventory):
        require(type(inventory) is IsolationProjectInventory
                and inventory.installation_sha256 == intent.installation_sha256
                and inventory.projects == projects and inventory.paused_projects == inventory.projects
                and len(inventory.projects) == 6 and inventory.admission_closed is True,
                'foo_isolation_inventory')
        return inventory
    first = checked(read())
    first_now = clock()
    require(type(first_now) in (int, float) and first.observed_at <= first_now,
            'foo_isolation_inventory')
    current = checked(read())
    current_now = clock()
    require(type(current_now) in (int, float) and current.observed_at <= current_now
            and (current.observed_at > first.observed_at
                 if first_now - first.observed_at > 5 else current.observed_at >= first.observed_at)
            and current.pin == first.pin,
            'foo_isolation_inventory')
    return current.pin


@dataclass(frozen=True)
class IsolationStopEvidence:
    capture_sha256: str
    custody_sha256: str
    predecessor_invocation: str
    observed_at: int
    paused_projects: tuple[str, ...]
    accounting_epoch: str | None
    accounting_baseline: str | None
    accounting_gap_sha256: str | None
    direct_evidence_sha256: str
    active_workers: int
    active_writes: int
    release_sha256: str

    def __post_init__(self):
        for pin in (self.capture_sha256, self.custody_sha256, self.direct_evidence_sha256):
            pinned_sha(pin)
        token(self.predecessor_invocation)
        pinned_sha(self.release_sha256)
        require(type(self.active_workers) is int and self.active_workers == 0
                and type(self.active_writes) is int and self.active_writes == 0,
                'foo_isolation_active')
        require(type(self.observed_at) is int and self.observed_at > 0
                and type(self.paused_projects) is tuple
                and self.paused_projects == tuple(sorted(set(self.paused_projects)))
                and 'UIF' in self.paused_projects, 'foo_isolation_evidence')
        if self.accounting_epoch is None:
            require(self.accounting_baseline is None, 'foo_isolation_unknown_accounting')
            pinned_sha(self.accounting_gap_sha256)
        else:
            pinned_sha(self.accounting_epoch)
            pinned_sha(self.accounting_baseline)
            require(self.accounting_gap_sha256 is None, 'foo_isolation_known_accounting')


def validate_isolation_entry(value, *, intent, manifest, original, barrier, phase):
    """Validate canonical isolation entries without inventing old epoch values."""
    require(type(value) is dict and set(value) == {
        'schema', 'direction', 'manifest_sha256', 'intent', 'original_sha256',
        'writer_barrier_sha256', 'capture_sha256', 'accounting_epoch',
        'accounting_baseline', 'accounting_gap_sha256', 'direct_evidence_sha256',
        'predecessor_invocation', 'release_sha256'},
        'foo_isolated_installer_entry')
    require(value == dict(value, schema='uif.foo-isolation-intent/1', direction=phase,
                manifest_sha256=manifest, intent=asdict(intent), original_sha256=digest(original),
                writer_barrier_sha256=barrier.pin), 'foo_isolated_installer_entry')
    token(value['predecessor_invocation'])
    require(value['release_sha256'] == (intent.predecessor_release_sha256 if phase == 'apply'
                                       else intent.successor_release_sha256)
            and (value['predecessor_invocation'] == intent.predecessor_invocation if phase == 'apply'
                 else value['predecessor_invocation'] != intent.predecessor_invocation),
            'foo_isolation_invocation')
    pinned_sha(value['capture_sha256'])
    pinned_sha(value['direct_evidence_sha256'])
    if value['accounting_epoch'] is None:
        require(phase == 'apply' and value['accounting_baseline'] is None,
                'foo_isolation_unknown_accounting')
        pinned_sha(value['accounting_gap_sha256'])
    else:
        pinned_sha(value['accounting_epoch'])
        pinned_sha(value['accounting_baseline'])
        require(value['accounting_gap_sha256'] is None, 'foo_isolation_known_accounting')
    return value


def _original(*, intent, manifest_sha256, operation_directory, forward_owners,
              rollback_owners, projects, successor_control_sha256=None):
    require(type(intent) is HeldOverlayIntent and isinstance(operation_directory, Path)
            and operation_directory.is_absolute() and operation_directory != Path('/')
            and '..' not in operation_directory.parts
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256
            and type(projects) is tuple and projects == tuple(sorted(set(projects)))
            and 'UIF' in projects, 'foo_isolation_operation')
    readers = {}
    for direction, owner, release in (('forward', forward_owners, intent.successor_release_sha256),
                                     ('rollback', rollback_owners, intent.inverse_release)):
        require(type(owner) is IsolatedStartupOwners and type(owner.binding) is HeldReadBinding
                and owner.binding.row.get('isolated_direction') == direction
                and owner.binding.row['operation_sha256'] == intent.operation_sha256
                and owner.binding.row['installation_sha256'] == intent.installation_sha256
                and owner.binding.row['release_sha256'] == release,
                'foo_isolation_readers')
        readers[direction] = dict(binding_sha256=pinned_sha(owner.binding.pin),
                                 checkpoint_sha256=pinned_sha(owner.checkpoint_sha256))
    require(forward_owners.binding.barrier == rollback_owners.binding.barrier
            and all(len({r[key] for r in readers.values()}) == 2 for key in
                    ('binding_sha256', 'checkpoint_sha256')), 'foo_isolation_pair')
    result = dict(operation=operation_directory.name, manifest=pinned_sha(manifest_sha256),
                held_intent_sha256=digest(asdict(intent)),
                writer_barrier_sha256=forward_owners.binding.barrier.pin, isolated_readers=readers)
    if successor_control_sha256 is not None:
        result['successor_control_sha256'] = pinned_sha(successor_control_sha256)
    return result


def _ports(stop, *readers):
    require(callable(stop) and all(callable(port) for port in readers)
            and _port_identity(stop) not in {_port_identity(port) for port in readers},
            'foo_isolation_ports')


def _owner_ports(bindings):
    return tuple(port for owner in (bindings['forward_owners'], bindings['rollback_owners'])
                 for port in (owner.read_surviving_original, owner.read_custody,
                              owner.read_reservations, owner.verify_reviewed_start,
                              owner.binding.verify, owner.binding.observe))


def issue_foo_isolation_operation(*, stop, verify_installer_exclusion, verify_reviewed_packages,
                                  read_project_inventory, clock=time, **bindings):
    """Publish only in an existing private operation directory; never replace it.

    verify_reviewed_packages verifies complete forward/inverse artifacts,
    independent review, startup bindings and surviving authenticated readers.
    """
    original = _original(**bindings)
    _ports(stop, verify_installer_exclusion, verify_reviewed_packages,
           read_project_inventory, clock, *_owner_ports(bindings))
    original['project_inventory_sha256'] = _inventory(
        read_project_inventory, bindings['intent'], bindings['projects'], clock)
    def checked():
        require(os.getresuid() == (0, 0, 0) and verify_installer_exclusion() is True
                and verify_reviewed_packages(bindings['intent'], original) is True
                and _inventory(read_project_inventory, bindings['intent'], bindings['projects'], clock)
                    == original['project_inventory_sha256'],
                'foo_isolation_owner')
    with _handoff_directory(bindings['operation_directory']) as fd:
        checked()
        require(not any(name.startswith('held-') for name in os.listdir(fd)), 'foo_isolation_replay')
        _publish_private_original(fd, 'intent.json', wire(original), prefix='.isolation-', before_publish=checked)
        checked()
        require(protected_record(bindings['operation_directory'] / 'intent.json') == original,
                'foo_isolation_original')
    return digest(original)


@dataclass(frozen=True)
class IsolationInstallerBinding:
    """Immutable identity of the capability bundle, independent of its callbacks."""
    operation_directory: str
    directory_identity: tuple[int, int, int, int]
    intent_sha256: str
    original_sha256: str
    barrier_sha256: str
    owner_pair: tuple[tuple[str, str, str], ...]
    project_inventory_sha256: str


def _installer_binding(bindings, original):
    info = bindings['operation_directory'].lstat()
    return IsolationInstallerBinding(str(bindings['operation_directory']),
        (info.st_dev, info.st_ino, info.st_uid, info.st_mode),
        digest(asdict(bindings['intent'])), digest(original),
        bindings['forward_owners'].binding.barrier.pin,
        tuple((owner.binding.pin, owner.checkpoint_sha256,
               pinned_sha(owner.binding.row['selection_sha256'])) for owner in
              (bindings['forward_owners'], bindings['rollback_owners'])),
        original['project_inventory_sha256'])


@dataclass(frozen=True)
class IsolationInstaller:
    binding: IsolationInstallerBinding
    preflight: Callable
    apply: Callable
    reconcile_apply: Callable
    rollback: Callable
    reconcile_rollback: Callable


def bind_foo_isolation_installer(*, verify_installer_exclusion, verify_reviewed_packages,
                                 read_pre_stop, read_successor_invocation, quiesce_effects, stop, observe_stop,
                                 read_project_inventory, verify_persistent_exclusion, clock=time,
                                 **bindings):
    """Effects receive (intent, manifest, direction, entry_sha256).

    The scoped quiescence context must leave writers sealed after exit, including
    failures. Its returned verifier proves continuous exclusion. observe_stop is
    read-only and returns the authenticated original, or None while uncertain.
    A rollback requires the fresh, measured forward observation, never the old gap.
    read_successor_invocation authenticates the selected forward Native instance;
    its identity and release are persisted in the rollback entry.
    The independent persistent-exclusion reader must remain true after the
    quiescence context exits and during original reconciliation. The project
    inventory reader authenticates every enrolled lane, pause and admission hold.
    """
    original = _original(**bindings)
    intent, directory = bindings['intent'], bindings['operation_directory']
    barrier = bindings['forward_owners'].binding.barrier
    _ports(stop, verify_installer_exclusion, verify_reviewed_packages, read_pre_stop,
           quiesce_effects, observe_stop, read_successor_invocation, read_project_inventory,
           verify_persistent_exclusion, clock, *_owner_ports(bindings))
    require(_port_identity(verify_persistent_exclusion) not in {
                _port_identity(verify_installer_exclusion), _port_identity(quiesce_effects)},
            'foo_isolation_persistent_reader')
    original['project_inventory_sha256'] = _inventory(
        read_project_inventory, intent, bindings['projects'], clock)
    identity = directory.lstat()
    binding = _installer_binding(bindings, original)
    def checked():
        current = directory.lstat()
        require(os.getresuid() == (0, 0, 0) and verify_installer_exclusion() is True
                and (current.st_dev, current.st_ino, current.st_uid, current.st_mode) ==
                    (identity.st_dev, identity.st_ino, identity.st_uid, identity.st_mode)
                and _installer_binding(bindings, original) == binding
                and _original(**bindings) == {k: v for k, v in original.items()
                                              if k != 'project_inventory_sha256'}
                and protected_record(directory / 'intent.json') == original
                and verify_reviewed_packages(intent, original) is True
                and _inventory(read_project_inventory, intent, bindings['projects'], clock)
                    == original['project_inventory_sha256']
                and not barrier.successor_entered(), 'foo_isolation_exclusion')
    def entry(fd, phase):
        try:
            raw = _retained_handoff_bytes(fd, 'held-' + phase + '.json', 4096)
        except FileNotFoundError:
            return None
        row = decode(raw, limit=4096)
        require(raw == wire(row), 'foo_isolated_installer_entry')
        return validate_isolation_entry(row, intent=intent, manifest=original['manifest'],
                                        original=original, barrier=barrier, phase=phase)
    def sample(direction):
        def valid(value):
            require(type(value) is IsolationStopEvidence
                    and value.custody_sha256 == intent.custody_sha256
                    and value.paused_projects == bindings['projects']
                    and type(value.active_workers) is type(value.active_writes) is int
                    and value.active_workers == value.active_writes == 0
                    and value.release_sha256 == (intent.predecessor_release_sha256 if direction == 'forward'
                                                 else intent.successor_release_sha256)
                    and (value.predecessor_invocation == intent.predecessor_invocation if direction == 'forward'
                         else value.predecessor_invocation != intent.predecessor_invocation
                              and value.accounting_epoch is not None
                              and value.predecessor_invocation ==
                                  token(read_successor_invocation())),
                    'foo_isolation_evidence')
            return value
        checked()
        value = valid(read_pre_stop(direction))
        observed_now = clock()
        require(type(observed_now) in (int, float) and value.observed_at <= observed_now,
                'foo_isolation_evidence')
        checked()
        current = valid(read_pre_stop(direction))
        current_now = clock()
        require(type(current_now) in (int, float) and current.observed_at <= current_now
                and (current.observed_at > value.observed_at
                     if observed_now - value.observed_at > 5 else current.observed_at >= value.observed_at)
                and replace(current, observed_at=value.observed_at) == value,
                'foo_isolation_evidence')
        checked()
        return current
    def marker(value, phase):
        return dict(schema='uif.foo-isolation-intent/1', direction=phase,
            manifest_sha256=original['manifest'], intent=asdict(intent), original_sha256=digest(original),
            writer_barrier_sha256=barrier.pin, **{key: getattr(value, key) for key in (
                'capture_sha256', 'accounting_epoch', 'accounting_baseline',
                'accounting_gap_sha256', 'direct_evidence_sha256',
                'predecessor_invocation', 'release_sha256')})
    def reconcile(direction):
        phase = 'apply' if direction == 'forward' else 'rollback'
        with _handoff_directory(directory) as fd:
            checked()
            prior = entry(fd, phase)
            require(prior is not None and barrier.sealed(intent, original['manifest']),
                    'foo_isolation_missing_original')
            require(verify_persistent_exclusion(intent, original['manifest'], digest(prior)) is True,
                    'foo_isolation_persistent_exclusion')
            receipt = observe_stop(intent.operation_sha256, direction, digest(prior))
            require(type(receipt) is dict and receipt.get('stopped') is True
                    and receipt == dict(operation_sha256=intent.operation_sha256,
                direction=direction, entry_sha256=digest(prior), stopped=True,
                custody_sha256=intent.custody_sha256,
                predecessor_invocation=prior['predecessor_invocation']), 'foo_isolation_stop_unverified')
            checked()
            require(verify_persistent_exclusion(intent, original['manifest'], digest(prior)) is True,
                    'foo_isolation_persistent_exclusion')
            return receipt
    def run(direction):
        phase = 'apply' if direction == 'forward' else 'rollback'
        with _handoff_directory(directory) as fd:
            checked()
            require(entry(fd, phase) is None and not (directory / 'held-resume.json').exists(),
                    'foo_isolation_replay')
            forward = entry(fd, 'apply')
            require((forward is None) == (direction == 'forward'), 'foo_isolation_history')
            if direction == 'rollback':
                reconcile('forward')
            value = sample(direction)
            if forward is not None:
                require(value.capture_sha256 == forward['capture_sha256']
                        and value.accounting_epoch != forward['accounting_epoch'], 'foo_isolation_history')
            with quiesce_effects(intent, direction, value) as excluded:
                _ports(stop, excluded)
                require(callable(excluded) and excluded() is True, 'foo_isolation_exclusion')
                if direction == 'forward':
                    barrier.seal(intent, original['manifest'], excluded)
                require(barrier.sealed(intent, original['manifest']), 'foo_isolation_missing_seal')
                record = marker(value, phase)
                def final_check():
                    checked()
                    latest = sample(direction)
                    require(excluded() is True and latest.observed_at >= value.observed_at
                            and replace(latest, observed_at=value.observed_at) == value
                            and barrier.sealed(intent, original['manifest']), 'foo_isolation_changed')
                _publish_private_original(fd, 'held-' + phase + '.json', wire(record),
                                          prefix='.isolation-', before_publish=final_check)
                final_check()
                stop(intent, original['manifest'], direction, digest(record))
                require(excluded() is True, 'foo_isolation_exclusion')
        return reconcile(direction)
    def preflight():
        with _handoff_directory(directory) as fd:
            checked()
            require(entry(fd, 'apply') is None and entry(fd, 'rollback') is None,
                    'foo_isolation_replay')
            return sample('forward')
    return IsolationInstaller(binding, preflight, lambda: run('forward'), lambda: reconcile('forward'),
                              lambda: run('rollback'), lambda: reconcile('rollback'))
