"""Bind the protected GitHub publisher to one enrolled local CLI runtime.

The launcher supplies only non-secret process pins and a revision-bound UIF
acceptance-check source.  This module never discovers authentication, inherits
the service environment, installs a route, or publishes by itself.  It returns
the existing deterministic ``GitHubCliPublisher`` for registration at the
native model-runner Factory seam.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat
from typing import Awaitable, Callable

from .stokowski_github_publish_port import (
    CliCommand,
    CliResult,
    GitHubCliPublisher,
    RequiredCheck,
    RequiredChecks,
)
from .stokowski_native_git_publisher import ProtectedGitPublicationRequest
from .stokowski_opencode_process import (
    _bounded_text,
    _capture,
    _diagnostic,
    _group_exists,
    _stop,
    _stop_leader,
    _text_note,
)


_SHA256 = re.compile(r"[0-9a-f]{64}")
_HEX40 = re.compile(r"[0-9a-f]{40}")
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_CHECK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:/()\[\]-]{0,127}")
_APP_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")
_PR_FIELDS = "number,url,state,headRefOid,headRefName,baseRefName,headRepository"
_HEALTH_FIELDS = (
    "number,url,state,isDraft,headRefOid,headRefName,baseRefName,"
    "headRepository,mergeable,mergeStateStatus,reviewDecision,autoMergeRequest"
)
_EXISTING_UIF_CHECKS = {
    ("offline-qualification", "github-actions"),
    ("GitGuardian Security Checks", "gitguardian"),
}
_MAX_REQUIREMENTS_BYTES = 64 * 1024
_MAX_PUBLISHER_CONFIG_BYTES = 256 * 1024

# Test indirection only. Production always uses the host filesystem metadata.
_lstat = os.lstat


@dataclass(frozen=True)
class GitHubPublisherExecutionBinding:
    """Non-secret pins for the service's already-authenticated CLI account."""

    uid: int
    workspace_root: Path
    home: Path
    executable_path: str
    git_executable: Path
    git_sha256: str
    gh_executable: Path
    gh_sha256: str
    publisher_git_config: Path
    publisher_git_config_sha256: str
    publisher_identity_sha256: str
    stdout_limit_bytes: int = 2 * 1024 * 1024
    stderr_limit_bytes: int = 256 * 1024
    terminate_grace_seconds: float = 2.0


@dataclass(frozen=True)
class UIFCheckRequirementsSource:
    """Canonical non-secret source for existing UIF acceptance checks."""

    document: bytes = field(repr=False)
    sha256: str
    # Independently enrolled owner may supply an exact successor revision profile.
    # Original revision never consults this reader; identities cannot change.
    read_revision: Callable[[ProtectedGitPublicationRequest], Awaitable["UIFCheckRequirementsSource"]] | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class RepositoryMetadataReceipt:
    """Independent owner assertion for one now-exclusive publisher role.

    The issuer proves that the prior author can no longer mutate repository or
    GitHub authentication configuration.  ``config_sha256`` must additionally
    describe a reviewed ordinary origin-only repository config: no includes,
    credential helpers, URL rewrites, hook paths, or executable commands.
    Secret authentication bytes are deliberately not carried here.
    """

    workspace: Path
    publisher_uid: int
    publisher_identity_sha256: str
    git_directory_device: int
    git_directory_inode: int
    config_device: int
    config_inode: int
    config_sha256: str
    exclusive_publisher: bool
    author_git_config_read_only: bool
    author_auth_config_read_only: bool


@dataclass(frozen=True)
class _RepositoryMetadata:
    workspace: Path
    git_directory_device: int
    git_directory_inode: int
    config_device: int
    config_inode: int
    config_sha256: str


RepositoryCustody = Callable[
    [Path], Awaitable[RepositoryMetadataReceipt]
]


@dataclass(frozen=True)
class _ExecutionContext:
    binding: GitHubPublisherExecutionBinding
    environment: tuple[tuple[str, str], ...] = field(repr=False)
    repository_custody: RepositoryCustody = field(repr=False)


