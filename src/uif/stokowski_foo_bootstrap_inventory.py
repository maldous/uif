"""Read-only inventory of enrolled Foo installer stores and workspace markers.

A missing workspace or an unmatched fence is retained in the measurement. It
never confirms completion, absence of writes, or permission to reissue work.
"""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require
from .stokowski_cloudflare.remote_authority import protected_record

_ROOTS = {'control-decisions', 'control-writer', 'control-completions', 'native', 'native-source',
          'publisher', 'admissions', 'plans', 'heads', 'stage'}
_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode, info.st_nlink,
            info.st_size, info.st_ctime_ns, info.st_mtime_ns)


@contextmanager
def _member(parent, name, directory):
    original = os.stat(name, dir_fd=parent, follow_symlinks=False)
    require(stat.S_ISDIR(original.st_mode) if directory else
            stat.S_ISREG(original.st_mode) and original.st_nlink == 1
            and original.st_size <= 512 * 1024**2, 'foo_bootstrap_inventory_member')
    fd = os.open(name, _FLAGS | (os.O_DIRECTORY if directory else 0), dir_fd=parent)
    try:
        require(_identity(original) == _identity(os.fstat(fd)), 'foo_bootstrap_inventory_changed')
        yield fd, original
        require(_identity(original) == _identity(os.fstat(fd))
                == _identity(os.stat(name, dir_fd=parent, follow_symlinks=False)),
                'foo_bootstrap_inventory_changed')
    finally:
        os.close(fd)


