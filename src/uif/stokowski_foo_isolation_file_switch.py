"""Protected file-placement port for the reviewed Foo isolation transaction.

Manager control and durable transaction records live in the caller.  This port
only moves the reviewed file images.  It never selects a release, reloads
systemd, creates a target root, or discovers extra targets.
"""
from dataclasses import dataclass
import errno
import os
from pathlib import Path
import secrets
import stat

from .effect_authority import pinned_sha
from .handoff_store import decode, require
from .stokowski_foo_isolation_artifacts import (
    DIRECTIONS, _acl, _metadata, _path, _read, validate_unchanged_anchors,
)


def _semantic(image):
    if image is None:
        return None
    return dict(sha256=image['artifact']['sha256'], custody=image['custody'])


def _inside(target, roots):
    target = _path(str(target))
    require(any(target != root and root in target.parents for root in roots),
            'foo_isolation_switch_target_root')
    return target


def _target_parent(target):
    """Open an existing protected parent without resolving a symlink."""
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        for component in target.parts[1:-1]:
            next_fd = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                              | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = next_fd
            row = os.fstat(fd)
            require(stat.S_ISDIR(row.st_mode) and row.st_uid == 0 and not row.st_mode & 0o022,
                    'foo_isolation_switch_parent')
        return fd
    except BaseException:
        os.close(fd)
        raise


