"""Offline source-author candidate staging; never dispatch or publish."""

from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
import re
import subprocess

from ..effect_authority import ClaimFence, pinned_sha
from ..handoff_store import Hold, require, wire
from .native_composition import _clean_git_environment, observe_clean_assignment_workspace

_PATCH_LIMIT = 32_000  # Existing independent-review evidence envelope.
_MAX_PATHS = 64
_PATH = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*')
_OBJECT = re.compile(rb'[a-f0-9]{40}')


@dataclass(frozen=True)
class StagedSourceCandidate:
    candidate_tree: str
    index_path: Path
    index_sha256: str
    approval_sha256: str


def source_patch_approval(*, fence, issue_id, scope_sha256, checkout, paths, patch):
    """Exact bytes for a separately authenticated owner approval, not a grant."""
    require(type(fence) is ClaimFence and fence.scope.key.issue_id == issue_id,
            'authority_code_author_fence')
    pinned_sha(scope_sha256)
    require(type(paths) is tuple and 0 < len(paths) <= _MAX_PATHS
            and all(type(path) is str and len(path) <= 240 and _PATH.fullmatch(path)
                    and all(part.lower() not in {'git', 'stokowski', 'private', 'secrets', 'credentials'}
                            for part in path.split('/')) for path in paths)
            and paths == tuple(sorted(set(paths))), 'authority_code_author_paths')
    require(type(patch) is bytes and 0 < len(patch) <= _PATCH_LIMIT
            and patch.startswith(b'diff --git ') and patch.endswith(b'\n')
            and b'\x00' not in patch and b'\r' not in patch,
            'authority_code_author_patch')
    try:
        patch.decode('utf-8')
    except UnicodeDecodeError:
        raise Hold('authority_code_author_patch') from None
    return wire({'schema': 'uif.source-patch-approval/1', 'mode': 'code-author',
                 'fence': asdict(fence), 'scope_sha256': scope_sha256, 'issue_id': issue_id,
                 'checkout': checkout, 'paths': paths, 'patch_sha256': sha256(patch).hexdigest()})


def stage_source_patch(*, mode, workspace, expected_checkout, fence, issue_id,
                       scope_sha256, paths, patch, verify_owner_approval):
    """Stage regular modifications in an isolated index under exclusive custody.

    The trusted caller owns a quiescent disposable checkout, has no model
    in it, and must revalidate the live claim and protected approval in
    verify_owner_approval. Neither the model nor its output supplies it.
    """
    require(mode == 'code-author', 'authority_code_author_not_enabled')
    expected_keys = {'path', 'device', 'inode', 'git_config_sha256', 'prepared_tree_sha256'}
    require(type(expected_checkout) is dict and set(expected_checkout) == expected_keys
            and isinstance(workspace, Path) and str(workspace) == expected_checkout['path'],
            'authority_code_author_checkout')
    approved = source_patch_approval(fence=fence, issue_id=issue_id, scope_sha256=scope_sha256,
                                     checkout=expected_checkout, paths=paths, patch=patch)
    require(verify_owner_approval(approved) is True, 'authority_code_author_approval')

    def observe():
        return observe_clean_assignment_workspace(workspace, fence.source,
                                                   expected_checkout['git_config_sha256'])

    require(observe() == expected_checkout, 'authority_code_author_checkout_changed')

    def git(*args, index=None, data=None):
        env = _clean_git_environment()
        if index is not None:
            env['GIT_INDEX_FILE'] = str(index)
        try:
            return subprocess.run(['git', '--no-optional-locks', '-c', 'core.hooksPath=/dev/null',
                                   '-c', 'core.fsmonitor=false', '-C', str(workspace), *args],
                                  input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  check=True, timeout=10, env=env).stdout
        except (OSError, subprocess.SubprocessError):
            raise Hold('authority_code_author_patch_unapplied') from None

    encoded = {path.encode('ascii') for path in paths}
    stats = git('apply', '--numstat', '-z', '-', data=patch).split(b'\0')
    names = set()
    for row in stats[:-1]:
        cols = row.split(b'\t', 2)
        require(len(cols) == 3 and cols[0].isdigit() and cols[1].isdigit()
                and cols[2] in encoded and cols[2] not in names,
                'authority_code_author_patch_scope')
        names.add(cols[2])
    require(stats[-1] == b'' and names == encoded, 'authority_code_author_patch_scope')

    # A new private index stages the patch; never change HEAD, the worktree
    # or its ordinary index. Rejection discards the private index.
    approval_sha256 = sha256(approved).hexdigest()
    directory = workspace / '.git' / ('uif-patch-candidate-' + approval_sha256)
    try:
        directory.mkdir(mode=0o700)
    except FileExistsError:
        raise Hold('authority_code_author_candidate_already_retained') from None
    index = directory / 'index'
    keep = False
    try:
        git('read-tree', fence.source.head, index=index)
        git('apply', '--check', '--cached', '-', index=index, data=patch)
        git('apply', '--cached', '-', index=index, data=patch)
        changes = git('diff', '--cached', '--raw', '-z', '--no-abbrev', '--no-renames',
                      '--no-ext-diff', '--no-textconv', fence.source.head, index=index).split(b'\0')
        require(len(changes) == 2 * len(encoded) + 1 and changes[-1] == b'',
                'authority_code_author_patch_scope')
        verified = set()
        for meta, name in zip(changes[0:-1:2], changes[1:-1:2]):
            fields = meta.split(b' ')
            require(name in encoded and name not in verified and len(fields) == 5
                    and fields[0] in {b':100644', b':100755'}
                    and fields[0][1:] == fields[1] and fields[4] == b'M',
                    'authority_code_author_non_regular_or_mode_change')
            verified.add(name)
        tree = git('write-tree', index=index).strip()
        require(bool(_OBJECT.fullmatch(tree)) and tree.decode() != fence.source.tree,
                'authority_code_author_candidate_tree')
        require(observe() == expected_checkout and verify_owner_approval(approved) is True,
                'authority_code_author_checkout_or_approval_changed')
        evidence = StagedSourceCandidate(tree.decode(), index, sha256(index.read_bytes()).hexdigest(),
                                         approval_sha256)
        keep = True
        return evidence
    finally:
        if not keep:
            index.unlink(missing_ok=True)
            directory.rmdir()
