"""Post-admission journal inventory with an immutable bootstrap preimage.

This is deliberately separate from the static bootstrap journal witness.  The
latter remains the pre-transfer proof; this reader retains that proof and
allows only owner-authenticated, operation/fence-scoped additions afterwards.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import re
import hashlib
import stat

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require
from .quota_handoff import token
from . import stokowski_foo_bootstrap_inventory as bootstrap


_ROOTS = frozenset(('control-decisions', 'control-writer', 'control-completions',
                    'native', 'native-source', 'publisher', 'admissions',
                    'plans', 'heads', 'stage'))
_WORKSPACE = 'workspace-markers'


@dataclass(frozen=True)
class AuthenticatedSuccessorJournalRoot:
    """An enrolled owner observation of one new operation's journal subtree."""

    project: str
    operation_id: str
    fence_sha256: str
    location: str
    relative_root: str

    def __post_init__(self):
        token(self.project)
        token(self.operation_id)
        pinned_sha(self.fence_sha256)
        require(self.location in _ROOTS | {_WORKSPACE}
                and type(self.relative_root) is str and self.relative_root
                and not self.relative_root.startswith('/'),
                'foo_successor_journal_root')
        parts = Path(self.relative_root).parts
        require(parts and str(Path(self.relative_root)) == self.relative_root
                and all(part not in ('', '.', '..') for part in parts),
                'foo_successor_journal_root')
        if self.location == _WORKSPACE:
            require(len(parts) >= 3 and re.fullmatch(r'UIF-[0-9]+', parts[0])
                    and parts[1:3] == ('.git', 'uif-original-effects'),
                    'foo_successor_journal_marker_root')


def _entry(info, relative, fd):
    common = (str(relative), info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode)
    if stat.S_ISDIR(info.st_mode):
        return ('dir', *common)
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and info.st_size <= 512 * 1024**2, 'foo_successor_journal_member')
    with bootstrap.os.fdopen(bootstrap.os.dup(fd), 'rb') as stream:
        content = hashlib.file_digest(stream, 'sha256').hexdigest()
    return ('file', *common, info.st_nlink, info.st_size, info.st_ctime_ns,
            info.st_mtime_ns, content)


def _declared_tree(path):
    # Heads, policy documents, Publisher pairs and admissions are individual
    # immutable files. Never include their unrelated siblings in a new claim.
    if stat.S_ISDIR(path.lstat().st_mode):
        return _tree(path)
    with bootstrap._root(path.parent) as (parent, _):
        with bootstrap._member(parent, path.name, False) as (fd, info):
            return (_entry(info, Path('.'), fd),)


def _tree(path):
    require(path.is_absolute() and path != Path('/') and path.is_dir(),
            'foo_successor_journal_path')
    entries = []
    def visit(fd, info, relative):
        entries.append(_entry(info, relative, fd))
        if stat.S_ISDIR(info.st_mode):
            for name in sorted(bootstrap.os.listdir(fd)):
                child = bootstrap.os.stat(name, dir_fd=fd, follow_symlinks=False)
                directory = stat.S_ISDIR(child.st_mode)
                with bootstrap._member(fd, name, directory) as (child_fd, child_info):
                    visit(child_fd, child_info, relative / name)
    with bootstrap._root(path) as (fd, info):
        visit(fd, info, Path('.'))
    return tuple(entries)


def snapshot_bootstrap_inventory(*, roots, workspace_root):
    """Capture all original journal files and every bootstrap marker form.

    Root trees retain unknown files.  The workspace side mirrors bootstrap
    inventory's UIF workspace / ``.git/uif-original-effects`` marker layout,
    including marker files whose fence is unmatched or undecodable.
    """
    require(type(roots) is dict and set(roots) == _ROOTS
            and isinstance(workspace_root, Path) and workspace_root.is_absolute(),
            'foo_successor_journal_scope')
    try:
        captured = {name: _tree(path) for name, path in roots.items()}
        markers = {}
        with bootstrap._root(workspace_root) as (root_fd, _):
            for name in sorted(bootstrap.os.listdir(root_fd)):
                require(re.fullmatch(r'UIF-[0-9]+', name), 'foo_successor_journal_workspace')
                with bootstrap._member(root_fd, name, True) as (workspace_fd, _):
                    if '.git' not in bootstrap.os.listdir(workspace_fd):
                        markers[name] = 'no-git-directory'
                        continue
                    with bootstrap._member(workspace_fd, '.git', True) as (git_fd, _):
                        if 'uif-original-effects' not in bootstrap.os.listdir(git_fd):
                            markers[name] = 'no-marker-directory'
                            continue
                        with bootstrap._member(git_fd, 'uif-original-effects', True) as (marker_fd, marker):
                            # The descriptor is intentionally re-opened through
                            # _member; no pathname or .git symlink is trusted.
                            entries = []
                            def visit(fd, info, relative):
                                entries.append(_entry(info, relative, fd))
                                if stat.S_ISDIR(info.st_mode):
                                    for leaf in sorted(bootstrap.os.listdir(fd)):
                                        child = bootstrap.os.stat(leaf, dir_fd=fd, follow_symlinks=False)
                                        with bootstrap._member(fd, leaf, stat.S_ISDIR(child.st_mode)) as (child_fd, child_info):
                                            visit(child_fd, child_info, relative / leaf)
                            visit(marker_fd, marker, Path('.'))
                            markers[name] = tuple(entries)
        return dict(roots=captured, markers=markers)
    except OSError as exc:
        raise Hold('foo_successor_journal_unavailable') from exc


