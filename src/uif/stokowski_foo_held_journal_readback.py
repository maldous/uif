"""Read a complete, enrolled journal and replay-fence inventory without writes."""

import os
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.native_composition import _handoff_directory, _retained_handoff_sha
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_native_original import verify_native_original

_SCHEMA = 'uif.foo-held-journal-enrollment/1'
_LIMIT = 256 * 1024


def _directory(document):
    require(type(document) is dict and set(document) == {'path', 'members'}
            and type(document['path']) is str and type(document['members']) is dict
            and 0 < len(document['members']) <= 32, 'foo_held_journal_directory')
    path = Path(document['path'])
    require(path.is_absolute() and path != Path('/') and '..' not in path.parts
            and str(path) == document['path'], 'foo_held_journal_path')
    for name, expected in document['members'].items():
        require(type(name) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,190}', name),
                'foo_held_journal_member')
        pinned_sha(expected)
    return path, document['members']


def bind_foo_held_native_journal_readback(*, read_retained_admission, **bindings):
    """Native owner port for retained initial placements under installer exclusion."""
    require(callable(read_retained_admission), 'foo_held_native_admission_reader')
    return _bind(read_retained_admission=read_retained_admission, **bindings)


def bind_foo_held_journal_readback(**bindings):
    """Generic file inventory for owners without Native placement semantics."""
    return _bind(read_retained_admission=None, **bindings)


def _bind(*, read_retained_admission, enrollment_path, enrollment_sha256,
          installation_sha256, verify_owner, verify_installer_exclusion):
    """Inventory only each owner's enrolled private per-reservation directories."""
    require(isinstance(enrollment_path, Path) and enrollment_path.is_absolute()
            and all(callable(p) for p in (verify_owner, verify_installer_exclusion)),
            'foo_held_journal_binding')
    expected = pinned_sha(enrollment_sha256)
    installation = pinned_sha(installation_sha256)

    def enrollment():
        row = protected_record(enrollment_path)
        require(type(row) is dict and set(row) == {'schema', 'installation_sha256', 'owner_uid', 'rows'}
                and row['schema'] == _SCHEMA and row['installation_sha256'] == installation
                and type(row['owner_uid']) is int and row['owner_uid'] > 0
                and os.getuid() == os.geteuid() == row['owner_uid']
                and type(row['rows']) is list and 0 < len(row['rows']) <= 32
                and digest(row) == expected, 'foo_held_journal_enrollment')
        return row

    first = enrollment()
    specs, roots = {}, []
    for row in first['rows']:
        require(type(row) is dict and set(row) == {'fence_sha256', 'journal', 'replay'},
                'foo_held_journal_row')
        fence = pinned_sha(row['fence_sha256'])
        require(fence not in specs, 'foo_held_journal_duplicate')
        pair = _directory(row['journal']), _directory(row['replay'])
        if read_retained_admission is None:
            require(all('ordinary-workspace.original' not in names
                        and not any(n.endswith(('.ordinary-start', '.author-only-admission')) for n in names)
                        for _, names in pair), 'foo_held_native_admission_reader')
        specs[fence] = pair
        roots.extend(path for path, _ in pair)
    require(len(set(roots)) == len(roots)
            and all(not a.is_relative_to(b) for a in roots for b in roots if a != b)
            and all(not enrollment_path.is_relative_to(path) for path in roots),
            'foo_held_journal_custody')

    def scan(spec):
        path, members = spec
        with _handoff_directory(path) as fd:
            require(set(os.listdir(fd)) == set(members), 'foo_held_journal_inventory')
            observed = {name: _retained_handoff_sha(fd, name, _LIMIT) for name in sorted(members)}
            require(observed == members and set(os.listdir(fd)) == set(members),
                    'foo_held_journal_changed')
            return digest({'path': str(path), 'members': observed})

    def observe():
        require(verify_owner() is True and verify_installer_exclusion() is True
                and wire(enrollment()) == wire(first), 'foo_held_journal_exclusion')
        def read_pair(key, pair):
            if read_retained_admission is not None:
                verify_native_original(*pair, key, read_retained_admission)
            return key, scan(pair[0]), scan(pair[1])

        result = tuple(read_pair(key, pair) for key, pair in sorted(specs.items()))
        require(verify_owner() is True and verify_installer_exclusion() is True
                and wire(enrollment()) == wire(first), 'foo_held_journal_exclusion')
        return result

    return observe