def _canonical_directory(path: object) -> bool:
    try:
        return (
            isinstance(path, Path)
            and path.is_absolute()
            and path != Path("/")
            and path.is_dir()
            and path.resolve(strict=True) == path
        )
    except OSError:
        return False


def _root_owned_path(path: Path) -> bool:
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


def _trusted_search_path(value: str) -> bool:
    for entry in value.split(":"):
        path = Path(entry)
        if not _canonical_directory(path) or not _root_owned_path(path):
            return False
        try:
            info = _lstat(path)
        except OSError:
            return False
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            return False
    return True


def _trusted_file(
    path: Path, expected: str, *, maximum_bytes: int,
) -> bool:
    try:
        if (
            not path.is_absolute()
            or path.resolve(strict=True) != path
            or not _root_owned_path(path)
        ):
            return False
        info = _lstat(path)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != 0
            or info.st_nlink != 1
            or info.st_mode & 0o022
            or not 0 < info.st_size <= maximum_bytes
        ):
            return False
        with path.open("rb") as executable:
            return file_digest(executable, "sha256").hexdigest() == expected
    except OSError:
        return False


def _valid_binding(binding: object) -> bool:
    if type(binding) is not GitHubPublisherExecutionBinding:
        return False
    if not all(isinstance(value, Path) for value in (
        binding.workspace_root, binding.home,
        binding.git_executable, binding.gh_executable,
        binding.publisher_git_config,
    )) or type(binding.executable_path) is not str:
        return False
    return (
        type(binding.uid) is int
        and binding.uid > 0
        and os.getuid() == os.geteuid() == binding.uid
        and _canonical_directory(binding.workspace_root)
        and _canonical_directory(binding.home)
        and _trusted_search_path(binding.executable_path)
        and type(binding.git_sha256) is str
        and bool(_SHA256.fullmatch(binding.git_sha256))
        and type(binding.gh_sha256) is str
        and bool(_SHA256.fullmatch(binding.gh_sha256))
        and type(binding.publisher_git_config_sha256) is str
        and bool(_SHA256.fullmatch(binding.publisher_git_config_sha256))
        and type(binding.publisher_identity_sha256) is str
        and bool(_SHA256.fullmatch(binding.publisher_identity_sha256))
        and binding.git_executable != binding.gh_executable
        and binding.publisher_git_config not in {
            binding.git_executable, binding.gh_executable,
        }
        and binding.publisher_git_config != binding.home / ".gitconfig"
        and binding.workspace_root not in binding.publisher_git_config.parents
        and binding.home not in binding.publisher_git_config.parents
        and type(binding.stdout_limit_bytes) is int
        and 0 < binding.stdout_limit_bytes <= 2 * 1024 * 1024
        and type(binding.stderr_limit_bytes) is int
        and 0 < binding.stderr_limit_bytes <= 2 * 1024 * 1024
        and type(binding.terminate_grace_seconds) in (int, float)
        and not isinstance(binding.terminate_grace_seconds, bool)
        and 0 < binding.terminate_grace_seconds <= 30
        and _trusted_file(
            binding.git_executable, binding.git_sha256,
            maximum_bytes=512 * 1024 * 1024,
        )
        and _trusted_file(
            binding.gh_executable, binding.gh_sha256,
            maximum_bytes=512 * 1024 * 1024,
        )
        and _trusted_file(
            binding.publisher_git_config,
            binding.publisher_git_config_sha256,
            maximum_bytes=_MAX_PUBLISHER_CONFIG_BYTES,
        )
    )


def _safe_ref(value: object) -> bool:
    return (
        type(value) is str
        and bool(value)
        and not value.startswith(("-", "refs/"))
        and not value.endswith(("/", "."))
        and not any(
            token in value
            for token in ("..", "@{", "\\", " ", "~", "^", ":", "?", "*", "[")
        )
    )


