"""Read authenticated post-admission reservations without rebasing custody.

The held cutover readers intentionally expose opaque, fence-keyed pins.  This
adapter captures their complete predecessor cohort before admission and, once
the successor has been admitted, permits only a separately authenticated set
of new reservations for one project.  It is a reader: it neither grants,
releases, retries, nor changes a claim.
"""

from collections.abc import Callable
from dataclasses import dataclass

from .effect_authority import pinned_sha
from .handoff_store import require
from .quota_handoff import token
from .stokowski_foo_held_cutover import HeldReservation


@dataclass(frozen=True)
class SuccessorReservation:
    """The authenticated normal-operation identity for one new reservation."""

    project: str
    issue_id: str
    operation_id: str
    fence_sha256: str
    claim_sha256: str
    journals_sha256: str
    replay_fence_sha256: str

    def __post_init__(self):
        for value in (self.project, self.issue_id, self.operation_id):
            token(value)
        for value in (self.fence_sha256, self.claim_sha256,
                      self.journals_sha256, self.replay_fence_sha256):
            pinned_sha(value)


def _authority(rows):
    require(type(rows) is tuple and rows
            and all(type(row) is tuple and len(row) == 2 for row in rows),
            'foo_successor_reservations_authority')
    result = {}
    for fence, claim in rows:
        fence, claim = pinned_sha(fence), pinned_sha(claim)
        require(fence not in result, 'foo_successor_reservations_authority')
        result[fence] = claim
    return result


def _journals(rows):
    require(type(rows) is tuple and rows
            and all(type(row) is tuple and len(row) == 3 for row in rows),
            'foo_successor_reservations_journals')
    result = {}
    for fence, journals, replay in rows:
        fence, journals, replay = (pinned_sha(fence), pinned_sha(journals),
                                    pinned_sha(replay))
        require(fence not in result, 'foo_successor_reservations_journals')
        result[fence] = (journals, replay)
    return result


def _joined(authority, journals):
    require(set(authority) == set(journals), 'foo_successor_reservations_join')
    return tuple(HeldReservation(fence, authority[fence], *journals[fence])
                 for fence in sorted(authority))


def bind_foo_successor_reservation_reader(*, project, read_authority,
                                           read_journal_inventory,
                                           read_authenticated_successors,
                                           verify_installer_exclusion):
    """Capture predecessors now and return a post-admission reservation reader.

    ``read_authenticated_successors`` is an independently enrolled owner port.
    It supplies typed normal-operation identities only for newly admitted
    claims; it must not describe the retained predecessor cohort.  The caller
    must bind this adapter while the existing installer exclusion is held,
    before successor admission.  Every returned read repeats all three owner
    observations, keeping any unknown Authority state fail-closed in the
    underlying reader.
    """
    token(project)
    ports = (read_authority, read_journal_inventory,
             read_authenticated_successors, verify_installer_exclusion)
    require(all(callable(port) for port in ports)
            and len({id(port) for port in ports}) == len(ports),
            'foo_successor_reservations_binding')

    def predecessor():
        require(verify_installer_exclusion() is True,
                'foo_successor_reservations_exclusion')
        authority = _authority(read_authority())
        journals = _journals(read_journal_inventory())
        joined = _joined(authority, journals)
        require(_authority(read_authority()) == authority
                and _journals(read_journal_inventory()) == journals
                and verify_installer_exclusion() is True,
                'foo_successor_reservations_changed')
        return authority, journals, joined

    original_authority, original_journals, original = predecessor()

    def read():
        require(verify_installer_exclusion() is True,
                'foo_successor_reservations_exclusion')
        authority = _authority(read_authority())
        journals = _journals(read_journal_inventory())
        _joined(authority, journals)
        require(all(authority.get(fence) == claim
                    for fence, claim in original_authority.items())
                and all(journals.get(fence) == row
                        for fence, row in original_journals.items()),
                'foo_successor_reservations_predecessor_changed')

        rows = read_authenticated_successors()
        require(type(rows) is tuple
                and all(type(row) is SuccessorReservation for row in rows),
                'foo_successor_reservations_authenticated')
        fences = {row.fence_sha256 for row in rows}
        issues = {row.issue_id for row in rows}
        operations = {row.operation_id for row in rows}
        require(len(fences) == len(rows) == len(issues) == len(operations)
                and all(row.project == project for row in rows)
                and not fences.intersection(original_authority),
                'foo_successor_reservations_authenticated')
        extras = set(authority).difference(original_authority)
        require(extras == fences and all(authority[row.fence_sha256] == row.claim_sha256
                                          and journals[row.fence_sha256] ==
                                              (row.journals_sha256, row.replay_fence_sha256)
                                          for row in rows),
                'foo_successor_reservations_successor_mismatch')

        result = tuple(sorted(rows, key=lambda row: row.fence_sha256))
        require(_authority(read_authority()) == authority
                and _journals(read_journal_inventory()) == journals
                and read_authenticated_successors() == rows
                and verify_installer_exclusion() is True,
                'foo_successor_reservations_changed')
        return original, result

    return read
