"""Protected installer composition for a single isolated replacement on Foo.

There is deliberately no write action on the ordinary delivery socket.
Only the coupled release owner holds these ports. Issue, stop and selection
are separate durable actions, and reconstruction never reissues one.
"""
from dataclasses import asdict, dataclass, replace
from collections.abc import Callable
from time import monotonic, time
import os

from .handoff_store import decode, digest, require, wire
from .effect_authority import pinned_sha
from .stokowski_diagnostics import record_diagnostic
from .quota_handoff import token
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_authority_readback import bind_foo_held_authority_readback
from .stokowski_foo_held_cutover import HeldReadback, HeldReservation, custody_sha256
from .stokowski_foo_held_installer import _port_identity, SuccessorControl, bind_foo_isolated_startup_reads
from .stokowski_foo_writer_barrier import SuccessorSendReadback
from .stokowski_foo_held_journal_owners import bind_foo_held_journal_owners
from .stokowski_foo_isolation_artifacts import IsolationArtifacts
from .stokowski_foo_isolation_issuer import (
    _inventory, _original, _ports, issue_foo_isolation_operation, bind_foo_isolation_installer,
)
from .stokowski_foo_isolation_transaction import bind_foo_isolation_transaction


def bind_installer_reservations(*, authority_path, authority_sha256, observe_authority,
                                journal_owners_path, journal_owners_sha256, owner_readers,
                                installation_sha256, verify_installer_exclusion):
    """Compare repeated live reads of the exact Authority and enrolled journals."""
    shared = dict(installation_sha256=installation_sha256,
                  verify_installer_exclusion=verify_installer_exclusion)
    authority = bind_foo_held_authority_readback(enrollment_path=authority_path,
        enrollment_sha256=authority_sha256, observe_authority=observe_authority, **shared)
    journals = bind_foo_held_journal_owners(custody_path=journal_owners_path,
        custody_sha256=journal_owners_sha256, read_authority=authority,
        owner_readers=owner_readers, **shared)

    def observe():
        require(verify_installer_exclusion() is True, 'foo_isolation_reservation_exclusion')
        a, j = authority(), journals()
        require(a and tuple(f for f, _ in a) == tuple(sorted({f for f, _, _ in j}))
                == tuple(f for f, _, _ in j) and a == authority() and j == journals()
                and verify_installer_exclusion() is True, 'foo_isolation_reservation_join')
        return tuple(HeldReservation(f, c, journal, replay)
                     for (f, c), (_, journal, replay) in zip(a, j, strict=True))
    return observe


@dataclass(frozen=True)
class CoupledIsolation:
    check: Callable
    issue: Callable
    preflight: Callable
    transaction: object
    resume: Callable
    reconcile_resume: Callable
    inspect_resume_activity: Callable


def _control_ports(control):
    require(type(control) is SuccessorControl, 'foo_coupled_isolation_control')
    pinned_sha(control.enrollment_sha256)
    ports = (control.verify_control, control.resume_uif, control.observe_resume,
             control.read_successor, control.read_accounted_activity)
    require(all(callable(port) for port in ports)
            and len({_port_identity(port) for port in ports}) == len(ports),
            'foo_coupled_isolation_control_ports')
    return ports


