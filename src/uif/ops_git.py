"""Bounded inspection of explicitly authorized immutable Git objects."""

import os
import re
import selectors
import subprocess
import unicodedata
from collections.abc import Callable, Collection
from difflib import unified_diff
from pathlib import Path
from time import monotonic

_REVISION = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_MAX_TREE = 384 * 1024
_MAX_FILE = 48 * 1024
_MAX_DIFF = 96 * 1024
_MAX_CHANGES = 40
_MAX_FILES = 200
_MAX_HISTORY = 30
_TIMEOUT = 5
_FILE_MODES = {b"100644", b"100755"}
_SENSITIVE_NAME = re.compile(
    r"(?i)(?:^|[._-])(?:credential[s]?|secret[s]?|password[s]?|tokens?|"
    r"private[_-]?key[s]?|keyring|cookie[s]?)(?:$|[._-])"
)
_PRIVATE_NAMES = {
    ".git", ".env", ".netrc", ".npmrc", ".pypirc", ".ssh", ".aws",
    ".docker", ".gnupg", ".kube", ".git-credentials", ".gitconfig",
    "id_rsa", "id_ed25519", "id_ecdsa", "authorized_keys",
}
_PRIVATE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".kdbx", ".age", ".gpg", ".sqlite", ".db")
_SECRET_TEXT = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|"
    r"\b(?:github_pat_|gh[pousr]_|lin_api_|sk_live_|xox[baprs]-)[A-Za-z0-9_\-]{12,}\b|"
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
    r"(?im:\b(?:api[_-]?key|access[_-]?token|password|client[_-]?secret)\s*[:=]"
    r"\s*['\"][^'\"]{12,}['\"]|\bAuthorization:\s*Bearer\s+[A-Za-z0-9._~+/=-]{12,})"
)


class _Unviewable(ValueError):
    """A classified blob cannot be rendered as source text."""


def git_revision(value: str) -> str:
    if not isinstance(value, str) or not _REVISION.fullmatch(value):
        raise ValueError("Expected a full lowercase Git commit ID")
    return value


def _source_path(value: str) -> str:
    if (not isinstance(value, str) or not value or len(value) > 256
            or "\\" in value or any(unicodedata.category(char).startswith("C") for char in value)):
        raise ValueError("Invalid repository path")
    if any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("Expected a repository-relative path")
    if any(
        part in _PRIVATE_NAMES or part.startswith(".env.") or part.endswith(_PRIVATE_SUFFIXES)
        or _SENSITIVE_NAME.search(part)
        for part in value.casefold().split("/")
    ):
        raise PermissionError("Repository path is restricted")
    return value


