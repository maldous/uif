"""Bounded on-disk apply/rollback for a pinned retained unit closure.

The authenticated installer calls this under its existing exclusive selector
lock and after the stopped-predecessor readback. This module never reloads,
starts, stops, or accepts a selection from an untrusted caller.
"""
import os
from pathlib import Path
import stat
from tempfile import mkstemp

if __package__:
    from .plan_retained_unit_configuration import DROPINS, FINAL, NORMAL, UNIT_FILE, _pin
else:
    from plan_retained_unit_configuration import DROPINS, FINAL, NORMAL, UNIT_FILE, _pin


def _require(condition, detail):
    if not condition:
        raise ValueError(detail)


class UnitDiskCustody:
    """Only fixed systemd leaves; root overrides are for detached rehearsals."""

    def __init__(self, lock_held, *, root=Path("/"), uid=0):
        self._lock_held = lock_held
        self._root = root
        self._uid = uid

    def _path(self, canonical):
        return self._root / canonical.lstrip("/")

    def _protected(self, path):
        for leaf in reversed((path, *path.parents)):
            if leaf == self._root.parent or self._root not in (leaf, *leaf.parents):
                continue
            item = leaf.lstat()
            _require(stat.S_ISDIR(item.st_mode) and item.st_uid == self._uid
                     and not item.st_mode & 0o022, "unprotected unit directory")
        _require(self._lock_held() is True, "installer custody not held")

    def snapshot(self):
        directory = self._path(DROPINS)
        self._protected(directory)
        candidates = [self._path(UNIT_FILE), *sorted(directory.glob("*.conf"))]
        _require(len(candidates) <= 64, "unit closure bound exceeded")
        current = {}
        for path in candidates:
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
                item = os.fstat(f.fileno())
                _require(stat.S_ISREG(item.st_mode) and item.st_uid == self._uid
                         and 0 < item.st_size <= 65536 and not item.st_mode & 0o022,
                         "unprotected unit input")
                raw = f.read(65537)
                _require(len(raw) == item.st_size, "unit input size changed")
                current["/" + str(path.relative_to(self._root))] = (stat.S_IMODE(item.st_mode), raw)
        _require(self._lock_held() is True, "installer custody changed")
        return current

    def _effect(self, canonical, value, expected):
        _require(canonical in (NORMAL, FINAL), "not an installer-owned leaf")
        path = self._path(canonical)
        self._protected(path.parent)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        tmp = None
        try:
            if value is not None:
                mode, raw = value
                fd, tmp = mkstemp(prefix=".retained-cutover-", dir=path.parent)
                with os.fdopen(fd, "wb") as f:
                    os.fchmod(f.fileno(), mode)
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
            _require(self.snapshot() == expected, "effective unit files changed before write")
            entry = path.parent.stat()
            handle = os.fstat(directory)
            _require((entry.st_dev, entry.st_ino) == (handle.st_dev, handle.st_ino),
                     "unit directory changed")
            if value is None:
                os.unlink(path.name, dir_fd=directory)
            elif canonical not in expected:
                os.link(Path(tmp).name, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            else:
                os.replace(Path(tmp).name, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            if tmp is not None:
                try:
                    os.unlink(Path(tmp).name, dir_fd=directory)
                    os.fsync(directory)
                except FileNotFoundError:
                    pass
            os.close(directory)

    def apply(self, plan, *, prior_pin, target_pin, rollback=False):
        """Compare the independently selected closure before every leaf effect.

        The only intermediate is the replacement normal drop-in without the
        final override. Rollback recognizes that exact partial state too; no
        foreign unit edit is erased. The caller reconciles the durable intent
        before invoking either direction and separately verifies loaded systemd.
        """
        prior, target = plan["rollback"], plan["candidate"]
        _require(_pin(prior)[1] == prior_pin and _pin(target)[1] == target_pin
                 and prior_pin != target_pin and NORMAL in prior and FINAL not in prior
                 and set(target) == set(prior) | {FINAL}
                 and all(prior[k] == target[k] for k in prior if k != NORMAL),
                 "unit file closure does not match protected selection")
        middle = {**prior, NORMAL: target[NORMAL]}
        transition = (target, middle, prior) if rollback else (prior, middle, target)
        steps = (FINAL, NORMAL) if rollback else (NORMAL, FINAL)
        state = self.snapshot()
        _require(state in transition, "foreign unit closure; do not overwrite")
        for start, destination, leaf in zip(transition, transition[1:], steps):
            if state == start and start != destination:
                self._effect(leaf, destination.get(leaf), start)
                state = self.snapshot()
                _require(state == destination, "unit write readback differs")
        expected = transition[-1]
        _require(self.snapshot() == expected, "final unit closure not verified")
        return _pin(expected)[1]
