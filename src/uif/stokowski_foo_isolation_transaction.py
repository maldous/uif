"""Compose entered isolation stops with one-use paired switch/start actions.

Capabilities belong to the protected coupled installer. This module performs no
service or selector operations itself and never interprets absence as success.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from math import floor
import os
from time import time

from .handoff_store import decode, digest, require, wire
from .quota_handoff import token
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_cutover import HeldReadback, custody_sha256
from .stokowski_foo_held_installer import bind_foo_isolated_startup_reads, _port_identity
from .stokowski_foo_isolation_issuer import (
    IsolationInstaller, _inventory, _original, _owner_ports, _ports, _installer_binding,
    validate_isolation_entry,
)


@dataclass(frozen=True)
class IsolationTransaction:
    stop: Callable
    apply: Callable
    reconcile_apply: Callable
    continue_placed: Callable
    stop_for_rollback: Callable
    rollback: Callable
    reconcile_rollback: Callable


def bind_foo_isolation_transaction(*, isolation_installer, intent, manifest_sha256,
        operation_directory, forward_owners, rollback_owners, projects,
        verify_installer_exclusion, verify_reviewed_packages, read_project_inventory,
        verify_persistent_exclusion, switch, restore, observe_start, clock=time, successor_control_sha256=None,
        continue_placed=None, repair=None):
    """Bind protected capabilities; callers first stop, then apply that direction.

    switch/restore receive (intent, manifest, switch_entry_sha256, startup_server).
    observe_start(operation_sha256, direction, switch_entry_sha256) reads the
    installer owner's authenticated original. Its exact schema is checked below.
    Lost responses require reconcile; neither action is automatically resubmitted.
    """
    bindings = dict(intent=intent, manifest_sha256=manifest_sha256,
        operation_directory=operation_directory, forward_owners=forward_owners,
        rollback_owners=rollback_owners, projects=projects,
        successor_control_sha256=successor_control_sha256)
    original = _original(**bindings)
    require(type(isolation_installer) is IsolationInstaller, 'foo_isolation_transaction_installer')
    readers = (verify_installer_exclusion, verify_reviewed_packages, read_project_inventory,
               verify_persistent_exclusion, observe_start, clock, *_owner_ports(bindings),
               isolation_installer.preflight, isolation_installer.reconcile_apply,
               isolation_installer.reconcile_rollback)
    # Reject bound-method/partial aliases before any reader can run a switch.
    for effect in (switch, restore, isolation_installer.apply, isolation_installer.rollback):
        _ports(effect, *readers)
    require(len({_port_identity(port) for port in (switch, restore,
                isolation_installer.apply, isolation_installer.rollback)}) == 4,
            'foo_isolation_transaction_ports')
    require(_port_identity(verify_persistent_exclusion) != _port_identity(verify_installer_exclusion),
            'foo_isolation_transaction_persistent_reader')
    if continue_placed is not None:
        _ports(continue_placed, *readers, switch, restore, isolation_installer.apply,
               isolation_installer.rollback)
    require(repair is None or (continue_placed is not None and callable(getattr(repair,'verify',None))
            and type(getattr(repair,'group_start_sha256',None)) is str), 'foo_isolation_transaction_repair')
    original['project_inventory_sha256'] = _inventory(read_project_inventory, intent, projects, clock)
    capability_binding = _installer_binding(bindings, original)
    require(isolation_installer.binding == capability_binding, 'foo_isolation_transaction_misbinding')
    directory = operation_directory.lstat()
    manifest = original['manifest']
    barrier = forward_owners.binding.barrier

    def checked():
        current = operation_directory.lstat()
        require(os.getresuid() == (0, 0, 0) and verify_installer_exclusion() is True
                and (current.st_dev, current.st_ino, current.st_uid, current.st_mode) ==
                    (directory.st_dev, directory.st_ino, directory.st_uid, directory.st_mode)
                and _installer_binding(bindings, original) == capability_binding
                and isolation_installer.binding == capability_binding
                and _original(**bindings) == {k: v for k, v in original.items()
                                              if k != 'project_inventory_sha256'}
                and protected_record(operation_directory / 'intent.json') == original
                and _inventory(read_project_inventory, intent, projects, clock)
                    == original['project_inventory_sha256']
                and verify_reviewed_packages(intent, original) is True
                and barrier.sealed(intent, manifest) and not barrier.successor_entered(),
                'foo_isolation_transaction_exclusion')

    def stop_original(fd, direction):
        checked()
        phase = 'apply' if direction == 'forward' else 'rollback'
        raw = _retained_handoff_bytes(fd, 'held-' + phase + '.json', 4096)
        entry = decode(raw, limit=4096)
        require(raw == wire(entry), 'foo_isolation_transaction_stop')
        validate_isolation_entry(entry, intent=intent, manifest=manifest,
                                 original=original, barrier=barrier, phase=phase)
        reconcile = (isolation_installer.reconcile_apply if direction == 'forward'
                     else isolation_installer.reconcile_rollback)
        receipt = reconcile()
        require(type(receipt) is dict and receipt.get('stopped') is True and receipt == dict(
            operation_sha256=intent.operation_sha256, direction=direction,
            entry_sha256=digest(entry), stopped=True, custody_sha256=intent.custody_sha256,
            predecessor_invocation=entry['predecessor_invocation']), 'foo_isolation_transaction_stop')
        require(verify_persistent_exclusion(intent, manifest, digest(entry)) is True,
                'foo_isolation_transaction_persistent_exclusion')
        checked()
        return entry, receipt

    def marker(direction, stop_entry, stop_receipt):
        owner = forward_owners if direction == 'forward' else rollback_owners
        return dict(schema='uif.foo-isolation-switch/1', direction=direction,
            operation_sha256=intent.operation_sha256, original_sha256=digest(original),
            intent_sha256=digest(asdict(intent)), manifest_sha256=manifest,
            stop_entry_sha256=digest(stop_entry), stop_receipt_sha256=digest(stop_receipt),
            predecessor_invocation=stop_entry['predecessor_invocation'],
            binding_sha256=owner.binding.pin, checkpoint_sha256=owner.checkpoint_sha256,
            selection_sha256=owner.binding.row['selection_sha256'],
            release_sha256=intent.successor_release_sha256 if direction == 'forward' else intent.inverse_release)

    def entry(fd, direction, expected=None):
        try:
            raw = _retained_handoff_bytes(fd, 'held-switch-' + direction + '.json', 4096)
        except FileNotFoundError:
            return None
        value = decode(raw, limit=4096)
        require(raw == wire(value) and (expected is None or value == expected),
                'foo_isolation_transaction_original')
        return value

    def start_original(direction, record):
        checked()
        start = observe_start(intent.operation_sha256, direction, digest(record))
        require(type(start) is dict and type(start.get('invocation')) is str,
                'foo_isolation_transaction_start')
        invocation = token(start['invocation'])
        require(invocation not in (intent.predecessor_invocation, record['predecessor_invocation'])
                and start == dict(
            operation_sha256=intent.operation_sha256, direction=direction,
            entry_sha256=digest(record), invocation=invocation,
            release_sha256=record['release_sha256'], selection_sha256=record['selection_sha256'],
            binding_sha256=record['binding_sha256'], checkpoint_sha256=record['checkpoint_sha256'],
            stop_entry_sha256=record['stop_entry_sha256'],
            stop_receipt_sha256=record['stop_receipt_sha256']), 'foo_isolation_transaction_start')
        return start

    def read_started(direction, record, observe):
        start = start_original(direction, record)
        invocation = start['invocation']
        lineage = getattr(repair, 'descendant', None)
        if lineage is not None:
            require(direction=='forward','foo_isolation_transaction_lineage')
            invocation = token(lineage(start))
            require(invocation!=start['invocation'],'foo_isolation_transaction_lineage')
        def valid(row):
            require(type(row) is HeldReadback and row.invocation == invocation
                    and row.release_sha256 == record['release_sha256']
                    and row.installation_sha256 == intent.installation_sha256
                    and row.paused_projects == projects and custody_sha256(row) == intent.custody_sha256
                    and row.active_workers == row.active_writes == 0
                    and row.epoch_model_calls == row.epoch_live_effects == 0
                    and row.accounting_epoch is not None and row.accounting_baseline is not None,
                    'foo_isolation_transaction_preservation')
            return row
        before = clock()
        row = valid(observe())
        after = clock()
        require(type(before) in (int, float) and type(after) in (int, float)
                and floor(before) <= row.observed_at <= floor(after),
                'foo_isolation_transaction_preservation')
        require(observe_start(intent.operation_sha256, direction, digest(record)) == start
                and (lineage is None or lineage(start)==invocation)
                and verify_persistent_exclusion(intent, manifest, record['stop_entry_sha256']) is True,
                'foo_isolation_transaction_changed')
        checked()
        current_before = clock()
        current = valid(observe())
        current_after = clock()
        require(type(current_before) in (int, float) and type(current_after) in (int, float)
                and floor(current_before) <= current.observed_at <= floor(current_after)
                and current.observed_at >= row.observed_at
                and replace(current, observed_at=row.observed_at) == row
                and observe_start(intent.operation_sha256, direction, digest(record)) == start
                and verify_persistent_exclusion(intent, manifest, record['stop_entry_sha256']) is True,
                'foo_isolation_transaction_changed')
        checked()
        return current

    def reads(direction):
        return bind_foo_isolated_startup_reads(intent=intent, manifest_sha256=manifest,
            operation_directory=operation_directory, projects=projects,
            owners=forward_owners if direction == 'forward' else rollback_owners,
            verify_installer_exclusion=verify_installer_exclusion)

    def reconcile(direction):
        with _handoff_directory(operation_directory) as fd:
            stopped, receipt = stop_original(fd, direction)
            expected = marker(direction, stopped, receipt)
            record = entry(fd, direction, expected)
            require(record is not None, 'foo_isolation_transaction_missing')
            if direction == 'forward':
                require(entry(fd, 'rollback') is None, 'foo_isolation_transaction_inverse_entered')
            else:
                verify_forward_history(fd, stopped)
            _, observe = reads(direction)
            return read_started(direction, record, observe)

    def verify_forward_history(fd, stopped):
        forward_stop, forward_receipt = stop_original(fd, 'forward')
        forward = entry(fd, 'forward', marker('forward', forward_stop, forward_receipt))
        require(forward is not None, 'foo_isolation_transaction_history')
        prior = start_original('forward', forward)
        require(stopped['predecessor_invocation'] == prior['invocation'],
                'foo_isolation_transaction_history')

    def run(direction):
        with _handoff_directory(operation_directory) as fd:
            checked()
            require(entry(fd, direction) is None, 'foo_isolation_transaction_replay')
            if direction == 'forward':
                require(entry(fd, 'rollback') is None, 'foo_isolation_transaction_history')
            else:
                require(entry(fd, 'forward') is not None, 'foo_isolation_transaction_history')
            stopped, receipt = stop_original(fd, direction)
            if direction == 'rollback':
                verify_forward_history(fd, stopped)
            record = marker(direction, stopped, receipt)
            serve, observe = reads(direction)
            def final_check():
                checked()
                require(stop_original(fd, direction) == (stopped, receipt)
                        and entry(fd, direction) is None, 'foo_isolation_transaction_changed')
                if direction == 'rollback':
                    verify_forward_history(fd, stopped)
            _publish_private_original(fd, 'held-switch-' + direction + '.json', wire(record),
                                      prefix='.isolation-switch-', before_publish=final_check)
            require(entry(fd, direction, record) == record, 'foo_isolation_transaction_original')
            checked()
            require(stop_original(fd, direction) == (stopped, receipt), 'foo_isolation_transaction_changed')
            active = True
            def startup_server(*args, **kwargs):
                require(active and verify_installer_exclusion() is True
                        and verify_persistent_exclusion(intent, manifest, digest(stopped)) is True,
                        'foo_isolation_transaction_startup_exclusion')
                return serve(*args, **kwargs)
            try:
                (switch if direction == 'forward' else restore)(intent, manifest, digest(record), startup_server)
            finally:
                active = False
            return read_started(direction, record, observe)

    def stop_for_rollback():
        reconcile('forward')
        require(repair is None, 'foo_isolation_transaction_repair_effect')
        return isolation_installer.rollback()

    def continue_forward():
        require(continue_placed is not None, 'foo_isolation_transaction_continue_unavailable')
        with _handoff_directory(operation_directory) as fd:
            stopped, receipt = stop_original(fd, 'forward')
            record = entry(fd, 'forward', marker('forward', stopped, receipt))
            originals = set(os.listdir(fd))
            allowed = repair is not None
            require(record is not None and 'service-group-stop-forward.json' in originals
                    and ((not allowed and not {'service-group-start-forward.json', 'service-group-started-forward.json'} & originals)
                         or (allowed and 'service-group-start-forward.json' in originals
                             and 'service-group-started-forward.json' not in originals
                             and digest(protected_record(operation_directory/'service-group-start-forward.json')) == repair.group_start_sha256
                             and repair.verify() is True))
                    and not {
                             'native-start-forward.json', 'native-started-forward.json',
                             'held-resume.json'} & originals
                    and not any('rollback' in name for name in originals)
                    and not barrier.successor_entered(), 'foo_isolation_transaction_continue_scope')
            serve, observe = reads('forward')
            active = True

            def startup_server(*args, **kwargs):
                # The Native dashboard is unavailable until the cold handshake completes.
                require(active and verify_installer_exclusion() is True
                        and verify_persistent_exclusion(intent, manifest, digest(stopped)) is True,
                        'foo_isolation_transaction_startup_exclusion')
                return serve(*args, **kwargs)
            try:
                continue_placed(intent, manifest, digest(record), startup_server)
            finally:
                active = False
            return read_started('forward', record, observe)

    def stop():
        # Unlike checked(), this permits the unsealed predecessor, but preserves
        # the exact capability identity and enrolled inventory before stop entry.
        require(repair is None and _installer_binding(bindings, original) == capability_binding
                and isolation_installer.binding == capability_binding
                and _original(**bindings) == {k: v for k, v in original.items()
                                              if k != 'project_inventory_sha256'}
                and verify_installer_exclusion() is True
                and _inventory(read_project_inventory, intent, projects, clock)
                    == original['project_inventory_sha256'], 'foo_isolation_transaction_misbinding')
        return isolation_installer.apply()

    def apply():
        require(repair is None, 'foo_isolation_transaction_repair_effect')
        return run('forward')
    def rollback():
        require(repair is None, 'foo_isolation_transaction_repair_effect')
        return run('rollback')
    return IsolationTransaction(stop, apply,
        lambda: reconcile('forward'), continue_forward, stop_for_rollback, rollback,
        lambda: reconcile('rollback'))