def _absent(target):
    fd = _target_parent(target)
    try:
        try:
            os.stat(target.name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        require(False, 'foo_isolation_switch_expected_absence')
    finally:
        os.close(fd)


def _write(target, raw, custody):
    """Create one root-owned immutable replacement, then rename it atomically."""
    fd = _target_parent(target)
    name = '.uif-isolation-' + secrets.token_hex(16)
    try:
        output = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=fd)
        try:
            with os.fdopen(output, 'wb', closefd=False) as stream:
                stream.write(raw)
                stream.flush()
            os.fchown(output, custody['uid'], custody['gid'])
            os.fchmod(output, custody['mode'])
            try:
                os.removexattr(output, 'system.posix_acl_access')
            except OSError as error:
                if error.errno not in (errno.ENODATA, errno.ENOTSUP):
                    raise
            if custody['acl'] is not None:
                os.setxattr(output, 'system.posix_acl_access', bytes.fromhex(custody['acl']))
            os.fsync(output)
        finally:
            os.close(output)
        os.replace(name, target.name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    except BaseException:
        try:
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            pass
        raise
    finally:
        os.close(fd)


def _remove(target):
    fd = _target_parent(target)
    try:
        os.unlink(target.name, dir_fd=fd)
        os.fsync(fd)
    finally:
        os.close(fd)


def _manifest(path, pin):
    doc = decode(_read(path, pin), limit=16 * 1024 * 1024)
    require(doc.get('schema') == 'uif.foo-isolation-coupled-artifacts/1'
            and type(doc.get('members')) is dict and type(doc.get('directions')) is dict
            and set(doc['directions']) == set(DIRECTIONS), 'foo_isolation_switch_manifest')
    return doc


@dataclass(frozen=True)
class FileSwitch:
    """A bound file port. ``verify_files`` has no write or callback effects."""
    _manifest_path: Path
    _manifest_sha256: str
    _entry_sha256: str
    _roots: tuple[Path, ...]
    _artifact_roots: tuple[Path, ...]
    _verify_review: object
    _verify_exclusion: object
    _verify_stopped: object

    def _images(self, direction):
        require(direction in ('forward', 'rollback'), 'foo_isolation_switch_direction')
        doc = _manifest(self._manifest_path, self._manifest_sha256)
        anchors = validate_unchanged_anchors(doc['members'], doc['directions'],
            doc.get('unchanged_anchors', {}))
        source, selected = ('predecessor', 'forward') if direction == 'forward' else ('forward', 'inverse')
        rows = []
        for target, member in sorted(doc['members'].items()):
            before, after = member[source], member[selected]
            if _semantic(before) == _semantic(after):
                continue
            require(member['role'] not in anchors, 'foo_isolation_switch_anchor')
            rows.append((target, before, after))
        selector = doc['directions'][selected]['selector']
        # Selector replacement is deliberately last. Every other file has
        # already been placed and read back before selection can change.
        rows.sort(key=lambda row: (row[0] == selector, row[0]))
        require(len({row[0] for row in rows}) == len(rows), 'foo_isolation_switch_collision')
        targets = {row[0] for row in rows}
        for target, before, after in rows:
            for image in (before, after):
                if image is not None:
                    require(image['artifact']['path'] not in targets,
                            'foo_isolation_switch_collision')
        return doc, rows

    def _prepare(self, rows):
        """Read every predecessor and immutable payload before the first write."""
        prepared = []
        for target, before, after in rows:
            target = _inside(target, self._roots)
            if before is None:
                _absent(target)
            else:
                require(_inside(before['artifact']['path'], self._artifact_roots) != target,
                        'foo_isolation_switch_substitution')
                original = _read(before['artifact']['path'], before['artifact']['sha256'], before['custody'])
                require(_read(target, before['artifact']['sha256'], before['custody']) == original,
                        'foo_isolation_switch_predecessor')
            raw = None
            if after is not None:
                require(_inside(after['artifact']['path'], self._artifact_roots) != target,
                        'foo_isolation_switch_substitution')
                raw = _read(after['artifact']['path'], after['artifact']['sha256'], after['custody'])
            prepared.append((target, before, after, raw))
        return prepared

    def verify_files(self, direction):
        """Pure target readback for the selected direction."""
        _, rows = self._images(direction)
        for target, before, after in rows:
            target = _inside(target, self._roots)
            if after is None:
                _absent(target)
            else:
                _read(target, after['artifact']['sha256'], after['custody'])
        return True

    def apply_files(self, direction, entry_pin):
        """Place only reviewed deltas after repeated review, exclusion and stop proof."""
        require(pinned_sha(entry_pin) == self._entry_sha256, 'foo_isolation_switch_entry')
        require(self._verify_review() is True and self._verify_exclusion() is True
                and self._verify_stopped() is True, 'foo_isolation_switch_preflight')
        doc, rows = self._images(direction)
        # Review and the immutable manifest must remain current across the preflight.
        require(self._verify_review() is True and self._verify_exclusion() is True
                and self._verify_stopped() is True and _manifest(self._manifest_path, self._manifest_sha256) == doc,
                'foo_isolation_switch_changed')
        prepared = self._prepare(rows)
        require(self._verify_review() is True and self._verify_exclusion() is True
                and self._verify_stopped() is True, 'foo_isolation_switch_changed')
        for target, before, after, raw in prepared:
            # The batch may contain thousands of targets. Revalidate each
            # immediately before replacement, especially the last selector.
            if before is None:
                _absent(target)
            else:
                _read(target, before['artifact']['sha256'], before['custody'])
            if after is None:
                require(before is not None, 'foo_isolation_switch_unplanned_delete')
                _remove(target)
            else:
                _write(target, raw, after['custody'])
                _read(target, after['artifact']['sha256'], after['custody'])
        self.verify_files(direction)
        require(self._verify_review() is True and self._verify_exclusion() is True
                and self._verify_stopped() is True, 'foo_isolation_switch_postflight')
        return True


def bind_foo_isolation_file_switch(*, manifest_path, manifest_sha256, entry_sha256,
                                   target_roots, artifact_roots, verify_review, verify_exclusion,
                                   verify_stopped):
    """Bind reviewed artifacts to independently enrolled target roots.

    ``target_roots`` must be a fixed tuple from the release enrollment.  The
    port cannot widen it from a manifest or an invocation argument.
    """
    manifest_path = _path(str(manifest_path))
    pinned_sha(manifest_sha256)
    pinned_sha(entry_sha256)
    require(type(target_roots) is tuple and target_roots
            and type(artifact_roots) is tuple and artifact_roots
            and all(isinstance(root, (str, Path)) for root in (*target_roots, *artifact_roots)),
            'foo_isolation_switch_roots')
    roots = tuple(_path(str(root)) for root in target_roots)
    artifact_roots = tuple(_path(str(root)) for root in artifact_roots)
    require(len(roots) == len(set(roots)) and len(artifact_roots) == len(set(artifact_roots))
            and all(callable(port) for port in
            (verify_review, verify_exclusion, verify_stopped)), 'foo_isolation_switch_binding')
    return FileSwitch(manifest_path, manifest_sha256, entry_sha256, roots, artifact_roots,
                      verify_review, verify_exclusion, verify_stopped)
