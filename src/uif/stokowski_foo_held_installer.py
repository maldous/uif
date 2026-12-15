"""Held branch of the coupled installer. No standalone service control.

The protected owner supplies the existing operation directory and lock, the
reviewed switch and rollback actions, and authenticated role-local readers.
Journal reads run as their enrolled UID. Neither an RPC caller nor the installer
can substitute a dashboard snapshot, a receipt file argument or a worker count.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
import os
from time import time, monotonic
from .stokowski_diagnostics import record_diagnostic
from types import MethodType
from functools import partial

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_foo_held_authority_readback import bind_foo_held_authority_readback
from .stokowski_foo_held_capture import HeldCapture
from .stokowski_foo_held_startup import HeldStartupOwners
from .stokowski_foo_held_journal_owners import bind_foo_held_journal_owners
from .stokowski_foo_held_cutover import (
    HeldCutoverIntent, HeldOverlayIntent, HeldReadback, _fresh_readback, bind_foo_held_cutover,
    bind_foo_held_state_readback,
)


def _port_identity(port):
    # A bound method lookup creates a fresh method object each time.
    # Treat partial applications of the same effect as the same port too.
    while isinstance(port, partial):
        port = port.func
    if isinstance(port, MethodType):
        return id(port.__self__), id(port.__func__)
    return id(port)


@dataclass(frozen=True)
class SuccessorControl:
    """Existing protected Control ports. No alternative authority to resume."""

    enrollment_sha256: str
    verify_control: Callable
    resume_uif: Callable
    observe_resume: Callable
    read_successor: Callable
    read_accounted_activity: Callable


@dataclass(frozen=True)
class CoupledHeldInstaller:
    preflight: Callable[[], HeldReadback]
    apply: Callable[[], HeldReadback]
    reconcile_apply: Callable[[], HeldReadback]
    rollback: Callable[[], HeldReadback]
    reconcile_rollback: Callable[[], HeldReadback]
    resume: Callable
    reconcile_resume: Callable


def bind_foo_held_installer(*, intent, expected_projects, operation_directory,
                            manifest_sha256, authority_path, authority_sha256,
                            observe_authority, read_journal_inventory, read_activity,
                            verify_installer_exclusion, verify_artifacts,
                            observe_installer_original, quiesce_effects, switch, restore, clock=time,
                            journal_owners_path=None, journal_owners_sha256=None,
                            journal_owner_readers=None, held_capture=None, activity_bindings=None,
                            successor_control=None):
    """Bind one reviewed operation under the existing global exclusion.

    verify_artifacts checks the selected direction's effective files, manifest
    and retained inverse bytes. The coupled owner, not this adapter, records
    the actual started invocation and enforces its independent review. The
    journal and activity ports are authenticated clients of the enrolled
    journal/replay reader and Probe, respectively.

    quiesce_effects holds the owner's write exclusion from the final
    accounting barrier through the switch. Its verifier checks continued
    exclusion. Each start receipt must bind the last observed old-epoch
    totals immediately before stop, including after a lost reply.

    For an inverse with a held-startup overlay, both switch callbacks
    receive one final argument, the startup read handler. The enrolled root
    installer serves it on its own socket during the guarded start only.

    A durable entry precedes each possible effect. Even a lost reply before
    the start receipt exists permits only readback under the original.
    """
    require(type(intent) in (HeldCutoverIntent, HeldOverlayIntent) and isinstance(operation_directory, Path)
            and operation_directory.is_absolute() and operation_directory != Path('/')
            and all(callable(port) for port in (verify_artifacts, observe_installer_original,
                                               quiesce_effects, switch, restore))
            and switch is not restore, 'foo_held_installer_binding')
    control = successor_control
    if control is not None:
        require(type(control) is SuccessorControl, 'foo_held_installer_control')
        readers = (control.verify_control, control.observe_resume, control.read_successor,
                   control.read_accounted_activity)
        ports = (control.resume_uif, *readers)
        require(all(callable(port) for port in ports)
                and len({_port_identity(port) for port in ports}) == len(ports)
                and not {_port_identity(port) for port in ports} & {_port_identity(port) for port in (
                    switch, restore, quiesce_effects)}
                and _port_identity(control.resume_uif) not in {_port_identity(port) for port in (
                    observe_authority, read_journal_inventory, read_activity, verify_installer_exclusion,
                    verify_artifacts, observe_installer_original, quiesce_effects, switch, restore, clock)},
                'foo_held_installer_control')
    manifest = pinned_sha(manifest_sha256)
    authority = bind_foo_held_authority_readback(
        enrollment_path=authority_path, enrollment_sha256=authority_sha256,
        observe_authority=observe_authority, verify_installer_exclusion=verify_installer_exclusion,
        installation_sha256=intent.installation_sha256)
    owner_binding = (journal_owners_path, journal_owners_sha256, journal_owner_readers)
    has_legacy_reader = read_journal_inventory is not None
    has_owner_binding = all(value is not None for value in owner_binding)
    require(has_legacy_reader != has_owner_binding
            and (has_owner_binding or not any(value is not None for value in owner_binding)),
            'foo_held_installer_journal_binding')
    require(type(intent) is not HeldOverlayIntent or has_owner_binding,
            'foo_held_installer_overlay_journal_owners')
    require((type(intent) is HeldOverlayIntent and type(held_capture) is HeldCapture
             and held_capture.operation_directory == operation_directory
             and type(held_capture.owners) is HeldStartupOwners)
            or (type(intent) is HeldCutoverIntent and held_capture is None),
            'foo_held_installer_startup_owners')
    startup_owners = held_capture.owners if held_capture else None
    if read_journal_inventory is None:
        require(isinstance(journal_owners_path, Path) and type(journal_owners_sha256) is str
                and type(journal_owner_readers) is tuple and journal_owner_readers,
                'foo_held_installer_journal_binding')

        read_journal_inventory = bind_foo_held_journal_owners(
            custody_path=journal_owners_path, custody_sha256=journal_owners_sha256,
            installation_sha256=intent.installation_sha256, read_authority=authority,
            owner_readers=journal_owner_readers,
            verify_installer_exclusion=verify_installer_exclusion)
    else:
        require(callable(read_journal_inventory), 'foo_held_installer_journal_binding')
    if type(intent) is HeldOverlayIntent:
        require(read_activity is None and activity_bindings is not None,
                'foo_held_installer_activity_binding')
    if activity_bindings is not None:
        from .stokowski_foo_held_transport import bind_measured_held_activity
        require(read_activity is None, 'foo_held_installer_activity_binding')
        read_activity = bind_measured_held_activity(intent=intent, startup_owners=startup_owners,
                                                    bindings=activity_bindings)
    barrier = activity_bindings[0].barrier if startup_owners is not None else None
    state = bind_foo_held_state_readback(
        read_activity=read_activity, read_authority=authority,
        read_journal_inventory=read_journal_inventory,
        verify_installer_exclusion=verify_installer_exclusion)
    directory = operation_directory.stat()
    original = protected_record(operation_directory / 'intent.json')
    require(type(original) is dict and 'isolated_readers' not in original
            and original.get('operation') == operation_directory.name
            and original.get('manifest') == manifest
            and original.get('held_intent_sha256') == digest(asdict(intent))
            and (barrier is None or original.get('writer_barrier_sha256') == barrier.pin)
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256,
            'foo_held_installer_operation')

    if control is not None:
        require(barrier is not None
                and original.get('successor_control_sha256') == pinned_sha(control.enrollment_sha256),
                'foo_held_installer_control')

    def excluded():
        current = operation_directory.lstat()
        require(verify_installer_exclusion() is True
                and (current.st_dev, current.st_ino, current.st_mode, current.st_uid)
                == (directory.st_dev, directory.st_ino, directory.st_mode, directory.st_uid)
                and wire(protected_record(operation_directory / 'intent.json')) == wire(original),
                'foo_held_installer_exclusion')

    def capture_pin():
        receipt = held_capture.reconcile()
        require(receipt.activity.invocation == intent.predecessor_invocation
                and receipt.activity.release_sha256 == intent.predecessor_release_sha256
                and receipt.activity.installation_sha256 == intent.installation_sha256
                and receipt.activity.paused_projects == expected_projects,
                'foo_held_installer_capture')
        return digest(dict(checkpoint_sha256=startup_owners.checkpoint_sha256,
                           receipt=asdict(receipt)))

    def marker(direction, epoch, baseline):
        value = dict(schema='uif.foo-coupled-held-intent/1', direction=direction,
                    manifest_sha256=manifest, intent=asdict(intent), original_sha256=digest(original),
                    accounting_epoch=pinned_sha(epoch), accounting_baseline=pinned_sha(baseline))
        if held_capture is not None:
            value['capture_sha256'] = capture_pin()
            value['writer_barrier_sha256'] = barrier.pin
        return value

    def entry(fd, direction):
        excluded()
        try:
            raw = _retained_handoff_bytes(fd, 'held-' + direction + '.json', 4096)
        except FileNotFoundError:
            return None
        value = decode(raw, limit=4096)
        require(type(value) is dict and {'accounting_epoch', 'accounting_baseline'} <= value.keys()
                and raw == wire(marker(direction, value['accounting_epoch'], value['accounting_baseline'])),
                'foo_held_installer_intent')
        return value

    def started(operation, phase):
        receipt = observe_installer_original(operation, phase)
        require(type(receipt) is dict, 'foo_held_cutover_original')
        direction = 'apply' if phase == 'successor-started' else 'rollback'
        with _handoff_directory(operation_directory) as fd:
            prior = entry(fd, direction)
        require(prior is not None and receipt.get('before_stop') == {
            'epoch': prior['accounting_epoch'], 'baseline': prior['accounting_baseline'],
            'entry_sha256': digest(prior)}, 'foo_held_installer_stop_barrier')
        return {key: value for key, value in receipt.items() if key != 'before_stop'}

    before, after, undo, restored = bind_foo_held_cutover(
        expected_projects=expected_projects, read_enrolled_state=state,
        observe_installer_original=started,
        verify_installer_exclusion=verify_installer_exclusion, clock=clock)

    def check(fd, rollback, *, entered):
        excluded()
        if barrier is not None:
            require(entry(fd, 'resume') is None and not barrier.successor_entered(),
                    'foo_held_installer_admission_entered')
        prior = entry(fd, 'apply')
        replacement = entry(fd, 'rollback')
        require((prior is not None) == (rollback or entered)
                and (replacement is not None) == (rollback and entered),
                'foo_held_installer_replay' if not entered else 'foo_held_installer_original')
        if barrier is not None and (entered or rollback):
            require(barrier.sealed(intent, manifest), 'foo_held_installer_missing_seal')
        successor = rollback != entered
        release = (intent.successor_release_sha256 if successor else
                   intent.inverse_release if rollback else intent.predecessor_release_sha256)
        require(verify_artifacts(intent, manifest, release) is True, 'foo_held_installer_artifacts')
        check_state = (restored if rollback else after) if entered else (undo if rollback else before)
        row = check_state(intent)
        if startup_owners is not None:
            pin = capture_pin()
            startup_owners.check(intent, row, verify_installer_exclusion)
            require(capture_pin() == pin, 'foo_held_installer_capture_changed')
        require(row.accounting_epoch is not None and all(
            row.accounting_epoch != record['accounting_epoch'] for record in (prior, replacement) if record),
                'foo_held_installer_epoch')
        # A replacement starts paused. Its first bracket must also account
        # for completed effects since startup, before the bracket opened.
        # The running predecessor can have a genuine nonzero history.
        if entered or rollback:
            require(row.epoch_model_calls == row.epoch_live_effects == 0,
                    'foo_held_installer_startup_activity')
        excluded()
        return row

    def preflight():
        with _handoff_directory(operation_directory) as fd:
            return check(fd, False, entered=False)

    def reconcile(rollback):
        with _handoff_directory(operation_directory) as fd:
            return check(fd, rollback, entered=True)

    def run(rollback):
        with _handoff_directory(operation_directory) as fd:
            previous = check(fd, rollback, entered=False)
            direction = 'rollback' if rollback else 'apply'
            record = marker(direction, previous.accounting_epoch, previous.accounting_baseline)

            def final_check():
                # The bytes are fsynced but still private. A pre-effect
                # refusal here must not poison the original as entered.
                current = check(fd, rollback, entered=False)
                require(record == marker(direction, previous.accounting_epoch, previous.accounting_baseline)
                        and fenced() is True and current.accounting_epoch == previous.accounting_epoch
                        and current.accounting_baseline == previous.accounting_baseline,
                        'foo_held_installer_coverage_changed')

            with quiesce_effects(intent, previous) as remote_exclusion:
                require(callable(remote_exclusion) and remote_exclusion() is True, 'foo_held_installer_exclusion')
                if barrier is not None and not rollback:
                    excluded()
                    barrier.seal(intent, manifest, lambda: verify_installer_exclusion() is True
                                 and remote_exclusion() is True)

                def fenced():
                    return remote_exclusion() is True and (barrier is None or barrier.sealed(intent, manifest))

                require(fenced() is True, 'foo_held_installer_exclusion')
                _publish_private_original(fd, 'held-' + direction + '.json', wire(record),
                                          prefix='.held-', before_publish=final_check)
                require(entry(fd, direction) == record and fenced() is True, 'foo_held_installer_intent')
                excluded()
                change = restore if rollback else switch
                if startup_owners is None:
                    change(intent, manifest, previous, digest(record))
                else:
                    active = True

                    def still_fenced():
                        return active and verify_installer_exclusion() is True and fenced() is True

                    try:
                        serve = startup_owners.bind(intent, still_fenced)
                        change(intent, manifest, previous, digest(record), serve)
                    finally:
                        active = False
                result = check(fd, rollback, entered=True)
                require(fenced() is True, 'foo_held_installer_exclusion')
            return result

    def handoff(recover):
        """Resume once under Control. Lost replies may only read the original.

        Writers remain sealed until the enrolled Control owner positively
        verifies its original and the selected successor with all holds.
        """
        from .stokowski_foo_writer_barrier import SuccessorSendReadback
        require(control is not None, 'foo_held_installer_control')
        selected, = (b for b in activity_bindings
                     if b.row['release_sha256'] == intent.successor_release_sha256)
        selection = pinned_sha(selected.row['selection_sha256'])

        def verify():
            excluded()
            return (verify_artifacts(intent, manifest, intent.successor_release_sha256) is True
                    and control.verify_control(intent, manifest, selection, control.enrollment_sha256) is True)

        with _handoff_directory(operation_directory) as fd:
            require(verify() and entry(fd, 'rollback') is None and entry(fd, 'apply') is not None,
                    'foo_held_installer_return')
            if not recover:
                previous = check(fd, False, entered=True)
                record = marker('resume', previous.accounting_epoch, previous.accounting_baseline)

                def final_check():
                    current = check(fd, False, entered=True)
                    require(verify() and current.invocation == previous.invocation
                            and marker('resume', current.accounting_epoch, current.accounting_baseline) == record,
                            'foo_held_installer_return_changed')

                _publish_private_original(fd, 'held-resume.json', wire(record),
                                          prefix='.held-', before_publish=final_check)
                require(entry(fd, 'resume') == record and verify(), 'foo_held_installer_return_changed')
                control.resume_uif(intent, manifest, digest(record))
            original_resume = entry(fd, 'resume')
            require(original_resume is not None, 'foo_held_installer_return_missing')
            started_original = started(intent.operation_sha256, 'successor-started')
            invocation = started_original.get('invocation')
            require(invocation != intent.predecessor_invocation and started_original == dict(
                    operation_sha256=intent.operation_sha256, phase='successor-started',
                    intent_sha256=digest(asdict(intent)), invocation=invocation),
                    'foo_held_installer_return_original')

            def read():
                result = control.read_successor()
                require(type(result) is SuccessorSendReadback and result.identity.invocation == invocation
                        and wire(control.observe_resume(intent.operation_sha256, digest(original_resume))) == wire(dict(
                            operation_sha256=intent.operation_sha256, entry_sha256=digest(original_resume),
                            invocation=invocation, project='UIF', selection_sha256=selection,
                            accounting_epoch=original_resume['accounting_epoch'], user_stop=False)),
                        'foo_held_installer_return_unverified')
                activity = _fresh_readback(control.read_accounted_activity, clock=clock, max_age=5,
                                           refusal='foo_held_installer_return_stale')
                require(type(activity) is HeldReadback
                        and activity.installation_sha256 == intent.installation_sha256
                        and activity.release_sha256 == intent.successor_release_sha256
                        and activity.invocation == invocation and activity.paused_projects == result.paused_projects
                        and activity.reservations == result.reservations
                        and activity.accounting_epoch == original_resume['accounting_epoch']
                        and activity.accounting_baseline == original_resume['accounting_baseline']
                        and activity.active_workers == activity.active_writes == 0
                        and activity.epoch_model_calls == activity.epoch_live_effects == 0,
                        'foo_held_installer_return_activity')
                from .stokowski_foo_held_startup import _binding
                checkpoint, _ = _binding(startup_owners.checkpoint_path, startup_owners.checkpoint_sha256)
                require(activity.settlements_sha256 == checkpoint['settlements_sha256']
                        and activity.retained_projection_sha256 == digest(dict(
                            operation_sha256=intent.operation_sha256, invocation=invocation, project='UIF',
                            failed_sha256=checkpoint['failed_sha256'],
                            retrying_sha256=checkpoint['retrying_sha256'])), 'foo_held_installer_return_projection')
                return result

            require(verify() and entry(fd, 'rollback') is None, 'foo_held_installer_return')
            # The returned binding is scoped to this verification. Independently
            # launched writers must reopen the immutable admission themselves.
            return barrier.activate_successor(intent, manifest, selection, expected_projects=expected_projects,
                                              read_successor=read, verify_exclusion=verify)

    def observe(stage, call):
        started = monotonic()
        try:
            result = call()
        except Hold as exc:
            code = exc.args[0] if len(exc.args) == 1 and type(exc.args[0]) is str else None
            reason = code if code in {"foo_held_installer_admission_entered",
                "foo_held_cutover_custody", "foo_held_installer_replay",
                "foo_held_installer_coverage_changed"} else "installer_held"
            record_diagnostic("installer", stage, "hold", reason, started,
                              operation=intent.operation_sha256)
            raise
        except (TimeoutError, OSError) as exc:
            record_diagnostic("installer", stage,
                              "timeout" if isinstance(exc, TimeoutError) else "unavailable",
                              "installer_unresolved", started, operation=intent.operation_sha256)
            raise
        record_diagnostic("installer", stage, "verified", "held_state_verified", started,
                          operation=intent.operation_sha256)
        return result

    return CoupledHeldInstaller(lambda: observe("preflight", preflight),
                                lambda: observe("apply", lambda: run(False)),
                                lambda: observe("reconcile_apply", lambda: reconcile(False)),
                                lambda: observe("rollback", lambda: run(True)),
                                lambda: observe("reconcile_rollback", lambda: reconcile(True)),
                                lambda: observe("resume", lambda: handoff(False)),
                                lambda: observe("reconcile_resume", lambda: handoff(True)))


def bind_foo_isolated_startup_reads(*, intent, manifest_sha256, operation_directory, projects,
                                    owners, verify_installer_exclusion):
    """Installer-local read side only, under an already entered original.

    The current preflight cannot enter an isolation stop. This adapter can
    neither create an entry nor substitute an isolated row for a predecessor.
    It returns the cold-start server and the corresponding post-start read.
    """
    from .stokowski_foo_isolated_startup import IsolatedStartupOwners
    from .stokowski_foo_held_transport import HeldReadBinding
    require(type(owners) is IsolatedStartupOwners and type(owners.binding) is HeldReadBinding
            and type(intent) is HeldOverlayIntent and isinstance(operation_directory, Path)
            and operation_directory.is_absolute() and operation_directory != Path('/')
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256
            and callable(verify_installer_exclusion), 'foo_isolated_installer_binding')
    manifest = pinned_sha(manifest_sha256)
    direction = owners.binding.row.get('isolated_direction')
    require(direction in ('forward', 'rollback'), 'foo_isolated_installer_direction')
    phases = ('apply',) if direction == 'forward' else ('apply', 'rollback')
    barrier = owners.binding.barrier
    path = operation_directory / 'intent.json'
    original = protected_record(path)
    require(type(original) is dict and original.get('operation') == operation_directory.name
            and original.get('manifest') == manifest
            and original.get('held_intent_sha256') == digest(asdict(intent))
            and original.get('writer_barrier_sha256') == barrier.pin
            and type(original.get('isolated_readers')) is dict
            and set(original['isolated_readers']) == {'forward', 'rollback'}
            and all(type(item) is dict and set(item) == {'binding_sha256', 'checkpoint_sha256'}
                    and pinned_sha(item['binding_sha256']) and pinned_sha(item['checkpoint_sha256'])
                    for item in original['isolated_readers'].values())
            and all(len({item[key] for item in original['isolated_readers'].values()}) == 2
                    for key in ('binding_sha256', 'checkpoint_sha256'))
            and original['isolated_readers'][direction] == {
                'binding_sha256': owners.binding.pin, 'checkpoint_sha256': owners.checkpoint_sha256},
            'foo_isolated_installer_operation')
    directory = operation_directory.lstat()

    def entries():
        require(verify_installer_exclusion() is True and wire(protected_record(path)) == wire(original),
                'foo_isolated_installer_exclusion')
        result = []
        with _handoff_directory(operation_directory) as fd:
            current = os.fstat(fd)
            require((directory.st_dev, directory.st_ino) == (current.st_dev, current.st_ino),
                    'foo_isolated_installer_changed')
            for phase in ('apply', 'rollback', 'resume'):
                try:
                    raw = _retained_handoff_bytes(fd, 'held-' + phase + '.json', 4096)
                except FileNotFoundError:
                    require(phase not in phases, 'foo_isolated_installer_missing')
                    continue
                value = decode(raw, limit=4096)
                if type(value) is dict and value.get('schema') == 'uif.foo-isolation-intent/1':
                    from .stokowski_foo_isolation_issuer import validate_isolation_entry
                    require(phase in phases and raw == wire(value), 'foo_isolated_installer_entry')
                    validate_isolation_entry(value, intent=intent, manifest=manifest,
                                             original=original, barrier=barrier, phase=phase)
                    result.append(value)
                    continue
                require(phase in phases and type(value) is dict and raw == wire(dict(
                        schema='uif.foo-coupled-held-intent/1', direction=phase,
                        manifest_sha256=manifest, intent=asdict(intent), original_sha256=digest(original),
                        writer_barrier_sha256=barrier.pin, capture_sha256=pinned_sha(value.get('capture_sha256')),
                        accounting_epoch=pinned_sha(value.get('accounting_epoch')),
                        accounting_baseline=pinned_sha(value.get('accounting_baseline')))),
                        'foo_isolated_installer_entry')
                result.append(value)
        require(len({item['accounting_epoch'] for item in result}) == len(phases)
                and len({item['capture_sha256'] for item in result}) == 1
                and verify_installer_exclusion() is True, 'foo_isolated_installer_history')
        return tuple(result)

    prior = entries()

    def excluded():
        return entries() == prior

    def observe():
        require(excluded(), 'foo_isolated_installer_changed')
        value = owners._observe(intent, manifest, projects, direction, entries)
        require(excluded(), 'foo_isolated_installer_changed')
        return value

    return owners._bind(intent, manifest, projects, direction, excluded), observe
