"""Bind one systemd-mounted OpenRouter credential to the OpenCode process port.

This launcher-side factory consumes an existing service credential mount.  It
verifies the approved non-secret digest and constructs the complete isolated
environment expected by ``stokowski_opencode_process``.  The secret is retained
only inside the returned executor closure; it is never stored on the binding
object, logged, included in an exception, or copied to another file.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
from typing import Awaitable, Callable

from .native_model_adapter import OpenCodeCommand, OpenCodeProcess
from .stokowski_opencode_process import (
    OpenCodeExecutionContext,
    supervised_opencode_executor,
)


_CREDENTIALS_ROOT = Path("/run/credentials")
_SANDBOX = Path("/usr/bin/bwrap")
_UNIT = re.compile(r"[A-Za-z0-9_.@-]+\.service")
_NAME = re.compile(r"[A-Za-z0-9_.-]+")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_CREDENTIAL_BYTES = 512
_MAX_CONFIGURATION_BYTES = 256 * 1024
_MAX_EXECUTABLE_BYTES = 512 * 1024 * 1024

# Indirections keep production behavior fixed while focused tests emulate
# systemd's root-owned, read-only credential mount without root privileges.
_fstat = os.fstat
_fstatvfs = os.fstatvfs
_lstat = os.lstat


class SystemdOpenCodeCredentialUnavailable(RuntimeError):
    """A fixed, secret-free refusal from the launcher-side binding."""

    def __init__(self) -> None:
        super().__init__("Systemd OpenCode credential binding unavailable")


@dataclass(frozen=True)
class SystemdOpenCodeBinding:
    """Non-secret pins for one already-mounted service credential."""

    unit: str
    credential_name: str
    credential_sha256: str
    uid: int
    gid: int
    workspace: Path
    isolated_home: Path
    configuration_file: Path
    configuration_sha256: str
    opencode_executable: Path
    opencode_executable_sha256: str
    executable_path: str
    stdout_limit_bytes: int
    stderr_limit_bytes: int
    terminate_grace_seconds: float
    sandbox_sha256: str


def _refuse() -> None:
    raise SystemdOpenCodeCredentialUnavailable()


def _read_bounded(fd: int, limit: int) -> bytes:
    value = bytearray()
    while len(value) <= limit:
        block = os.read(fd, min(64 * 1024, limit + 1 - len(value)))
        if not block:
            return bytes(value)
        value.extend(block)
    _refuse()


def _root_owned_path(path: Path) -> bool:
    """Require immutable root-owned parents for a later pathname consumer."""

    try:
        for parent in (path.parent, *path.parent.parents):
            info = _lstat(parent)
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != 0
                or info.st_mode & 0o022
            ):
                return False
    except OSError:
        return False
    return True


def _configuration(binding: SystemdOpenCodeBinding) -> str:
    path = binding.configuration_file
    if (
        not path.is_absolute()
        or path == Path("/")
        or ".." in path.parts
        or not _root_owned_path(path)
    ):
        _refuse()
    try:
        fd = os.open(
            path,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
        )
        try:
            info = _fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != 0
                or info.st_nlink != 1
                or info.st_mode & 0o022
            ):
                _refuse()
            raw = _read_bounded(fd, _MAX_CONFIGURATION_BYTES)
        finally:
            os.close(fd)
    except SystemdOpenCodeCredentialUnavailable:
        raise
    except OSError:
        _refuse()
    if not raw or sha256(raw).hexdigest() != binding.configuration_sha256:
        _refuse()
    # This pinned OpenCode JSON is ASCII by construction.  Validate before
    # decoding so a UnicodeDecodeError cannot retain the raw configuration in
    # an exception context.  JSON whitespace remains permitted.
    if any(byte < 0x20 and byte not in b"\t\n\r" or byte > 0x7E for byte in raw):
        _refuse()
    return raw.decode("ascii")


def _executable_matches(path: Path, expected_sha256: str) -> bool:
    try:
        if (
            not path.is_absolute()
            or path.resolve(strict=True) != path
            or not _root_owned_path(path)
        ):
            return False
        fd = os.open(
            path,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
        )
        try:
            info = _fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != 0
                or info.st_nlink != 1
                or info.st_mode & 0o022
                or not 0 < info.st_size <= _MAX_EXECUTABLE_BYTES
            ):
                return False
            observed = sha256()
            while block := os.read(fd, 64 * 1024):
                observed.update(block)
        finally:
            os.close(fd)
    except OSError:
        return False
    return observed.hexdigest() == expected_sha256


def _credential(binding: SystemdOpenCodeBinding) -> str:
    directory = _CREDENTIALS_ROOT / binding.unit
    if os.environ.get("CREDENTIALS_DIRECTORY") != str(directory):
        _refuse()
    try:
        directory_fd = os.open(
            directory,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
        )
        try:
            directory_info = _fstat(directory_fd)
            directory_flags = _fstatvfs(directory_fd).f_flag
            directory_owner = (directory_info.st_uid, directory_info.st_gid)
            if (
                not stat.S_ISDIR(directory_info.st_mode)
                or directory_owner not in {(0, 0), (binding.uid, binding.gid)}
                or directory_info.st_mode & 0o022
                or not directory_flags & os.ST_RDONLY
            ):
                _refuse()
            fd = os.open(
                binding.credential_name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                dir_fd=directory_fd,
            )
            try:
                info = _fstat(fd)
                flags = _fstatvfs(fd).f_flag
                if (
                    not stat.S_ISREG(info.st_mode)
                    or (info.st_uid, info.st_gid) != directory_owner
                    or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) not in (0o400, 0o440)
                    or not flags & os.ST_RDONLY
                ):
                    _refuse()
                raw = _read_bounded(fd, _MAX_CREDENTIAL_BYTES)
            finally:
                os.close(fd)
        finally:
            os.close(directory_fd)
    except SystemdOpenCodeCredentialUnavailable:
        raise
    except OSError:
        _refuse()
    if not raw or sha256(raw).hexdigest() != binding.credential_sha256:
        _refuse()
    # Validate bytes before the now-infallible ASCII decode.  Raising from an
    # ``except UnicodeDecodeError`` block would retain the secret-bearing
    # exception as ``__context__`` even though the public message is fixed.
    if any(byte < 33 or byte > 126 for byte in raw):
        _refuse()
    return raw.decode("ascii")


def _canonical_directory(path: object) -> bool:
    try:
        return (
            isinstance(path, Path)
            and path.is_absolute()
            and path.is_dir()
            and path.resolve(strict=True) == path
        )
    except OSError:
        return False


def _valid(binding: object) -> bool:
    if type(binding) is not SystemdOpenCodeBinding:
        return False
    if not all(type(value) is str for value in (
        binding.unit,
        binding.credential_name,
        binding.credential_sha256,
        binding.configuration_sha256,
        binding.opencode_executable_sha256,
        binding.executable_path,
        binding.sandbox_sha256,
    )):
        return False
    if not all(isinstance(value, Path) for value in (
        binding.workspace,
        binding.isolated_home,
        binding.configuration_file,
        binding.opencode_executable,
    )):
        return False
    path_entries = binding.executable_path.split(":")
    home = binding.isolated_home
    isolated = (
        home / ".config",
        home / ".local" / "share",
        home / ".cache",
        home / ".local" / "state",
    )
    return (
        bool(_UNIT.fullmatch(binding.unit))
        and bool(_NAME.fullmatch(binding.credential_name))
        and binding.credential_name not in {".", ".."}
        and bool(_SHA256.fullmatch(binding.credential_sha256))
        and bool(_SHA256.fullmatch(binding.configuration_sha256))
        and bool(_SHA256.fullmatch(binding.opencode_executable_sha256))
        and bool(_SHA256.fullmatch(binding.sandbox_sha256))
        and type(binding.uid) is int
        and binding.uid > 0
        and type(binding.gid) is int
        and binding.gid > 0
        and os.getuid() == os.geteuid() == binding.uid
        and os.getgid() == os.getegid() == binding.gid
        and _canonical_directory(binding.workspace)
        and _canonical_directory(home)
        and all(_canonical_directory(path) for path in isolated)
        and bool(path_entries)
        and all(entry and Path(entry).is_absolute() for entry in path_entries)
        and type(binding.stdout_limit_bytes) is int
        and 0 < binding.stdout_limit_bytes <= 1024 * 1024
        and type(binding.stderr_limit_bytes) is int
        and 0 < binding.stderr_limit_bytes <= 1024 * 1024
        and type(binding.terminate_grace_seconds) in (int, float)
        and not isinstance(binding.terminate_grace_seconds, bool)
        and 0 < binding.terminate_grace_seconds <= 30
    )


def bind_systemd_opencode_executor(
    binding: SystemdOpenCodeBinding,
) -> Callable[[OpenCodeCommand], Awaitable[OpenCodeProcess]]:
    """Return one executor bound to the service's exact mounted credential.

    No ambient environment or project configuration is inherited.  Returning
    the executor rather than its credential-bearing execution context keeps
    the secret out of ordinary dataclass representations and log lines.
    """

    if not _valid(binding):
        _refuse()
    if not _executable_matches(_SANDBOX, binding.sandbox_sha256):
        _refuse()
    configuration = _configuration(binding)
    if not _executable_matches(binding.opencode_executable, binding.opencode_executable_sha256):
        _refuse()
    secret = _credential(binding)
    home = binding.isolated_home
    context = OpenCodeExecutionContext(
        binding.workspace,
        binding.uid,
        (
            ("HOME", str(home)),
            ("PATH", binding.executable_path),
            ("LANG", "C.UTF-8"),
            ("XDG_CONFIG_HOME", str(home / ".config")),
            ("XDG_DATA_HOME", str(home / ".local" / "share")),
            ("XDG_CACHE_HOME", str(home / ".cache")),
            ("XDG_STATE_HOME", str(home / ".local" / "state")),
            ("OPENCODE_DISABLE_PROJECT_CONFIG", "true"),
            ("OPENCODE_CONFIG_CONTENT", configuration),
            ("OPENROUTER_API_KEY", secret),
        ),
        binding.stdout_limit_bytes,
        binding.stderr_limit_bytes,
        binding.terminate_grace_seconds,
        sandbox_sha256=binding.sandbox_sha256,
    )
    try:
        executor = supervised_opencode_executor(context)
    except (TypeError, ValueError):
        _refuse()

    async def execute(command: OpenCodeCommand) -> OpenCodeProcess:
        if (
            type(command) is not OpenCodeCommand
            or not command.argv
            or command.argv[0] != str(binding.opencode_executable)
            or command.configuration_sha256 != binding.configuration_sha256
            or command.binary_sha256 != binding.opencode_executable_sha256
        ):
            return OpenCodeProcess(
                False,
                None,
                "",
                "approved OpenCode command binding unavailable"[
                    :binding.stderr_limit_bytes
                ],
            )
        result = await executor(command)
        stdout_exposed = secret in result.stdout
        stderr_exposed = secret in result.stderr
        if not stdout_exposed and not stderr_exposed:
            return result
        # Exact literal disclosure is an uncertain child outcome, never a
        # terminal report.  This is a last-resort capture boundary, not a
        # blanket guarantee against transformed, encoded or partial secrets;
        # the enrolled runner configuration remains responsible for preventing
        # credential output in the first place.
        return OpenCodeProcess(
            result.started,
            None,
            "" if stdout_exposed else result.stdout,
            "credential output suppressed" if stderr_exposed else result.stderr,
        )

    return execute