def bind_coupled_isolation(*, artifacts, intent, manifest_sha256, operation_directory, projects,
                           forward_owners, rollback_owners, read_reservations,
                           verify_installer_exclusion, verify_persistent_exclusion,
                           read_project_inventory, read_pre_stop, read_successor_invocation,
                           quiesce_effects, stop, observe_stop, switch, restore, observe_start,
                           clock=time, successor_control=None, continue_placed=None, repair=None):
    """One operation, one authenticated reservation view and two cold-start paths."""
    require(type(artifacts) is IsolationArtifacts and callable(read_reservations),
            'foo_coupled_isolation_artifacts')
    control = successor_control
    control_ports = ()
    if control is not None:
        control_ports = _control_ports(control)
        require(_port_identity(quiesce_effects) not in {_port_identity(p) for p in control_ports},
                'foo_coupled_isolation_control_ports')
        _ports(control.resume_uif, control.verify_control, control.observe_resume,
               control.read_successor, control.read_accounted_activity,
               stop, switch, restore, read_reservations, read_pre_stop, read_successor_invocation,
               observe_stop, observe_start, artifacts.verify_effective_state,
               artifacts.verify_reviewed_packages, verify_installer_exclusion,
               verify_persistent_exclusion, read_project_inventory, quiesce_effects, clock)
    if continue_placed is not None:
        _ports(continue_placed, stop, switch, restore, *control_ports)
    for effect in (stop, switch, restore):
        _ports(effect, read_reservations, read_pre_stop, read_successor_invocation, observe_stop,
               observe_start, artifacts.verify_effective_state, artifacts.verify_reviewed_packages,
               verify_installer_exclusion, verify_persistent_exclusion, read_project_inventory,
               quiesce_effects, clock, *control_ports)
    require(len({_port_identity(p) for p in (stop, switch, restore)}) == 3, 'foo_coupled_isolation_ports')

    def preserved():
        rows = read_reservations()
        require(type(rows) is tuple and rows and all(type(r) is HeldReservation for r in rows)
                and tuple(r.fence_sha256 for r in rows) == tuple(sorted({r.fence_sha256 for r in rows}))
                and digest(dict(projects=projects, reservations=[asdict(r) for r in rows]))
                    == intent.custody_sha256, 'foo_coupled_isolation_custody')
        return rows

    bindings = dict(intent=intent, manifest_sha256=manifest_sha256, operation_directory=operation_directory,
                    projects=projects, forward_owners=replace(forward_owners, read_reservations=preserved),
                    rollback_owners=replace(rollback_owners, read_reservations=preserved))
    if control is not None:
        bindings['successor_control_sha256'] = control.enrollment_sha256
    original = _original(**bindings)
    original['project_inventory_sha256'] = _inventory(read_project_inventory, intent, projects, clock)

    def effective(direction):
        require(verify_installer_exclusion() is True
                and artifacts.verify_effective_state(intent, original, direction) is True
                and verify_installer_exclusion() is True, 'foo_coupled_isolation_effective')

    def check():
        require(verify_installer_exclusion() is True
                and artifacts.verify_reviewed_packages(intent, original) is True
                and _inventory(read_project_inventory, intent, projects, clock)
                    == original['project_inventory_sha256'], 'foo_coupled_isolation_preflight')
        before = preserved()
        effective('predecessor')
        require(before == preserved() and verify_installer_exclusion() is True,
                'foo_coupled_isolation_changed')
        return digest(original)

    def evidence(direction):
        effective('predecessor' if direction == 'forward' else 'forward')
        preserved()
        return read_pre_stop(direction)

    common = dict(**bindings, verify_installer_exclusion=verify_installer_exclusion,
                  verify_reviewed_packages=artifacts.verify_reviewed_packages,
                  read_project_inventory=read_project_inventory, clock=clock)
    def issue():
        require(repair is None, 'foo_coupled_isolation_repair')
        expected = check()
        require(not (operation_directory / 'intent.json').exists(), 'foo_coupled_isolation_existing')
        actual = issue_foo_isolation_operation(stop=stop, **common)
        require(actual == expected, 'foo_coupled_isolation_issue')
        return actual

    installer = bind_foo_isolation_installer(**common, read_pre_stop=evidence,
        read_successor_invocation=read_successor_invocation, quiesce_effects=quiesce_effects,
        stop=stop, observe_stop=observe_stop, verify_persistent_exclusion=verify_persistent_exclusion)
    if repair is not None:
        preflight = lambda: require(False, 'foo_coupled_isolation_repair')
    else:
        preflight = installer.preflight
    tx = bind_foo_isolation_transaction(**common, isolation_installer=installer,
        verify_persistent_exclusion=verify_persistent_exclusion, switch=switch, restore=restore,
        observe_start=observe_start, continue_placed=continue_placed, repair=repair)

    def confirmed(action, direction):
        def run():
            result = action()
            effective(direction)
            require(result.reservations == preserved() and protected_record(
                    operation_directory / 'intent.json') == original, 'foo_coupled_isolation_changed')
            # Before ``held-resume.json`` exists, a Control event client cannot
            # authenticate: that original is one of its authenticated inputs.
            # Use the existing pre-entry owner read in that phase.  Once the
            # original exists, use Control's separate authenticated event.
            # Neither branch treats elapsed wall time as an outage, retry, or
            # new startup permission.  The inverse stays on its existing
            # reader.
            if control is not None and direction == 'forward':
                if (operation_directory / 'held-resume.json').exists():
                    fresh = control.read_accounted_activity()
                else:
                    owners = bindings['forward_owners']
                    _serve, observe = bind_foo_isolated_startup_reads(
                        intent=intent, manifest_sha256=manifest_sha256,
                        operation_directory=operation_directory, projects=projects, owners=owners,
                        verify_installer_exclusion=verify_installer_exclusion)
                    fresh = observe()
                require(type(fresh) is HeldReadback
                        and replace(fresh, observed_at=result.observed_at) == result
                        and verify_installer_exclusion() is True
                        and protected_record(operation_directory / 'intent.json') == original,
                        'foo_coupled_isolation_refresh')
                return fresh
            return result
        return run

    verified_tx = replace(tx,
        apply=confirmed(tx.apply, 'forward'), reconcile_apply=confirmed(tx.reconcile_apply, 'forward'),
        rollback=confirmed(tx.rollback, 'inverse'),
        reconcile_rollback=confirmed(tx.reconcile_rollback, 'inverse'),
        continue_placed=confirmed(tx.continue_placed, 'forward') if continue_placed is not None else tx.continue_placed)

    resume_owner = _bind_resume(intent=intent, original=original, operation_directory=operation_directory,
        projects=projects, forward_owners=forward_owners, control=control,
        artifacts=artifacts, effective=effective, preserved=preserved,
        verify_persistent_exclusion=verify_persistent_exclusion,
        postflight=verified_tx.reconcile_apply, clock=clock)

    return CoupledIsolation(check, issue, preflight, verified_tx,
                            resume_owner.resume, resume_owner.reconcile_resume,
                            resume_owner.inspect_resume_activity)


