"""Protected installer composition for a single isolated replacement on Foo.

There is deliberately no write action on the ordinary delivery socket.
Only the coupled release owner holds these ports. Issue, stop and selection
are separate durable actions, and reconstruction never reissues one.
"""
from dataclasses import asdict, dataclass, replace
from collections.abc import Callable
from time import time

from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_authority_readback import bind_foo_held_authority_readback
from .stokowski_foo_held_cutover import HeldReservation
from .stokowski_foo_held_installer import _port_identity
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


def bind_coupled_isolation(*, artifacts, intent, manifest_sha256, operation_directory, projects,
                           forward_owners, rollback_owners, read_reservations,
                           verify_installer_exclusion, verify_persistent_exclusion,
                           read_project_inventory, read_pre_stop, read_successor_invocation,
                           quiesce_effects, stop, observe_stop, switch, restore, observe_start,
                           clock=time):
    """One operation, one authenticated reservation view and two cold-start paths."""
    require(type(artifacts) is IsolationArtifacts and callable(read_reservations),
            'foo_coupled_isolation_artifacts')
    for effect in (stop, switch, restore):
        _ports(effect, read_reservations, read_pre_stop, read_successor_invocation, observe_stop,
               observe_start, artifacts.verify_effective_state, artifacts.verify_reviewed_packages,
               verify_installer_exclusion, verify_persistent_exclusion, read_project_inventory,
               quiesce_effects, clock)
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
        expected = check()
        require(not (operation_directory / 'intent.json').exists(), 'foo_coupled_isolation_existing')
        actual = issue_foo_isolation_operation(stop=stop, **common)
        require(actual == expected, 'foo_coupled_isolation_issue')
        return actual

    installer = bind_foo_isolation_installer(**common, read_pre_stop=evidence,
        read_successor_invocation=read_successor_invocation, quiesce_effects=quiesce_effects,
        stop=stop, observe_stop=observe_stop, verify_persistent_exclusion=verify_persistent_exclusion)
    tx = bind_foo_isolation_transaction(**common, isolation_installer=installer,
        verify_persistent_exclusion=verify_persistent_exclusion, switch=switch, restore=restore,
        observe_start=observe_start)

    def confirmed(action, direction):
        def run():
            result = action()
            effective(direction)
            require(result.reservations == preserved() and protected_record(
                    operation_directory / 'intent.json') == original, 'foo_coupled_isolation_changed')
            return result
        return run

    return CoupledIsolation(check, issue, installer.preflight, replace(tx,
        apply=confirmed(tx.apply, 'forward'), reconcile_apply=confirmed(tx.reconcile_apply, 'forward'),
        rollback=confirmed(tx.rollback, 'inverse'),
        reconcile_rollback=confirmed(tx.reconcile_rollback, 'inverse')))