def _repo(value: object) -> bool:
    return type(value) is str and bool(_REPOSITORY.fullmatch(value))


def _github_url(value: object, repo: str) -> bool:
    return (
        type(value) is str
        and bool(re.fullmatch(
            rf"https://github\.com/{re.escape(repo)}/pull/[1-9][0-9]*", value,
        ))
    )


def _git_command(argv: tuple[str, ...]) -> bool:
    if argv in {
        ("git", "rev-parse", "HEAD"),
        ("git", "branch", "--show-current"),
        ("git", "status", "--porcelain", "--untracked-files=all", "--", ".", ":!.stokowski"),
        ("git", "remote", "get-url", "--all", "origin"),
        ("git", "remote", "get-url", "--push", "--all", "origin"),
    }:
        return True
    if len(argv) != 4 or argv[:3] != ("git", "push", "origin"):
        return False
    candidate, separator, ref = argv[3].partition(":refs/heads/")
    return separator == ":refs/heads/" and bool(_HEX40.fullmatch(candidate)) and _safe_ref(ref)


def _gh_command(argv: tuple[str, ...]) -> bool:
    if len(argv) == 3 and argv[:2] == ("gh", "api"):
        matching = re.fullmatch(
            r"repos/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/git/"
            r"matching-refs/heads/(.+)",
            argv[2],
        )
        checks = re.fullmatch(
            r"repos/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/commits/([0-9a-f]{40})/"
            r"check-runs\?filter=latest&per_page=100",
            argv[2],
        )
        return bool(
            matching and _repo(matching.group(1)) and _safe_ref(matching.group(2))
            or checks and _repo(checks.group(1))
        )
    if (
        len(argv) == 7
        and argv[:6] == ("gh", "api", "--hostname", "github.com", "--method", "GET")
    ):
        return argv[6].startswith("repos/") and _repo(argv[6].removeprefix("repos/"))
    if len(argv) == 13 and argv[:3] == ("gh", "pr", "list"):
        return (
            argv[3:5] == ("--repo", argv[4]) and _repo(argv[4])
            and argv[5:7] == ("--head", argv[6]) and _safe_ref(argv[6])
            and argv[7:] == ("--state", "all", "--limit", "100", "--json", _PR_FIELDS)
        )
    if len(argv) == 8 and argv[:3] == ("gh", "pr", "view"):
        return (
            argv[4:6] == ("--repo", argv[5]) and _repo(argv[5])
            and _github_url(argv[3], argv[5])
            and argv[6:] == ("--json", _HEALTH_FIELDS)
        )
    if len(argv) == 13 and argv[:3] == ("gh", "pr", "create"):
        return (
            argv[3:5] == ("--repo", argv[4]) and _repo(argv[4])
            and argv[5:7] == ("--head", argv[6]) and _safe_ref(argv[6])
            and argv[7:9] == ("--base", argv[8]) and _safe_ref(argv[8])
            and argv[9] == "--title" and bool(argv[10].strip())
            and argv[11] == "--body" and bool(argv[12].strip())
            and bool(re.search(r"Native operation: `[0-9a-f]{32}`", argv[12]))
        )
    if len(argv) in (9, 10) and argv[:3] == ("gh", "pr", "merge"):
        repo = argv[5] if argv[4] == "--repo" else ""
        flags = argv[6:-2]
        return (
            _repo(repo)
            and _github_url(argv[3], repo)
            and flags in (("--merge",), ("--auto", "--merge"))
            and argv[-2] == "--match-head-commit"
            and bool(_HEX40.fullmatch(argv[-1]))
        )
    return False