@contextmanager
def _root(path):
    fd = os.open('/', _FLAGS | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, _FLAGS | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        before = os.fstat(fd)
        yield fd, before
        require(_identity(before) == _identity(os.fstat(fd))
                == _identity(path.lstat()) and path.resolve(strict=True) == path,
                'foo_bootstrap_inventory_changed')
    finally:
        os.close(fd)


def _tree(path):
    members = []
    total = 0

    def visit(fd, info, relative):
        nonlocal total
        require(len(members) < 100000 and len(relative.parts) <= 32, 'foo_bootstrap_inventory_limit')
        if stat.S_ISDIR(info.st_mode):
            pin = 'dir'
        else:
            total += info.st_size
            require(total <= 4 * 1024**3, 'foo_bootstrap_inventory_limit')
            with os.fdopen(os.dup(fd), 'rb') as stream:
                pin = hashlib.file_digest(stream, 'sha256').hexdigest()
        members.append((str(relative), info.st_uid, info.st_mode, info.st_dev,
                        info.st_ino, info.st_ctime_ns, pin))
        if pin == 'dir':
            for child in sorted(os.listdir(fd)):
                folder = stat.S_ISDIR(os.stat(child, dir_fd=fd, follow_symlinks=False).st_mode)
                with _member(fd, child, folder) as (child_fd, child_info):
                    visit(child_fd, child_info, relative / child)

    with _root(path) as (fd, info):
        visit(fd, info, Path('.'))
    return len(members), total, digest(members)


def _markers(path, fences):
    locations = {}
    records = {}
    with _root(path) as (root, _):
        names = sorted(os.listdir(root))
        require(0 < len(names) <= 4096, 'foo_bootstrap_workspace_count')
        for name in names:
            require(re.fullmatch(r'UIF-[0-9]+', name), 'foo_bootstrap_workspace_name')
            with _member(root, name, True) as (workspace, _):
                if '.git' not in os.listdir(workspace):
                    records[name] = 'no-git-directory'
                    continue
                with _member(workspace, '.git', True) as (git, _):
                    if 'uif-original-effects' not in os.listdir(git):
                        records[name] = 'no-marker-directory'
                        continue
                    with _member(git, 'uif-original-effects', True) as (directory, info):
                        items = {}
                        markers = sorted(os.listdir(directory))
                        require(len(markers) <= 4096, 'foo_bootstrap_marker_count')
                        for leaf in markers:
                            with _member(directory, leaf, False) as (fd, current):
                                require(current.st_size <= 16 * 1024**2, 'foo_bootstrap_marker_size')
                                with os.fdopen(os.dup(fd), 'rb') as stream:
                                    raw = stream.read(current.st_size + 1)
                                require(len(raw) == current.st_size, 'foo_bootstrap_marker_changed')
                                record = decode(raw, limit=16 * 1024**2)
                                items[leaf] = (_identity(current), hashlib.sha256(raw).hexdigest())
                                value = record.get('fence')
                                key = digest(value) if type(value) is dict else value
                                if type(key) is str and key in fences:
                                    require(locations.setdefault(key, name) == name,
                                            'foo_bootstrap_marker_duplicate')
                        records[name] = digest((_identity(info), items))
    inventory = digest(records)
    return tuple((fence, digest(dict(inventory_sha256=inventory,
                                     match=locations.get(fence), fence_sha256=fence)))
                 for fence in fences)


def measure_inventory(roots, workspace_root, fences):
    """Use only the protected root set and the separately read Authority roster."""
    require(type(roots) is dict and set(roots) == _ROOTS and type(fences) is tuple
            and fences and tuple(sorted(set(fences))) == fences, 'foo_bootstrap_inventory_scope')
    for fence in fences:
        pinned_sha(fence)
    paths = [*roots.values(), workspace_root]
    require(all(isinstance(p, Path) and p.is_absolute() and p != Path('/') and '..' not in p.parts
                for p in paths) and len(set(paths)) == len(paths)
            and not any(a.is_relative_to(b) for a in paths for b in paths if a != b),
            'foo_bootstrap_inventory_paths')
    journals = digest({name: _tree(path) for name, path in roots.items()})
    return journals, _markers(workspace_root, fences)


def bind_bootstrap_inventory(*, path, pin, installation_sha256, operation_sha256,
                             read_authority, verify_installer_exclusion):
    def check():
        require(os.getresuid() == (0, 0, 0) and verify_installer_exclusion() is True,
                'foo_bootstrap_inventory_exclusion')
        row = protected_record(path)
        require(digest(row) == pinned_sha(pin) and set(row) == {
                'schema', 'installation_sha256', 'operation_sha256', 'roots', 'workspace_root'}
                and row['schema'] == 'uif.foo-bootstrap-inventory/1'
                and row['installation_sha256'] == pinned_sha(installation_sha256)
                and row['operation_sha256'] == pinned_sha(operation_sha256),
                'foo_bootstrap_inventory_enrollment')
        return row

    original = check()

    def observe():
        require(check() == original, 'foo_bootstrap_inventory_changed')
        claims = read_authority()
        measured = measure_inventory({k: Path(p) for k, p in original['roots'].items()},
                                     Path(original['workspace_root']), tuple(f for f, _ in claims))
        require(check() == original and read_authority() == claims, 'foo_bootstrap_inventory_changed')
        return measured
    return observe


def bootstrap_reservation_ports(*, enrollment_path, enrollment_sha256, installation_sha256,
                                operation_sha256, verify_installer_exclusion):
    """Bind the existing installer join to Authority and the direct local witness.

    No caller-supplied observation, path set or per-fence override is accepted.
    The protected enrollment fixes all four input documents and their hashes.
    """
    from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
    from .stokowski_foo_bootstrap_journal import bind_bootstrap_journal_owner
    from .stokowski_foo_held_authority_readback import bind_foo_held_authority_readback

    def check():
        require(os.getresuid() == (0, 0, 0) and verify_installer_exclusion() is True,
                'foo_bootstrap_port_exclusion')
        doc = protected_record(enrollment_path)
        require(digest(doc) == pinned_sha(enrollment_sha256)
                and set(doc) == {'schema', 'installation_sha256', 'operation_sha256',
                                 'authority', 'inventory', 'journal', 'custody'}
                and doc['schema'] == 'uif.foo-bootstrap-reservations/1'
                and doc['installation_sha256'] == pinned_sha(installation_sha256)
                and doc['operation_sha256'] == pinned_sha(operation_sha256),
                'foo_bootstrap_port_scope')
        return doc

    original = check()
    paths = {Path(enrollment_path)}

    def ref(key):
        reference = original[key]
        require(type(reference) is dict and set(reference) == {'path', 'sha256'}
                and type(reference['path']) is str, 'foo_bootstrap_port_ref')
        path = Path(reference['path'])
        require(path.parent == Path(enrollment_path).parent and path.is_absolute()
                and path not in paths and '..' not in path.parts and str(path) == reference['path'],
                'foo_bootstrap_port_path')
        paths.add(path)
        return path, pinned_sha(reference['sha256'])

    authority, inventory, journal, custody = (ref(k) for k in ('authority', 'inventory', 'journal', 'custody'))

    def exclusion():
        return check() == original

    def observe_authority(unit):
        return bind_control_systemd_identity(unit)()

    shared = dict(installation_sha256=installation_sha256, verify_installer_exclusion=exclusion)
    read = bind_foo_held_authority_readback(enrollment_path=authority[0],
        enrollment_sha256=authority[1], observe_authority=observe_authority, **shared)
    local = dict(**shared, operation_sha256=operation_sha256, read_authority=read)
    measure = bind_bootstrap_inventory(path=inventory[0], pin=inventory[1], **local)
    witness = bind_bootstrap_journal_owner(enrollment_path=journal[0], enrollment_sha256=journal[1],
        read_direct_inventory=measure, **local)
    return dict(authority_path=authority[0], authority_sha256=authority[1],
        observe_authority=observe_authority, journal_owners_path=custody[0],
        journal_owners_sha256=custody[1], owner_readers=(witness,))