@dataclass(frozen=True)
class CoupledIsolationResume:
    resume: Callable
    reconcile_resume: Callable
    inspect_resume_activity: Callable | None = None


def _bind_resume(*, intent, original, operation_directory, projects, forward_owners, control,
                 artifacts, effective, preserved, verify_persistent_exclusion, postflight, clock):
    directory_identity = operation_directory.lstat()
    def handoff(recover, *, inspect_pin=None):
        """One Control original, then one immutable admission beside the old seal."""
        require(control is not None and original.get('successor_control_sha256')
                == pinned_sha(control.enrollment_sha256), 'foo_coupled_isolation_control')
        barrier = forward_owners.binding.barrier
        selection = pinned_sha(forward_owners.binding.row['selection_sha256'])
        manifest = original['manifest']
        names = ('held-apply.json', 'held-switch-forward.json')
        with _handoff_directory(operation_directory) as fd:
            def originals():
                result = []
                for name in names:
                    raw = _retained_handoff_bytes(fd, name, 4096)
                    value = decode(raw, limit=4096)
                    require(raw == wire(value), 'foo_coupled_isolation_resume_original')
                    result.append(digest(value))
                return tuple(result)

            def verify_scope():
                effective('forward')
                current = operation_directory.lstat()
                require((current.st_dev,current.st_ino,current.st_uid,current.st_mode) ==
                        (directory_identity.st_dev,directory_identity.st_ino,
                         directory_identity.st_uid,directory_identity.st_mode)
                        and protected_record(operation_directory/'intent.json') == original
                        and artifacts.verify_reviewed_packages(intent, original) is True
                        and not {'held-rollback.json', 'held-switch-rollback.json'} & set(os.listdir(fd))
                        and verify_persistent_exclusion(intent, manifest, originals()[0]) is True
                        and control.verify_control(intent, manifest, selection, control.enrollment_sha256) is True,
                        'foo_coupled_isolation_resume_exclusion')
                return True

            def verify():
                require(barrier.sealed(intent, manifest), 'foo_coupled_isolation_resume_exclusion')
                return verify_scope()

            def retained(row):
                started = monotonic()

                def check(ok, reason):
                    if not ok:
                        record_diagnostic("installer", "resume", "hold", reason, started,
                                          operation=intent.operation_sha256)
                        require(False, 'foo_coupled_isolation_resume_activity')

                check(type(row) is HeldReadback, "activity_type")
                check(row.installation_sha256 == intent.installation_sha256, "activity_installation")
                check(row.release_sha256 == intent.successor_release_sha256, "activity_release")
                check(row.invocation != intent.predecessor_invocation, "activity_invocation")
                check(row.active_workers == 0, "activity_workers")
                check(row.active_writes == 0, "activity_writes")
                check(row.epoch_model_calls == 0, "activity_model_calls")
                check(row.epoch_live_effects == 0, "activity_effects")
                check(row.accounting_epoch is not None, "activity_epoch")
                check(row.accounting_baseline is not None, "activity_baseline")
                check(row.retained_projection_sha256 is not None, "activity_projection")
                check(row.settlements_sha256 is not None, "activity_settlements")
                check(row.reservations == preserved(), "activity_reservations")
                check(custody_sha256(replace(row, paused_projects=projects)) == intent.custody_sha256,
                      "activity_custody")
                return dict(invocation=row.invocation, accounting_epoch=row.accounting_epoch,
                    accounting_baseline=row.accounting_baseline,
                    retained_projection_sha256=row.retained_projection_sha256,
                    settlements_sha256=row.settlements_sha256,
                    reservations_sha256=digest([asdict(r) for r in row.reservations]))

            def record(row):
                stop_pin, switch_pin = originals()
                return dict(schema='uif.foo-isolated-resume/1', operation_sha256=intent.operation_sha256,
                    original_sha256=digest(original), manifest_sha256=manifest,
                    control_sha256=control.enrollment_sha256, selection_sha256=selection,
                    stop_entry_sha256=stop_pin, switch_entry_sha256=switch_pin,
                    custody_sha256=intent.custody_sha256, retained=retained(row))

            verify()
            if not recover:
                require('held-resume.json' not in os.listdir(fd),
                        'foo_coupled_isolation_resume_replay')
                previous = postflight()
                expected = record(previous)
                def final_check():
                    verify()
                    require(record(postflight()) == expected,
                            'foo_coupled_isolation_resume_changed')
                _publish_private_original(fd, 'held-resume.json', wire(expected),
                                          prefix='.isolated-resume-', before_publish=final_check)
            raw = _retained_handoff_bytes(fd, 'held-resume.json', 4096)
            entered = decode(raw, limit=4096)
            require(type(entered) is dict and raw == wire(entered)
                    and set(entered) == {'schema','operation_sha256','original_sha256','manifest_sha256',
                        'control_sha256','selection_sha256','stop_entry_sha256','switch_entry_sha256',
                        'custody_sha256','retained'}
                    and type(entered.get('retained')) is dict
                    and set(entered['retained']) == {'invocation','accounting_epoch','accounting_baseline',
                        'retained_projection_sha256','settlements_sha256','reservations_sha256'},
                    'foo_coupled_isolation_resume_original')
            stop_pin, switch_pin = originals()
            require(entered == dict(entered, schema='uif.foo-isolated-resume/1',
                    operation_sha256=intent.operation_sha256, original_sha256=digest(original),
                    manifest_sha256=manifest, control_sha256=control.enrollment_sha256,
                    selection_sha256=selection, stop_entry_sha256=stop_pin, switch_entry_sha256=switch_pin,
                    custody_sha256=intent.custody_sha256), 'foo_coupled_isolation_resume_original')
            token(entered['retained']['invocation'])
            for key, value in entered['retained'].items():
                if key != 'invocation':
                    pinned_sha(value)
            verify()
            require(verify_persistent_exclusion(intent, manifest, stop_pin) is True,
                    'foo_coupled_isolation_resume_exclusion')
            if inspect_pin is not None:
                # Read the authenticated activity branch for an existing entry.
                # A missing response is never a reason to issue another resume.
                require(recover and digest(entered) == pinned_sha(inspect_pin)
                        and not barrier.successor_entered(), 'foo_coupled_pending_entry')
                activity = control.read_accounted_activity()
                require(activity.paused_projects == projects and retained(activity) == entered['retained'],
                        'foo_coupled_pending_changed')
                verify()
                require(not barrier.successor_entered() and originals() == (stop_pin, switch_pin)
                        and _retained_handoff_bytes(fd, 'held-resume.json', 4096) == raw,
                        'foo_coupled_pending_changed')
                return activity
            if not recover:
                require(entered == expected, 'foo_coupled_isolation_resume_original')
                before_resume = control.read_accounted_activity()
                require(retained(before_resume) == entered['retained']
                        and before_resume.paused_projects == projects,
                        'foo_coupled_isolation_resume_changed')
                verify()
                control.resume_uif(intent, manifest, digest(entered))

            # Activation verifies the original seal with its own exclusive
            # descriptor. A second open + shared flock would refuse our own
            # admission. Retain all the other custody checks inside that lock.
            def read():
                verify_scope()
                result = control.read_successor()
                require(type(result) is SuccessorSendReadback
                        and result.identity.invocation == entered['retained']['invocation']
                        and result.operation_sha256 == intent.operation_sha256
                        and result.selection_sha256 == selection
                        and result.release_sha256 == intent.successor_release_sha256
                        and result.paused_projects == tuple(p for p in projects if p != 'UIF')
                        and result.reservations == preserved()
                        and wire(control.observe_resume(intent.operation_sha256, digest(entered))) == wire(dict(
                            operation_sha256=intent.operation_sha256, entry_sha256=digest(entered),
                            invocation=result.identity.invocation, project='UIF', selection_sha256=selection,
                            accounting_epoch=entered['retained']['accounting_epoch'], user_stop=False)),
                        'foo_coupled_isolation_resume_unverified')
                activity = control.read_accounted_activity()
                require(retained(activity) == entered['retained']
                        and activity.paused_projects == result.paused_projects,
                        'foo_coupled_isolation_resume_changed')
                require(originals() == (stop_pin, switch_pin), 'foo_coupled_isolation_resume_changed')
                verify_scope()
                return result

            return barrier.activate_successor(intent, manifest, selection, expected_projects=projects,
                                               read_successor=read, verify_exclusion=verify_scope)

    def inspect_resume_activity(entry_sha256):
        """Read only activity. A paused result cannot prove a send was never attempted."""
        return handoff(True, inspect_pin=pinned_sha(entry_sha256))

    return CoupledIsolationResume(lambda: handoff(False), lambda: handoff(True), inspect_resume_activity)