def _command_allowed(command: object, context: _ExecutionContext) -> bool:
    if (
        type(command) is not CliCommand
        or type(command.argv) is not tuple
        or not command.argv
        or any(
            type(argument) is not str or not argument or "\x00" in argument
            for argument in command.argv
        )
        or not isinstance(command.cwd, Path)
        or not command.cwd.is_absolute()
        or type(command.timeout_seconds) is not int
        or not 1 <= command.timeout_seconds <= 120
    ):
        return False
    try:
        if command.cwd.resolve(strict=True) != command.cwd:
            return False
        relative = command.cwd.relative_to(context.binding.workspace_root)
        if not relative.parts:
            return False
    except (OSError, ValueError):
        return False
    return (
        command.argv[0] == "git" and _git_command(command.argv)
        or command.argv[0] == "gh" and _gh_command(command.argv)
    )


def _early(context: _ExecutionContext, note: str) -> CliResult:
    diagnostic, _invalid = _diagnostic(
        b"", note, context.binding.stderr_limit_bytes,
    )
    return CliResult(False, None, "", diagnostic)


def _post_start_unknown(context: _ExecutionContext, note: str) -> CliResult:
    diagnostic, _invalid = _diagnostic(
        b"", note, context.binding.stderr_limit_bytes,
    )
    return CliResult(True, None, "", diagnostic)


def _repository_entry(path: Path, *, directory: bool) -> os.stat_result | None:
    try:
        info = _lstat(path)
    except OSError:
        return None
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected(info.st_mode)
        or info.st_mode & 0o022
        or not directory and info.st_nlink != 1
    ):
        return None
    return info


def _repository_metadata(workspace: Path) -> _RepositoryMetadata | None:
    """Reread exact local metadata after the owner proves exclusive custody."""

    git_directory = workspace / ".git"
    directory_info = _repository_entry(git_directory, directory=True)
    config = git_directory / "config"
    config_info = _repository_entry(config, directory=False)
    if directory_info is None or config_info is None:
        return None
    try:
        if config_info.st_size <= 0 or config_info.st_size > _MAX_PUBLISHER_CONFIG_BYTES:
            return None
        config_sha256 = sha256(config.read_bytes()).hexdigest()
        optional_config = git_directory / "config.worktree"
        # A second local config would require its own independently reviewed
        # custody receipt. The current ordinary Core checkout has no such file.
        if os.path.lexists(optional_config):
            return None
    except OSError:
        return None
    return _RepositoryMetadata(
        workspace,
        directory_info.st_dev,
        directory_info.st_ino,
        config_info.st_dev,
        config_info.st_ino,
        config_sha256,
    )


async def _repository_custody_current(
    context: _ExecutionContext, workspace: Path,
) -> bool:
    try:
        receipt = await context.repository_custody(workspace)
        observed = await asyncio.to_thread(_repository_metadata, workspace)
    except Exception:
        return False
    return (
        type(receipt) is RepositoryMetadataReceipt
        and receipt.publisher_uid == context.binding.uid
        and receipt.publisher_identity_sha256
        == context.binding.publisher_identity_sha256
        and receipt.exclusive_publisher is True
        and receipt.author_git_config_read_only is True
        and receipt.author_auth_config_read_only is True
        and receipt.workspace == workspace
        and type(receipt.git_directory_device) is int
        and type(receipt.git_directory_inode) is int
        and type(receipt.config_device) is int
        and type(receipt.config_inode) is int
        and type(receipt.config_sha256) is str
        and bool(_SHA256.fullmatch(receipt.config_sha256))
        and observed == _RepositoryMetadata(
            receipt.workspace,
            receipt.git_directory_device,
            receipt.git_directory_inode,
            receipt.config_device,
            receipt.config_inode,
            receipt.config_sha256,
        )
    )


def _pins_match(context: _ExecutionContext) -> bool:
    binding = context.binding
    return (
        _trusted_search_path(binding.executable_path)
        and _trusted_file(
            binding.git_executable, binding.git_sha256,
            maximum_bytes=512 * 1024 * 1024,
        )
        and _trusted_file(
            binding.gh_executable, binding.gh_sha256,
            maximum_bytes=512 * 1024 * 1024,
        )
        and _trusted_file(
            binding.publisher_git_config,
            binding.publisher_git_config_sha256,
            maximum_bytes=_MAX_PUBLISHER_CONFIG_BYTES,
        )
    )


