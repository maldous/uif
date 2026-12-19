"""Installer-local root custody witness, never a surrogate service journal.

The enrolled directory/marker reader measures exact inventories. Authority's
claim digest already includes its verified history. Combining these observations
pins custody and replay inputs; it does not settle an outstanding external write.
"""
from hashlib import sha256
import os
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from .stokowski_foo_held_journal_owners import HeldJournalOwnerObservation, HeldJournalOwnerRow


ROLE = 'installer-local'


def bootstrap_journal_row(*, installation_sha256, operation_sha256, enrollment_sha256,
        journal_sha256, fence_sha256, claim_sha256, workspace_marker_inventory_sha256):
    """Pure deterministic digest formula, also used for offline reconciliation."""
    for pin in (installation_sha256,operation_sha256,enrollment_sha256,journal_sha256,
                fence_sha256,claim_sha256,workspace_marker_inventory_sha256):
        pinned_sha(pin)
    shared = dict(installation_sha256=installation_sha256,operation_sha256=operation_sha256,
                  fence_sha256=fence_sha256,workspace_marker_inventory_sha256=workspace_marker_inventory_sha256)
    journals = digest(dict(schema='uif.foo-installer-local-journal/1', **shared,
        enrollment_sha256=enrollment_sha256,journal_inventory_sha256=journal_sha256))
    replay = digest(dict(schema='uif.foo-installer-local-replay/1', **shared,claim_sha256=claim_sha256))
    return HeldJournalOwnerRow(fence_sha256,journals,replay)


def _reader_sha256():
    return sha256(Path(__file__).read_bytes()).hexdigest()


def bind_bootstrap_journal_owner(*, enrollment_path, enrollment_sha256, installation_sha256,
        operation_sha256, read_authority, read_direct_inventory, verify_installer_exclusion,
        observe_installer=None):
    """Return one authenticated HeldJournalOwnerObservation for installer-local.

    read_direct_inventory() returns exactly (journal_pin, ((fence, marker_pin),
    ...)), measured by the separately enrolled real directory/marker reader.
    One scan per observation is intentional: the outer journal-owner join repeats
    the callback. The expected Authority roster has a general bounded count,
    preserving the complete enrolled set, including historical/uncertain claims.
    """
    require(isinstance(enrollment_path,Path) and enrollment_path.is_absolute()
            and all(callable(port) for port in (read_authority,read_direct_inventory,
                                              verify_installer_exclusion)),
            'foo_bootstrap_journal_binding')
    expected = pinned_sha(enrollment_sha256)
    installation = pinned_sha(installation_sha256)
    operation = pinned_sha(operation_sha256)
    profile = protected_record(enrollment_path)
    require(type(profile) is dict and digest(profile) == expected and set(profile) == {
        'schema','role','installation_sha256','operation_sha256','owner','authority','inventory'}
        and profile['schema'] == 'uif.foo-bootstrap-installer-journal/1'
        and profile['role'] == ROLE and profile['installation_sha256'] == installation
        and profile['operation_sha256'] == operation, 'foo_bootstrap_journal_enrollment')
    owner = profile['owner']
    require(type(owner) is dict and set(owner) == {'unit','uid','reader_sha256','installation_sha256'}
            and type(owner['unit']) is str
            and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service',owner['unit'])
            and type(owner['uid']) is int and owner['uid'] == 0
            and owner['installation_sha256'] == installation
            and pinned_sha(owner['reader_sha256']) == _reader_sha256(),
            'foo_bootstrap_journal_owner')
    owner_pin = digest(owner)
    authority = profile['authority']
    require(type(authority) is list and 0 < len(authority) <= 256
            and all(type(row) is dict and set(row) == {'fence_sha256','claim_sha256'} for row in authority),
            'foo_bootstrap_journal_authority')
    expected_authority = tuple((pinned_sha(row['fence_sha256']),pinned_sha(row['claim_sha256']))
                               for row in authority)
    fences = tuple(fence for fence,_ in expected_authority)
    require(fences == tuple(sorted(set(fences))), 'foo_bootstrap_journal_authority')
    inventory = profile['inventory']
    require(type(inventory) is dict and set(inventory) == {'journal_sha256','workspace_markers'}
            and type(inventory['workspace_markers']) is list
            and all(type(row) is dict and set(row) == {'fence_sha256','inventory_sha256'}
                    for row in inventory['workspace_markers']), 'foo_bootstrap_journal_inventory')
    expected_markers = tuple((pinned_sha(row['fence_sha256']),pinned_sha(row['inventory_sha256']))
                             for row in inventory['workspace_markers'])
    require(tuple(fence for fence,_ in expected_markers) == fences, 'foo_bootstrap_journal_inventory')
    expected_inventory = (pinned_sha(inventory['journal_sha256']),expected_markers)
    observe_process = (bind_control_systemd_identity(owner['unit']) if observe_installer is None
                       else observe_installer)
    require(callable(observe_process), 'foo_bootstrap_journal_owner')

    def current():
        require(os.getresuid() == (0,0,0) and verify_installer_exclusion() is True
                and wire(protected_record(enrollment_path)) == wire(profile)
                and _reader_sha256() == owner['reader_sha256'], 'foo_bootstrap_journal_exclusion')
        process = observe_process()
        require(type(process) is ControlProcessIdentity and process.pid == os.getpid(),
                'foo_bootstrap_journal_process')
        return process

    def observe():
        process = current()
        first = read_authority()
        require(type(first) is tuple and first == expected_authority, 'foo_bootstrap_journal_authority')
        measured = read_direct_inventory()
        require(type(measured) is tuple and len(measured) == 2
                and type(measured[1]) is tuple
                and all(type(row) is tuple and len(row) == 2 for row in measured[1])
                and measured == expected_inventory, 'foo_bootstrap_journal_inventory')
        rows = tuple(bootstrap_journal_row(installation_sha256=installation,
            operation_sha256=operation,enrollment_sha256=expected,journal_sha256=measured[0],
            fence_sha256=fence,claim_sha256=claim,workspace_marker_inventory_sha256=marker)
            for (fence,claim),(_,marker) in zip(first,measured[1],strict=True))
        require(read_authority() == first and current() == process,
                'foo_bootstrap_journal_changed')
        return HeldJournalOwnerObservation(ROLE,owner_pin,expected,rows)

    return observe