def bind_coupled_isolation_resume(*, artifacts, intent, manifest_sha256, operation_directory,
        projects, forward_owners, rollback_owners, expected_original_sha256, read_reservations,
        verify_installer_exclusion, verify_persistent_exclusion, successor_control, clock=time):
    """Read-only recovery of an entered resume without rebuilding paused stop ports.

    The caller pins the issued operation original. This constructor permits only
    reconciliation; it cannot send a resume or initiate stop, switch or inverse.
    Control's authenticated successor readback supplies the current pause state.
    """
    require(type(successor_control) is SuccessorControl and type(artifacts) is IsolationArtifacts,
            'foo_coupled_isolation_control')
    control = successor_control
    _control_ports(control)
    _ports(control.resume_uif, read_reservations, verify_installer_exclusion,
           verify_persistent_exclusion, artifacts.verify_reviewed_packages,
           artifacts.verify_effective_state, control.verify_control, control.observe_resume,
           control.read_successor, control.read_accounted_activity, clock)
    bindings = dict(intent=intent, manifest_sha256=manifest_sha256,
        operation_directory=operation_directory, projects=projects,
        forward_owners=forward_owners, rollback_owners=rollback_owners,
        successor_control_sha256=control.enrollment_sha256)
    original = protected_record(operation_directory/'intent.json')
    expected = _original(**bindings)
    require(type(original) is dict and digest(original) == pinned_sha(expected_original_sha256)
            and type(projects) is tuple and len(projects) == 6
            and set(original) == set(expected) | {'project_inventory_sha256'}
            and all(original[key] == value for key, value in expected.items()),
            'foo_coupled_isolation_resume_original')
    pinned_sha(original['project_inventory_sha256'])
    def preserved():
        rows = read_reservations()
        require(type(rows) is tuple and rows and all(type(row) is HeldReservation for row in rows)
                and tuple(row.fence_sha256 for row in rows) == tuple(sorted({row.fence_sha256 for row in rows}))
                and digest(dict(projects=projects,reservations=[asdict(row) for row in rows]))
                    == intent.custody_sha256, 'foo_coupled_isolation_custody')
        return rows
    def effective(direction):
        require(verify_installer_exclusion() is True
                and artifacts.verify_effective_state(intent, original, direction) is True
                and verify_installer_exclusion() is True, 'foo_coupled_isolation_effective')
    def no_new_resume():
        require(False, 'foo_coupled_isolation_resume_recovery_only')
    owner = _bind_resume(intent=intent, original=original, operation_directory=operation_directory,
        projects=projects, forward_owners=forward_owners, control=control, artifacts=artifacts,
        effective=effective, preserved=preserved, verify_persistent_exclusion=verify_persistent_exclusion,
        postflight=no_new_resume, clock=clock)
    return CoupledIsolationResume(no_new_resume, owner.reconcile_resume)