class GitSource:
    """Read a source checkout using commit IDs and a positive path grant."""

    def __init__(
        self,
        checkout: Path,
        *,
        revisions: Collection[str] | Callable[[], Collection[str]],
        paths: Collection[str],
        repository: str | None = None,
    ):
        self._checkout = Path(checkout).resolve(strict=True)
        self._revisions = revisions if callable(revisions) else frozenset(map(git_revision, revisions))
        if isinstance(paths, str) or not 1 <= len(paths) <= 40:
            raise ValueError("Configure a bounded set of repository paths")
        self._paths = tuple(sorted({_source_path(path.removesuffix("/")) +
                                    ("/" if path.endswith("/") else "") for path in paths}))
        root = self._git("rev-parse", "--show-toplevel", limit=4096, until=monotonic() + _TIMEOUT)
        if os.fsdecode(root.removesuffix(b"\n")) != str(self._checkout):
            raise ValueError("Repository checkout does not match its Git root")

        self._repository=repository
        self._verify_origin()

    def _verify_origin(self):
        if self._repository is not None:
            remote=self._git("remote","get-url","--all","origin",limit=512,until=monotonic()+_TIMEOUT).decode().strip()
            if remote not in {f"https://github.com/{self._repository}.git", f"https://github.com/{self._repository}", f"git@github.com:{self._repository}.git"}:
                raise PermissionError("Repository origin differs from the project grant")

    def _git(self, *arguments: str, limit: int, until: float) -> bytes:
        environment = {
            "PATH": os.defpath,
            "LANG": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_TERMINAL_PROMPT": "0",
        }
        try:
            with subprocess.Popen(
                ["git", "--literal-pathspecs", "-C", str(self._checkout), *arguments],
                env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as process, selectors.DefaultSelector() as selector:
                try:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    output = bytearray()
                    while True:
                        remaining = until - monotonic()
                        if remaining <= 0 or not selector.select(remaining):
                            raise RuntimeError("Git source read timed out")
                        chunk = os.read(process.stdout.fileno(), 8192)
                        if not chunk:
                            break
                        output.extend(chunk)
                        if len(output) > limit:
                            raise RuntimeError("Git source read exceeds its size limit")
                    if process.wait(timeout=max(0, until - monotonic())) != 0:
                        raise LookupError("Requested Git object is unavailable")
                    return bytes(output)
                finally:
                    if process.poll() is None:
                        process.kill()
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("Git source read could not complete") from None

    def _check_commit(self, revision: str, until: float) -> str:
        self._verify_origin()
        revision = git_revision(revision)
        grants = self._revisions() if callable(self._revisions) else self._revisions
        if isinstance(grants, str) or not isinstance(grants, Collection) or revision not in grants:
            raise PermissionError("Git commit is outside the source grant")
        if self._git("cat-file", "-t", revision, limit=32, until=until) != b"commit\n":
            raise LookupError("Requested Git object is not a commit")
        return revision

    def _permitted(self, path: str) -> bool:
        return any(path.startswith(grant) if grant.endswith("/") else path == grant for grant in self._paths)

    def _tree(self, revision: str, until: float) -> dict[str, tuple[bytes, str]]:
        entries = self._git(
            "ls-tree", "-r", "-z", "--full-tree", revision, "--",
            *(path.removesuffix("/") for path in self._paths),
            limit=_MAX_TREE, until=until,
        )
        result = {}
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            info, _, raw_path = entry.partition(b"\t")
            mode, kind, object_id = info.split()
            if kind != b"blob" or mode not in _FILE_MODES:
                continue
            try:
                path = _source_path(raw_path.decode("utf-8"))
            except (ValueError, PermissionError):
                continue
            if self._permitted(path):
                result[path] = mode, git_revision(object_id.decode("ascii"))
        return result

    def _blob(self, object_id: str, until: float) -> str:
        size = int(self._git("cat-file", "-s", object_id, limit=32, until=until))
        if size > _MAX_FILE:
            raise _Unviewable("oversize")
        data = self._git("cat-file", "blob", object_id, limit=_MAX_FILE, until=until)
        try:
            content = data.decode("utf-8")
        except UnicodeError:
            raise _Unviewable("binary") from None
        if any(unicodedata.category(char).startswith("C") and char not in "\t\n\r" for char in content):
            raise _Unviewable("binary")
        if _SECRET_TEXT.search(content):
            raise _Unviewable("restricted")
        return content

    def list_files(self, head: str, path: str | None = None) -> dict:
        until = monotonic() + _TIMEOUT
        head = self._check_commit(head, until)
        if path is not None:
            path = _source_path(path.removesuffix("/"))
            prefix = path + "/"
            if not (self._permitted(path) or any(grant.startswith(prefix) for grant in self._paths)):
                raise PermissionError("Repository path is outside the source grant")
        entries = self._tree(head, until)
        files = sorted(name for name in entries if path is None or name == path or name.startswith(prefix))
        return {
            "state": "observed", "head": head, "path": path,
            "items": [{"path": name, "executable": entries[name][0] == b"100755"} for name in files[:_MAX_FILES]],
            "truncated": len(files) > _MAX_FILES,
        }

    def read_file(self, head: str, path: str) -> dict:
        until = monotonic() + _TIMEOUT
        path = _source_path(path)
        if not self._permitted(path):
            raise PermissionError("Repository path is outside the source grant")
        head = self._check_commit(head, until)
        entry = self._tree(head, until).get(path)
        if entry is None:
            raise LookupError("Requested source file is unavailable")
        try:
            content = self._blob(entry[1], until)
        except _Unviewable as error:
            if str(error) == "restricted":
                raise PermissionError("Repository content is restricted") from None
            return {"state": str(error), "head": head, "path": path, "content": None}
        return {"state": "observed", "head": head, "path": path, "content": content}

    def get_file_history(self, head: str, path: str) -> dict:
        until = monotonic() + _TIMEOUT
        path = _source_path(path)
        if not self._permitted(path):
            raise PermissionError("Repository path is outside the source grant")
        head = self._check_commit(head, until)
        entry = self._tree(head, until).get(path)
        if entry is None:
            raise LookupError("Requested source file is unavailable")
        try:
            self._blob(entry[1], until)
        except _Unviewable as error:
            if str(error) == "restricted":
                raise PermissionError("Repository content is restricted") from None
            return {"state": str(error), "head": head, "path": path, "items": []}
        history = self._git(
            "log", "--no-show-signature", "--no-notes", "--no-decorate", "--format=%H %cI",
            f"--max-count={_MAX_HISTORY + 1}", head, "--", path, limit=4096, until=until,
        )
        rows = [line.split(" ", 1) for line in history.decode("ascii").splitlines()]
        return {
            "state": "observed", "head": head, "path": path,
            "items": [{"revision": git_revision(revision), "committed_at": date}
                      for revision, date in rows[:_MAX_HISTORY]],
            "truncated": len(rows) > _MAX_HISTORY,
        }

    def inspect_diff(self, base: str, head: str) -> dict:
        until = monotonic() + _TIMEOUT
        base = self._check_commit(base, until)
        head = self._check_commit(head, until)
        before = self._tree(base, until)
        after = self._tree(head, until)
        changes = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
        items = []
        patch_bytes = 0
        truncated = len(changes) > _MAX_CHANGES
        for path in changes[:_MAX_CHANGES]:
            old, new = before.get(path), after.get(path)
            change = "added" if old is None else "deleted" if new is None else "modified"
            item = {
                "path": path, "change": change, "state": "observed", "patch": None,
                "base_executable": None if old is None else old[0] == b"100755",
                "head_executable": None if new is None else new[0] == b"100755",
            }
            items.append(item)
            try:
                old_text = self._blob(old[1], until) if old else ""
                new_text = self._blob(new[1], until) if new else ""
            except _Unviewable as error:
                item["state"] = str(error)
                continue
            if max(old_text.count("\n"), new_text.count("\n")) > 1200:
                item["state"] = "oversize"
                continue
            lines = unified_diff(
                old_text.splitlines(keepends=True), new_text.splitlines(keepends=True),
                fromfile=f"a/{path}" if old else "/dev/null", tofile=f"b/{path}" if new else "/dev/null",
            )
            patch = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                            for line in lines)
            size = len(patch.encode("utf-8"))
            if patch_bytes + size > _MAX_DIFF:
                item["state"] = "omitted"
                truncated = True
            else:
                item["patch"] = patch
                patch_bytes += size
        return {"state": "observed", "base": base, "head": head, "items": items, "truncated": truncated}
