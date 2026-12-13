"""Bounded text reads and exact-preimage edits inside a prepared Author checkout.

The enrolled owner supplies Native's prepared workspace and current-claim
observer. No provider argument can select either authority, extend its paths,
spawn a process, or make a network request. The existing Native candidate
capture still owns end-to-end changed-file verification and settlement.
"""

from contextlib import contextmanager
from hashlib import sha256
import os
from secrets import token_hex
import stat

from .native_model_adapter import Unavailable, UnconfirmedTurn
from .stokowski_native_author_receipt import (
    AuthorFileState, PreparedAuthorWorkspace, _approved_paths, _open_root,
)

_LIMIT = 256 * 1024
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _utf8(text, limit):
    if type(text) is not str or len(text) > limit or "\0" in text:
        raise Unavailable("Expected bounded UTF-8 text")
    try:
        raw = text.encode("utf-8")
    except UnicodeError as exc:
        raise Unavailable("Expected bounded UTF-8 text") from exc
    if len(raw) > limit:
        raise Unavailable("Expected bounded UTF-8 text")
    return raw


def _identity(info):
    return info.st_dev, info.st_ino


def _revision(info):
    return (*_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class _WorkspaceTools:
    def __init__(self, prepared, assert_current):
        self._workspace = prepared.workspace
        self._directory = prepared.directory
        self._paths = frozenset(_approved_paths(state.path for state in prepared.preimage))
        self._limit = min(prepared.max_file_bytes, _LIMIT)
        self._assert_current = assert_current

    @contextmanager
    def _parent(self, path):
        if type(path) is not str or path not in self._paths:
            raise Unavailable("Path is outside the prepared Author scope")
        parts = path.split("/")
        parent = _open_root(self._workspace, self._directory)
        try:
            for component in parts[:-1]:
                child = os.open(component, _DIR, dir_fd=parent)
                os.close(parent)
                parent = child
            yield parent, parts[-1]
        finally:
            os.close(parent)

    def _read(self, parent, leaf):
        fd = os.open(leaf, _FILE, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_size > self._limit
                    or info.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX)):
                raise Unavailable("Expected one bounded regular workspace file")
            raw = stream.read(self._limit + 1)
            if len(raw) != info.st_size or _revision(os.fstat(stream.fileno())) != _revision(info):
                raise Unavailable("Workspace file changed during read")
        try:
            text = raw.decode("utf-8")
        except UnicodeError as exc:
            raise Unavailable("Expected bounded UTF-8 workspace text") from exc
        if "\0" in text:
            raise Unavailable("Expected bounded UTF-8 workspace text")
        return raw, text, info

    async def read_text(self, path):
        await self._assert_current()
        try:
            with self._parent(path) as (parent, leaf):
                raw, text, _ = self._read(parent, leaf)
        except OSError as exc:
            raise Unavailable("Workspace file is unavailable") from exc
        await self._assert_current()
        return {"text": text, "sha256": sha256(raw).hexdigest()}

    async def replace_text(self, path, *, expected_sha256, old, new):
        """Replace one unique literal span in an existing approved file."""
        old_raw, new_raw = _utf8(old, self._limit), _utf8(new, self._limit)
        if not old_raw or old_raw == new_raw or type(expected_sha256) is not str:
            raise Unavailable("Expected distinct replacement and nonempty preimage")
        await self._assert_current()
        published = False
        try:
            from .stokowski_foo_writer_barrier import guard_send
            with guard_send(), self._parent(path) as (parent, leaf):
                raw, _, before = self._read(parent, leaf)
                offset = raw.find(old_raw)
                if (sha256(raw).hexdigest() != expected_sha256 or offset < 0
                        or raw.find(old_raw, offset + 1) != -1):
                    raise Unavailable("Workspace preimage is stale or the replacement is ambiguous")
                if len(raw) - len(old_raw) + len(new_raw) > self._limit:
                    raise Unavailable("Workspace postimage exceeds its byte limit")
                result = raw.replace(old_raw, new_raw, 1)
                temp = ".uif-edit-" + token_hex(16)
                fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                             | os.O_CLOEXEC, 0o600, dir_fd=parent)
                try:
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(result)
                        stream.flush()
                        os.fchmod(stream.fileno(), stat.S_IMODE(before.st_mode))
                        os.fsync(stream.fileno())
                    # Reobserve authority after the staged write. Don't publish
                    # into a moved directory or over a different preimage.
                    await self._assert_current()
                    with self._parent(path) as (current, name):
                        if (_identity(os.fstat(current)) != _identity(os.fstat(parent))
                                or _revision(os.stat(name, dir_fd=current, follow_symlinks=False))
                                != _revision(before)):
                            raise Unavailable("Workspace destination changed before publication")
                        os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=current)
                        published = True
                        os.fsync(current)
                        observed, _, _ = self._read(current, name)
                        if observed != result:
                            raise UnconfirmedTurn("Workspace edit readback differs")
                finally:
                    if not published:
                        os.unlink(temp, dir_fd=parent)
        except (OSError, Unavailable) as exc:
            if published:
                raise UnconfirmedTurn("Original workspace edit outcome is unconfirmed") from exc
            if isinstance(exc, Unavailable):
                raise
            raise Unavailable("Workspace file cannot be edited") from exc
        try:
            await self._assert_current()
        except Exception as exc:
            raise UnconfirmedTurn("Authority changed after publishing the original workspace edit") from exc
        return {"sha256": sha256(result).hexdigest()}


def bind_author_workspace_tools(prepared, *, assert_current):
    """Bind only after the existing owner has verified this exact preparation."""
    if (type(prepared) is not PreparedAuthorWorkspace
            or prepared.workspace_exclusive is not True
            or prepared.sandbox_workspace_write is not True
            or type(prepared.max_file_bytes) is not int or prepared.max_file_bytes <= 0
            or type(prepared.preimage) is not tuple
            or not all(type(state) is AuthorFileState for state in prepared.preimage)
            or not callable(assert_current)):
        raise Unavailable("Workspace tools require exclusive prepared Native Author custody")
    return _WorkspaceTools(prepared, assert_current)
