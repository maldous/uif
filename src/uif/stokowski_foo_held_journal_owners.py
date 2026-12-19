"""Join independent owner inventories for held-cutover custody.

The live native, Control, reviewer, publisher and Authority stores do not
share a directory shape or UID.  This adapter joins their already-enrolled
read-only ports without accepting paths, filenames or owner identities from a
cutover caller.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.remote_authority import protected_record


_SCHEMA = 'uif.foo-held-journal-owners/1'
_ROLE = re.compile(r'[a-z][a-z0-9_-]{0,63}')


@dataclass(frozen=True)
class HeldJournalOwnerRow:
    """A role-local opaque digest pair for one exact Authority fence."""

    fence_sha256: str
    journals_sha256: str
    replay_fence_sha256: str

    def __post_init__(self):
        pinned_sha(self.fence_sha256)
        pinned_sha(self.journals_sha256)
        pinned_sha(self.replay_fence_sha256)


@dataclass(frozen=True)
class HeldJournalOwnerObservation:
    """An enrolled owner's self-attested identity and immutable inventory."""

    role: str
    owner_sha256: str
    enrollment_sha256: str
    rows: tuple[HeldJournalOwnerRow, ...]

    def __post_init__(self):
        require(type(self.role) is str and _ROLE.fullmatch(self.role)
                and type(self.rows) is tuple
                and all(type(row) is HeldJournalOwnerRow for row in self.rows),
                'foo_held_journal_owners_observation')
        pinned_sha(self.owner_sha256)
        pinned_sha(self.enrollment_sha256)


def bind_foo_held_journal_owners(*, custody_path, custody_sha256,
                                 installation_sha256, read_authority,
                                 owner_readers, verify_installer_exclusion):
    """Return a stable all-role inventory joined to the Authority fences.

    Each owner reader is an authenticated, owner-local callback returning a
    :class:`HeldJournalOwnerObservation`.  The protected custody document pins
    each role's owner and enrollment identity.  It deliberately carries no
    paths, copied journals, or generic role-to-directory rules.
    """
    require(isinstance(custody_path, Path) and custody_path.is_absolute()
            and callable(read_authority) and callable(verify_installer_exclusion)
            and type(owner_readers) is tuple and owner_readers
            and all(callable(reader) for reader in owner_readers)
            and len({id(reader) for reader in owner_readers}) == len(owner_readers),
            'foo_held_journal_owners_binding')
    expected_digest = pinned_sha(custody_sha256)
    installation = pinned_sha(installation_sha256)

    def custody():
        row = protected_record(custody_path)
        require(type(row) is dict and set(row) == {
                    'schema', 'installation_sha256', 'owners', 'fences'}
                and row['schema'] == _SCHEMA
                and row['installation_sha256'] == installation
                and digest(row) == expected_digest and type(row['fences']) is list
                and row['fences'] and type(row['owners']) is list and row['owners'],
                'foo_held_journal_owners_custody')
        owners = {}
        for item in row['owners']:
            require(type(item) is dict and set(item) == {
                        'role', 'owner_sha256', 'enrollment_sha256'}
                    and type(item['role']) is str and _ROLE.fullmatch(item['role']),
                    'foo_held_journal_owners_custody')
            role = item['role']
            require(role not in owners, 'foo_held_journal_owners_custody')
            identity = (pinned_sha(item['owner_sha256']), pinned_sha(item['enrollment_sha256']))
            require(identity not in owners.values(), 'foo_held_journal_owners_custody')
            owners[role] = identity
        expected = {}
        for item in row['fences']:
            require(type(item) is dict and set(item) == {'fence_sha256', 'roles'}
                    and type(item['roles']) is list and item['roles'],
                    'foo_held_journal_owners_custody')
            fence = pinned_sha(item['fence_sha256'])
            roles = tuple(sorted(item['roles']))
            require(fence not in expected and len(roles) == len(set(roles)
                    ) and all(type(role) is str and _ROLE.fullmatch(role) for role in roles),
                    'foo_held_journal_owners_custody')
            expected[fence] = roles
        require(set(owners) == {role for roles in expected.values() for role in roles},
                'foo_held_journal_owners_roles')
        return expected, owners, row

    expected, enrolled_owners, original = custody()

    def inventory(reader):
        observation = reader()
        require(type(observation) is HeldJournalOwnerObservation
                and observation.role in enrolled_owners
                and (observation.owner_sha256, observation.enrollment_sha256)
                    == enrolled_owners[observation.role],
                'foo_held_journal_owners_identity')
        result = {}
        for row in observation.rows:
            require(row.fence_sha256 not in result
                    and observation.role in expected.get(row.fence_sha256, ()),
                    'foo_held_journal_owners_row')
            result[row.fence_sha256] = row
        return observation.role, result

    def observe():
        require(verify_installer_exclusion() is True and wire(custody()[2]) == wire(original),
                'foo_held_journal_owners_exclusion')
        first = dict(inventory(reader) for reader in owner_readers)
        require(len(first) == len(owner_readers) and set(first) == set(enrolled_owners),
                'foo_held_journal_owners_identity')
        for fence, roles in expected.items():
            require(set(first) >= set(roles) and all(fence in first[role] for role in roles),
                    'foo_held_journal_owners_incomplete')
        # Require exact repeated owner observations while the existing installer
        # exclusion is held.  A fence cannot move between roles mid-read.
        require(dict(inventory(reader) for reader in owner_readers) == first
                and verify_installer_exclusion() is True and wire(custody()[2]) == wire(original),
                'foo_held_journal_owners_changed')
        authority = read_authority()
        require(type(authority) is tuple and bool(authority)
                and all(type(row) is tuple and len(row) == 2 for row in authority),
                'foo_held_journal_owners_authority')
        fences = tuple(row[0] for row in authority)
        require(len(fences) == len(set(fences)) and set(fences) == set(expected),
                'foo_held_journal_owners_authority')
        result = []
        for fence in fences:
            rows = tuple((role, first[role][fence]) for role in expected[fence])
            journals = digest([(role, row.journals_sha256) for role, row in rows])
            replay = digest([(role, row.replay_fence_sha256) for role, row in rows])
            result.append((fence, journals, replay))
        require(read_authority() == authority and verify_installer_exclusion() is True
                and wire(custody()[2]) == wire(original), 'foo_held_journal_owners_changed')
        return tuple(result)

    return observe