async def _execute(command: CliCommand, context: _ExecutionContext) -> CliResult:
    from .stokowski_foo_effect_feed import observe_attempt
    with observe_attempt():
        return await _execute_observed(command, context)


async def _execute_observed(command: CliCommand, context: _ExecutionContext) -> CliResult:
    if not _command_allowed(command, context):
        return _early(context, "invalid enrolled GitHub publisher command")
    if not await asyncio.to_thread(_pins_match, context):
        return _early(context, "enrolled GitHub publisher executable changed")
    if not await _repository_custody_current(context, command.cwd):
        return _early(context, "publisher repository custody is unavailable")
    executable = (
        context.binding.git_executable
        if command.argv[0] == "git"
        else context.binding.gh_executable
    )
    argv = (str(executable), *command.argv[1:])
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(command.cwd),
            env=dict(context.environment),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        return _early(context, f"publisher child did not start: {type(exc).__name__}")

    grace = context.binding.terminate_grace_seconds
    try:
        group_id = os.getpgid(process.pid)
    except OSError:
        try:
            await _stop_leader(process, grace)
        except Exception:
            pass
        return _post_start_unknown(context, "publisher child group was not verified")
    if group_id != process.pid:
        try:
            await _stop_leader(process, grace)
        except Exception:
            pass
        return _post_start_unknown(
            context, "publisher child did not receive a unique group",
        )

    overflow = asyncio.Event()
    stdout_task = asyncio.create_task(_capture(
        process.stdout, context.binding.stdout_limit_bytes, overflow,
    ))
    stderr_task = asyncio.create_task(_capture(
        process.stderr, context.binding.stderr_limit_bytes, overflow,
    ))
    wait_task = asyncio.create_task(process.wait())
    overflow_task = asyncio.create_task(overflow.wait())
    returncode = None
    note = ""
    try:
        done, _pending = await asyncio.wait(
            {wait_task, overflow_task},
            timeout=command.timeout_seconds,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if overflow_task in done and overflow.is_set():
            note = "publisher child output exceeded retained bound"
            await _stop(process, group_id, grace)
        elif wait_task in done:
            returncode = wait_task.result()
            if _group_exists(group_id):
                note = "publisher child group survived leader exit"
                returncode = None
                await _stop(process, group_id, grace)
        else:
            note = "publisher child timed out after start"
            await _stop(process, group_id, grace)
    except asyncio.CancelledError:
        await _stop(process, group_id, grace)
        raise
    except BaseException as exc:
        note = f"publisher child supervision failed after start: {type(exc).__name__}"
        await _stop(process, group_id, grace)
    finally:
        overflow_task.cancel()
        await asyncio.gather(overflow_task, return_exceptions=True)
        if process.returncode is None:
            await _stop(process, group_id, grace)
        stdout, stderr = await asyncio.gather(
            stdout_task, stderr_task, return_exceptions=True,
        )
        failed = False
        if isinstance(stdout, BaseException):
            stdout = b""
            note = _text_note(note, "publisher stdout capture failed")
            failed = True
        if isinstance(stderr, BaseException):
            stderr = b""
            note = _text_note(note, "publisher stderr capture failed")
            failed = True
        if overflow.is_set():
            note = _text_note(note, "publisher child output exceeded retained bound")
            failed = True

    stdout_text, stdout_invalid = _bounded_text(
        stdout, context.binding.stdout_limit_bytes,
    )
    stderr_text, stderr_invalid = _diagnostic(
        stderr, note, context.binding.stderr_limit_bytes,
    )
    if stdout_invalid:
        note = _text_note(note, "publisher stdout was not strict UTF-8")
    if stderr_invalid:
        note = _text_note(note, "publisher stderr was not strict UTF-8")
        stderr_text, _ = _diagnostic(
            b"", note, context.binding.stderr_limit_bytes,
        )
    if failed or overflow.is_set() or stdout_invalid or stderr_invalid or note:
        returncode = None
    if overflow.is_set():
        stdout_text = ""
        stderr_text, _ = _diagnostic(
            b"", "publisher child output exceeded retained bound",
            context.binding.stderr_limit_bytes,
        )
        return CliResult(True, None, stdout_text, stderr_text)
    if note and not stderr_invalid:
        stderr_text, diagnostic_invalid = _diagnostic(
            stderr, note, context.binding.stderr_limit_bytes,
        )
        if diagnostic_invalid:
            returncode = None
            stderr_text, _ = _diagnostic(
                b"", "publisher stderr was not strict UTF-8",
                context.binding.stderr_limit_bytes,
            )
    return CliResult(True, returncode, stdout_text, stderr_text)


def bind_github_cli_executor(
    binding: GitHubPublisherExecutionBinding,
    repository_custody: RepositoryCustody,
) -> Callable[[CliCommand], Awaitable[CliResult]]:
    """Return an argv-only executor with no ambient environment inheritance."""

    if not _valid_binding(binding) or not callable(repository_custody):
        raise ValueError("Invalid GitHub publisher execution binding")
    context = _ExecutionContext(binding, (
        ("HOME", str(binding.home)),
        ("PATH", binding.executable_path),
        ("LANG", "C.UTF-8"),
        ("GH_PROMPT_DISABLED", "1"),
        ("GIT_TERMINAL_PROMPT", "0"),
        ("GIT_OPTIONAL_LOCKS", "0"),
        ("GIT_CONFIG_NOSYSTEM", "1"),
        ("GIT_CONFIG_GLOBAL", str(binding.publisher_git_config)),
        ("GIT_CONFIG_COUNT", "1"),
        ("GIT_CONFIG_KEY_0", "core.hooksPath"),
        ("GIT_CONFIG_VALUE_0", "/dev/null"),
    ), repository_custody)

    async def execute(command: CliCommand) -> CliResult:
        return await _execute(command, context)

    return execute


def _unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate requirements field")
    return value


def _requirements_source(source: UIFCheckRequirementsSource) -> dict:
    if (
        type(source) is not UIFCheckRequirementsSource
        or type(source.document) is not bytes
        or not 0 < len(source.document) <= _MAX_REQUIREMENTS_BYTES
        or type(source.sha256) is not str
        or not _SHA256.fullmatch(source.sha256)
        or sha256(source.document).hexdigest() != source.sha256
    ):
        raise ValueError("Invalid UIF check requirements source")
    try:
        raw = source.document.decode("utf-8", "strict")
        value = json.loads(raw, object_pairs_hook=_unique_object)
        canonical = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")
    except (TypeError, UnicodeDecodeError, ValueError):
        raise ValueError("Invalid UIF check requirements source") from None
    if type(value) is not dict or canonical != source.document or set(value) != {
        "schema", "repository", "base", "revision", "checks",
    }:
        raise ValueError("Invalid UIF check requirements source")
    checks = value["checks"]
    if (
        value["schema"] != "uif.github-required-checks/1"
        or value["repository"] != "maldous/uif"
        or value["base"] != "develop"
        or type(value["revision"]) is not str
        or not _HEX40.fullmatch(value["revision"])
        or type(checks) is not list
        or not checks
    ):
        raise ValueError("Invalid UIF check requirements source")
    normalized = []
    for check in checks:
        if (
            type(check) is not dict
            or set(check) != {"name", "app_slug"}
            or type(check["name"]) is not str
            or not _CHECK_NAME.fullmatch(check["name"])
            or type(check["app_slug"]) is not str
            or not _APP_SLUG.fullmatch(check["app_slug"])
        ):
            raise ValueError("Invalid UIF check requirements source")
        normalized.append((check["name"], check["app_slug"]))
    if len(set(normalized)) != len(normalized) or not _EXISTING_UIF_CHECKS <= set(normalized):
        raise ValueError("Existing UIF acceptance checks are missing")
    return {
        **value,
        "checks": tuple(RequiredCheck(*check) for check in normalized),
    }


def revision_bound_uif_requirements(
    source: UIFCheckRequirementsSource,
) -> Callable[[ProtectedGitPublicationRequest], Awaitable[RequiredChecks]]:
    """Bind current UIF check identities to their exact develop revision."""

    value = _requirements_source(source)

    async def requirements(request: ProtectedGitPublicationRequest) -> RequiredChecks:
        binding = getattr(request, "binding", None)
        if (type(request) is not ProtectedGitPublicationRequest
                or binding.repo != value["repository"] or binding.base != value["base"]):
            raise ValueError("UIF check requirements do not bind this candidate")
        selected = value
        if binding.integration_baseline != value["revision"]:
            if not callable(source.read_revision):
                raise ValueError("UIF check requirements do not bind this candidate")
            await request.assert_current()
            successor = await source.read_revision(request)
            selected = _requirements_source(successor)
            if (successor.read_revision is not None
                    or selected["repository"] != value["repository"]
                    or selected["base"] != value["base"]
                    or selected["revision"] != binding.integration_baseline
                    or selected["checks"] != value["checks"]):
                raise ValueError("UIF successor check requirements changed or unbound")
            await request.assert_current()
        return RequiredChecks(
            binding.repo, binding.base, binding.candidate, selected["checks"],
        )

    return requirements


def build_uif_github_publisher(
    binding: GitHubPublisherExecutionBinding,
    requirements_source: UIFCheckRequirementsSource,
    repository_custody: RepositoryCustody,
    *,
    pause: Callable[[float], Awaitable[None]] = asyncio.sleep,
    poll_attempts: int = 20,
    poll_interval_seconds: float = 30.0,
    timeout_seconds: int = 60,
) -> GitHubCliPublisher:
    """Build registration input only; the caller retains roster authority."""

    return GitHubCliPublisher(
        bind_github_cli_executor(binding, repository_custody),
        revision_bound_uif_requirements(requirements_source),
        pause=pause,
        poll_attempts=poll_attempts,
        poll_interval_seconds=poll_interval_seconds,
        timeout_seconds=timeout_seconds,
    )


NativeRepositoryCustody = Callable[
    [ProtectedGitPublicationRequest], Awaitable[RepositoryMetadataReceipt]
]


def build_native_uif_github_publisher(
    binding: GitHubPublisherExecutionBinding,
    requirements_source: UIFCheckRequirementsSource,
    transfer_custody: NativeRepositoryCustody,
):
    """Expose the exact accepted operation to the enrolled workspace owner.

    The owner callback must read back its existing exclusive transfer. This
    bridge never manufactures a custody receipt from filesystem metadata.
    """
    if not _valid_binding(binding) or not callable(transfer_custody):
        raise ValueError("Invalid native GitHub publisher binding")
    requirements = revision_bound_uif_requirements(requirements_source)

    async def publish(request: ProtectedGitPublicationRequest):
        if (type(request) is not ProtectedGitPublicationRequest
                or not callable(request.assert_current)
                or not _canonical_directory(request.workspace)
                or not request.workspace.is_relative_to(binding.workspace_root)
                or request.workspace == binding.workspace_root):
            raise ValueError("Native GitHub publisher workspace is not enrolled")
        await requirements(request)
        await request.assert_current()

        async def custody(workspace: Path):
            if workspace != request.workspace:
                raise ValueError("Native GitHub publisher workspace changed")
            await request.assert_current()
            receipt = await transfer_custody(request)
            await request.assert_current()
            return receipt

        publisher = GitHubCliPublisher(bind_github_cli_executor(binding, custody), requirements)
        return await publisher(request)

    return publish