def bind_foo_successor_journal_inventory(*, project, roots, workspace_root,
                                          read_original_inventory,
                                          read_authenticated_roots,
                                          verify_installer_exclusion, read_pending=None,
                                          read_baseline=None, read_closed=None):
    """Return full original-plus-successor journal rows under exclusion."""
    token(project)
    require(all(callable(port) for port in (read_original_inventory,
                                             read_authenticated_roots,
                                             verify_installer_exclusion)),
            'foo_successor_journal_binding')
    require(project == 'UIF' and verify_installer_exclusion() is True, 'foo_successor_journal_exclusion')
    roots = dict(roots)
    require((read_baseline is None and read_closed is None)
            or (callable(read_baseline) and callable(read_closed)), 'foo_successor_journal_baseline')
    if read_baseline is None:
        original_files = snapshot_bootstrap_inventory(roots=roots, workspace_root=workspace_root)
    else:
        from .stokowski_foo_successor_baseline import SuccessorBaseline
        baseline = read_baseline()
        require(type(baseline) is SuccessorBaseline and baseline.roots == roots
                and baseline.workspace_root == workspace_root, 'foo_successor_journal_baseline')
        original_files = baseline.snapshot()
    original_rows = read_original_inventory()
    require(type(original_rows) is tuple and original_rows
            and all(type(row) is tuple and len(row) == 3 for row in original_rows),
            'foo_successor_journal_original')
    original_fences = {pinned_sha(row[0]) for row in original_rows}
    require(len(original_fences) == len(original_rows)
            and (read_baseline() == baseline if read_baseline is not None else
                 snapshot_bootstrap_inventory(roots=roots, workspace_root=workspace_root) == original_files)
            and verify_installer_exclusion() is True, 'foo_successor_journal_original')

    # Keep exact file identities across the transition to a claimed operation.
    # The reader lives in the single surviving installer. No pending file is
    # assigned a made-up fence or added to Authority's reservation count.
    from threading import RLock
    lock = RLock()
    retained = set()
    archived = {}
    require(read_pending is None or callable(read_pending), 'foo_successor_journal_pending')

    def pending_files(rows, current, allowed, operations):
        from .stokowski_foo_successor_pending import PendingFiles
        from .stokowski_foo_successor_plans import SuccessorPlan
        require(type(rows) is tuple and all(type(r) is PendingFiles and type(r.plan) is SuccessorPlan for r in rows)
                and len(rows) == len({r.plan.operation_id for r in rows}) == len({r.plan.issue_id for r in rows})
                and not set(operations.values()).intersection(r.plan.operation_id for r in rows),
                'foo_successor_journal_pending')
        entries, workspaces = set(), set()
        for row in rows:
            require(row.files[:len(row.plan.files)] == row.plan.files and row.plan.files,
                    'foo_successor_journal_pending')
            if row.workspace is not None:
                require(row.workspace == row.plan.approved_plan.checkout.plan.issue_identifier
                        and row.workspace not in workspaces, 'foo_successor_journal_pending')
                workspaces.add(row.workspace)
            for name, path, pin in row.files:
                relative = Path(path)
                require(name in ('plans','heads','stage','native','publisher','admissions','control-decisions')
                        and relative.parts and str(relative) == path and not relative.is_absolute()
                        and '..' not in relative.parts
                        and len(relative.parts) == (2 if name in ('native','control-decisions') else 1)
                        and not any(relative.is_relative_to(other) or other.is_relative_to(relative)
                                    for other in allowed[name]), 'foo_successor_journal_pending')
                files = current['roots'][name]
                match = [e for e in files if e[:2] == ('file',path)]
                require(len(match) == 1 and match[0][-1] == pinned_sha(pin)
                        and (name,match[0]) not in entries, 'foo_successor_journal_pending')
                entries.add((name,match[0]))
                if len(relative.parts) == 2:
                    parent = [e for e in files if e[:2] == ('dir',str(relative.parent))]
                    require(len(parent) == 1, 'foo_successor_journal_pending')
                    entries.add((name,parent[0]))
        return entries,workspaces

    def sample():
        require(verify_installer_exclusion() is True, 'foo_successor_journal_exclusion')
        current = snapshot_bootstrap_inventory(roots=roots, workspace_root=workspace_root)
        from .stokowski_foo_held_authority_readback import ClosedAuthorityClaim
        additions = read_authenticated_roots()
        closed = () if read_closed is None else read_closed()
        require(type(closed) is tuple and all(type(c) is ClosedAuthorityClaim and c.project == project
                and type(members) is tuple and members and all(
                    type(r) is AuthenticatedSuccessorJournalRoot and r.fence_sha256 == c.fence_sha256
                    and r.operation_id == c.operation_id and r.project == project for r in members)
                for c, members in closed), 'foo_successor_journal_closed')
        finished = {c.fence_sha256:c for c, _ in closed}
        require(len(finished) == len(closed) and set(archived) <= set(finished),
                'foo_successor_journal_closed_changed')
        require(type(additions) is tuple
                and all(type(row) is AuthenticatedSuccessorJournalRoot for row in additions)
                and all(row.project == project for row in additions),
                'foo_successor_journal_authenticated')
        require(all(row.fence_sha256 not in finished for row in additions),
                'foo_successor_journal_closed_overlap')
        combined = additions + tuple(root for _, members in closed for root in members)
        keys = {(row.fence_sha256, row.operation_id, row.location, row.relative_root) for row in combined}
        operations = {row.fence_sha256: row.operation_id for row in combined}
        require(len(keys) == len(combined)
                and all(operations[row.fence_sha256] == row.operation_id for row in combined)
                and not {row.fence_sha256 for row in combined}.intersection(original_fences),
                'foo_successor_journal_authenticated')
        allowed = {name: [] for name in _ROOTS}
        allowed[_WORKSPACE] = []
        for row in combined:
            location = Path(row.relative_root)
            require(not any(location.is_relative_to(other) or other.is_relative_to(location)
                            for other in allowed[row.location]), 'foo_successor_journal_overlap')
            allowed[row.location].append(location)
        pending = () if read_pending is None else read_pending()
        present, unclaimed = pending_files(pending,current,allowed,operations)
        require(all(item in current['roots'][name] for name,item in retained),
                'foo_successor_journal_pending_changed')
        for name in _ROOTS:
            before, after = original_files['roots'][name], current['roots'][name]
            before, after = set(before), set(after)
            require(before <= after, 'foo_successor_journal_original_changed')
            prefix = tuple(allowed[name])
            require(all((name,item) in present or any(Path(item[1]).is_relative_to(root)
                        or item[0] == 'dir' and root.is_relative_to(Path(item[1])) for root in prefix)
                        for item in after if item not in before),
                    'foo_successor_journal_unclassified')
        for name, before in original_files['markers'].items():
            require(name in current['markers'] and (type(before) is str and current['markers'][name] == before
                    or type(before) is tuple and type(current['markers'][name]) is tuple
                        and all(item in current['markers'][name] for item in before)),
                    'foo_successor_journal_original_changed')
        for name, after in current['markers'].items():
            before = original_files['markers'].get(name)
            if type(after) is str:
                require(after == before or (before is None and name in unclaimed
                        and after == 'no-marker-directory'), 'foo_successor_journal_unclassified')
                continue
            if before is None:
                require(any(root.parts[0] == name for root in allowed[_WORKSPACE]),
                        'foo_successor_journal_unclassified')
                before = ()
            marker_roots = tuple(Path(*root.parts[3:]) for root in allowed[_WORKSPACE]
                                 if root.parts[0] == name)
            require(all(any(Path(item[1]).is_relative_to(root)
                        or item[0] == 'dir' and root.is_relative_to(Path(item[1])) for root in marker_roots)
                        for item in after if item not in before),
                    'foo_successor_journal_unclassified')
        rows = list(original_rows)
        confirmed = {}
        for fence in sorted({row.fence_sha256 for row in combined}):
            group = tuple(row for row in combined if row.fence_sha256 == fence)
            root_rows = []
            for root in group:
                source = workspace_root if root.location == _WORKSPACE else roots[root.location]
                target = source / root.relative_root
                tree = _declared_tree(target)
                if fence in finished:
                    require(len(tree) == 1 and tree[0][0] == 'file', 'foo_successor_journal_closed_directory')
                root_rows.append((root.location, root.relative_root, tree))
            operation = group[0].operation_id
            journal = digest(dict(schema='uif.foo-successor-journal/1', project=project,
                operation_id=operation, fence_sha256=fence, roots=sorted(root_rows)))
            replay = digest(dict(schema='uif.foo-successor-replay/1', fence_sha256=fence,
                operation_id=operation, journal_sha256=journal))
            if fence in finished:
                confirmed[fence] = (finished[fence], journal, replay)
                require(fence not in archived or archived[fence] == confirmed[fence],
                        'foo_successor_journal_closed_changed')
            else:
                rows.append((fence, journal, replay))
        require(len({row[0] for row in rows}) == len(rows)
                and read_authenticated_roots() == additions
                and (read_baseline is None or (read_closed() == closed and read_baseline() == baseline))
                and (read_pending is None or read_pending() == pending)
                and snapshot_bootstrap_inventory(roots=roots, workspace_root=workspace_root) == current
                and verify_installer_exclusion() is True, 'foo_successor_journal_changed')
        archived.update(confirmed)
        retained.update(present)
        return tuple(sorted(rows))

    def read():
        with lock:
            return sample()
    return read
