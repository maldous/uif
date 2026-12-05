"""Normal protected Git/GitHub CLI port for one native publication operation.

Every process invocation is supplied by the enrolled runtime.  This module
passes no credentials, environment overrides, proxy settings, shell text, or
admin/force options.  A write is attempted at most once per call and is always
followed by an exact authenticated read.  Core's later ``observe`` and
``canonical`` calls remain the authoritative settlement boundary.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
from typing import Awaitable, Callable

from .native_model_adapter import Unavailable, UnconfirmedTurn
from .stokowski_native_git_publisher import (
    ProtectedGitPublicationReceipt,
    ProtectedGitPublicationRequest,
    validated_git_publication_binding,
)


_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_PR_FIELDS = (
    "number,url,state,headRefOid,headRefName,baseRefName,headRepository"
)
_HEALTH_FIELDS = (
    "number,url,state,isDraft,headRefOid,headRefName,baseRefName,"
    "headRepository,mergeable,mergeStateStatus,reviewDecision,"
    "autoMergeRequest"
)
_OUTPUT_LIMIT = 2 * 1024 * 1024
_CHECK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:/()\[\]-]{0,127}")
_APP_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")
_PENDING_CHECK_STATES = {
    "queued", "in_progress", "waiting", "requested", "pending",
}


@dataclass(frozen=True)
class CliCommand:
    """One argv-only process request; the executor supplies enrolled auth."""

    argv: tuple[str, ...]
    cwd: Path
    timeout_seconds: int


@dataclass(frozen=True)
class CliResult:
    """Captured terminal process result from the injected executor."""

    started: bool
    returncode: int | None
    stdout: str
    stderr: str = ""


CliExecutor = Callable[[CliCommand], Awaitable[CliResult]]
Pause = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class RequiredCheck:
    """One existing repository acceptance check and its trusted GitHub App."""

    name: str
    app_slug: str


@dataclass(frozen=True)
class RequiredChecks:
    """Installed repository requirements bound to this exact candidate."""

    repo: str
    base: str
    candidate: str
    checks: tuple[RequiredCheck, ...]


CheckRequirements = Callable[
    [ProtectedGitPublicationRequest], Awaitable[RequiredChecks]
]


@dataclass(frozen=True)
class _Remote:
    state: str
    pr_url: str | None


def _json(raw: str) -> object:
    try:
        return json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("GitHub CLI returned malformed JSON") from exc


def _pr_url(repo: str, number: object) -> str:
    if type(number) is not int or number <= 0:
        raise ValueError("GitHub PR number is invalid")
    return f"https://github.com/{repo}/pull/{number}"


def _exact_pr(pr: object, binding: dict) -> str:
    if type(pr) is not dict:
        raise ValueError("GitHub PR readback is not an object")
    url = _pr_url(binding["repo"], pr.get("number"))
    if (
        pr.get("url") != url
        or pr.get("headRefOid") != binding["candidate"]
        or pr.get("headRefName") != binding["branch"]
        or pr.get("baseRefName") != binding["base"]
        or (pr.get("headRepository") or {}).get("nameWithOwner") != binding["repo"]
    ):
        raise ValueError("GitHub PR does not match the accepted candidate")
    return url


def _not_regressed(validated: str, observed: str) -> None:
    progress = {"absent": 0, "branch-present": 1, "open": 2, "merged": 3}
    if validated not in progress or observed not in progress or progress[observed] < progress[validated]:
        raise ValueError("Remote publication state regressed after Core validation")


@dataclass(frozen=True)
class GitHubCliPublisher:
    """Publish one exact candidate through normal protected GitHub controls."""

    execute: CliExecutor
    requirements: CheckRequirements
    pause: Pause = asyncio.sleep
    poll_attempts: int = 20
    poll_interval_seconds: float = 30.0
    timeout_seconds: int = 60

    def _command(self, workspace: Path, *argv: str) -> CliCommand:
        return CliCommand(tuple(argv), workspace, self.timeout_seconds)

    async def _read(self, command: CliCommand) -> str:
        result = await self.execute(command)
        if (
            type(result) is not CliResult
            or result.started is not True
            or type(result.returncode) is not int
            or result.returncode != 0
            or type(result.stdout) is not str
            or type(result.stderr) is not str
            or len(result.stdout.encode()) > _OUTPUT_LIMIT
        ):
            raise ValueError("Authenticated CLI readback is unavailable")
        return result.stdout.strip()

    async def _write(self, command: CliCommand) -> bool:
        """Return False only for the executor's positive no-start receipt."""
        try:
            result = await self.execute(command)
        except Exception:
            # The process might have reached the destination.  The caller must
            # now use the exact readback and may never infer absence as retry
            # permission for this active sender.
            return True
        if type(result) is not CliResult or type(result.started) is not bool:
            return True
        if result.started is False:
            return False
        if (
            result.returncode is not None and type(result.returncode) is not int
            or type(result.stdout) is not str
            or type(result.stderr) is not str
        ):
            return True
        # A zero/non-zero/unknown terminal result is only a hint.  The caller
        # must perform the same exact remote readback before continuing.
        return True

    async def _local(self, request: ProtectedGitPublicationRequest) -> None:
        b = request.binding
        workspace = request.workspace
        reads = (
            (("git", "rev-parse", "HEAD"), b.candidate),
            (("git", "branch", "--show-current"), b.branch),
            (("git", "status", "--porcelain", "--untracked-files=all", "--", ".", ":!.stokowski"), ""),
        )
        for argv, expected in reads:
            if await self._read(self._command(workspace, *argv)) != expected:
                raise ValueError("Local accepted candidate or publication remote changed")
        trusted = f"https://github.com/{b.repo}.git"
        for argv in (
            ("git", "remote", "get-url", "--all", "origin"),
            ("git", "remote", "get-url", "--push", "--all", "origin"),
        ):
            urls = (await self._read(self._command(workspace, *argv))).splitlines()
            if urls != [trusted]:
                raise ValueError("Publication fetch/push remote is not one exact trusted URL")

    async def _observe(self, request: ProtectedGitPublicationRequest) -> _Remote:
        b = asdict(request.binding)
        workspace = request.workspace
        refs = _json(await self._read(self._command(
            workspace, "gh", "api",
            f"repos/{b['repo']}/git/matching-refs/heads/{b['branch']}",
        )))
        if type(refs) is not list:
            raise ValueError("Exact remote branch readback is unavailable")
        refs = [ref for ref in refs if type(ref) is dict and ref.get("ref") == "refs/heads/" + b["branch"]]
        if (
            len(refs) > 1
            or refs and (refs[0].get("object") or {}).get("sha") != b["candidate"]
        ):
            raise ValueError("Remote publication candidate drifted")

        prs = _json(await self._read(self._command(
            workspace, "gh", "pr", "list", "--repo", b["repo"],
            "--head", b["branch"], "--state", "all", "--limit", "100",
            "--json", _PR_FIELDS,
        )))
        if type(prs) is not list or len(prs) > 1:
            raise ValueError("Original PR outcome is ambiguous")
        if not prs:
            return _Remote("branch-present" if refs else "absent", None)
        url = _exact_pr(prs[0], b)
        if prs[0].get("state") == "MERGED":
            return _Remote("merged", url)
        if prs[0].get("state") == "OPEN" and refs:
            return _Remote("open", url)
        raise ValueError("Original PR is closed or its branch is unavailable")

    async def _health(self, request: ProtectedGitPublicationRequest, url: str) -> dict:
        b = asdict(request.binding)
        last = None
        for index in range(self.poll_attempts):
            value = _json(await self._read(self._command(
                request.workspace, "gh", "pr", "view", url, "--repo", b["repo"],
                "--json", _HEALTH_FIELDS,
            )))
            _exact_pr(value, b)
            if value.get("state") == "MERGED":
                return value
            if (
                value.get("state") != "OPEN"
                or value.get("isDraft") is not False
                or value.get("mergeable") not in {"MERGEABLE", "UNKNOWN", "CONFLICTING"}
                or not isinstance(value.get("mergeStateStatus"), str)
                or not isinstance(value.get("reviewDecision"), str)
                or value.get("autoMergeRequest") is not None
                and type(value.get("autoMergeRequest")) is not dict
            ):
                raise ValueError("GitHub branch requirements/PR health readback is invalid")
            last = value
            if value["mergeable"] != "UNKNOWN":
                break
            if index + 1 < self.poll_attempts:
                await self.pause(self.poll_interval_seconds)
        if last is None or last.get("mergeable") == "UNKNOWN":
            raise ValueError("GitHub has not resolved exact PR mergeability")
        if last["mergeable"] == "CONFLICTING":
            raise ValueError("Exact reviewed candidate conflicts with current integration")
        return last

    async def _merge_flags(self, request: ProtectedGitPublicationRequest) -> tuple[str, ...]:
        repo = request.binding.repo
        settings = _json(await self._read(self._command(
            request.workspace, "gh", "api", "--hostname", "github.com", "--method", "GET",
            f"repos/{repo}",
        )))
        if (
            type(settings) is not dict
            or settings.get("full_name") != repo
            or settings.get("allow_merge_commit") is not True
            or type(settings.get("allow_auto_merge")) is not bool
        ):
            raise ValueError("Exact repository merge settings are unavailable or disallow merge commits")
        return ("--auto", "--merge") if settings["allow_auto_merge"] else ("--merge",)

    async def _requirements(self, request: ProtectedGitPublicationRequest) -> RequiredChecks:
        try:
            value = await self.requirements(request)
        except Exception as exc:
            raise ValueError("Trusted repository check requirements are unavailable") from exc
        checks = value.checks if type(value) is RequiredChecks else None
        if (
            type(value) is not RequiredChecks
            or value.repo != request.binding.repo
            or value.base != request.binding.base
            or value.candidate != request.binding.candidate
            or type(checks) is not tuple
            or not checks
            or any(
                type(check) is not RequiredCheck
                or type(check.name) is not str
                or not _CHECK_NAME.fullmatch(check.name)
                or type(check.app_slug) is not str
                or not _APP_SLUG.fullmatch(check.app_slug)
                for check in checks
            )
            or len({(check.name, check.app_slug) for check in checks}) != len(checks)
        ):
            raise ValueError("Trusted repository check requirements are invalid")
        return value

    async def _accepted_checks(
        self, request: ProtectedGitPublicationRequest, required: RequiredChecks,
    ) -> bool:
        b = request.binding
        value = _json(await self._read(self._command(
            request.workspace, "gh", "api",
            (
                f"repos/{b.repo}/commits/{b.candidate}/check-runs"
                "?filter=latest&per_page=100"
            ),
        )))
        if (
            type(value) is not dict
            or type(value.get("total_count")) is not int
            or type(value.get("check_runs")) is not list
            or value["total_count"] != len(value["check_runs"])
            or value["total_count"] > 100
        ):
            raise ValueError("Exact-head GitHub check readback is incomplete")
        rows = value["check_runs"]
        pending = False
        for check in required.checks:
            matches = [
                row for row in rows
                if type(row) is dict
                and row.get("name") == check.name
                and type(row.get("app")) is dict
                and row["app"].get("slug") == check.app_slug
            ]
            if not matches:
                if any(
                    type(row) is dict and row.get("name") == check.name
                    for row in rows
                ):
                    raise ValueError("Existing required check has an untrusted identity")
                pending = True
                continue
            if len(matches) != 1 or matches[0].get("head_sha") != b.candidate:
                raise ValueError("Existing required acceptance check is ambiguous")
            status = matches[0].get("status")
            conclusion = matches[0].get("conclusion")
            if status == "completed":
                if conclusion != "success":
                    raise ValueError("Existing required acceptance check failed")
            elif status in _PENDING_CHECK_STATES and conclusion is None:
                pending = True
            else:
                raise ValueError("Existing required acceptance check is not successful")
        return not pending

    async def _wait_for_accepted_checks(
        self, request: ProtectedGitPublicationRequest, required: RequiredChecks,
    ) -> None:
        for index in range(self.poll_attempts):
            if await self._accepted_checks(request, required):
                return
            if index + 1 < self.poll_attempts:
                await self.pause(self.poll_interval_seconds)
        raise ValueError("Existing required acceptance checks did not finish in time")

    async def __call__(
        self, request: ProtectedGitPublicationRequest,
    ) -> ProtectedGitPublicationReceipt:
        effects = 0
        try:
            if (
                type(request) is not ProtectedGitPublicationRequest
                or not request.workspace.is_absolute()
                or validated_git_publication_binding(asdict(request.binding)) != request.binding
                or not _HEX32.fullmatch(request.operation)
                or not _HEX64.fullmatch(request.record_sha256)
                or request.observation not in {"absent", "branch-present", "open"}
                or not callable(request.assert_current)
                or not callable(self.execute)
                or not callable(self.requirements)
                or not callable(self.pause)
                or type(self.poll_attempts) is not int
                or not 1 <= self.poll_attempts <= 20
                or type(self.poll_interval_seconds) not in {int, float}
                or not 0 <= self.poll_interval_seconds <= 30
                or type(self.timeout_seconds) is not int
                or not 1 <= self.timeout_seconds <= 120
            ):
                raise ValueError("Protected GitHub publication request is invalid")

            await self._local(request)
            remote = await self._observe(request)
            _not_regressed(request.observation, remote.state)
            if remote.state == "merged":
                return ProtectedGitPublicationReceipt(
                    request.binding, request.operation, request.binding.candidate, remote.pr_url
                )

            required = await self._requirements(request)

            if remote.state == "absent":
                await request.assert_current()
                effects += 1
                started = await self._write(self._command(
                    request.workspace, "git", "push", "origin",
                    f"{request.binding.candidate}:refs/heads/{request.binding.branch}",
                ))
                if not started:
                    effects -= 1
                    raise ValueError("Protected push was positively refused before start")
                remote = await self._observe(request)
                if remote.state == "absent":
                    raise ValueError("Exact branch was not read back after protected push")
                if remote.state == "merged":
                    return ProtectedGitPublicationReceipt(
                        request.binding, request.operation, request.binding.candidate, remote.pr_url
                    )

            if remote.state == "branch-present":
                current_required = await self._requirements(request)
                if current_required != required:
                    raise ValueError(
                        "Trusted repository check requirements changed before PR creation"
                    )
                await request.assert_current()
                effects += 1
                started = await self._write(self._command(
                    request.workspace, "gh", "pr", "create", "--repo", request.binding.repo,
                    "--head", request.binding.branch, "--base", request.binding.base,
                    "--title", f"{request.binding.issue}: native reviewed candidate",
                    "--body", (
                        f"Publishes the exact independently reviewed candidate for "
                        f"{request.binding.issue}.\n\nNative operation: `{request.operation}`"
                    ),
                ))
                if not started:
                    effects -= 1
                    raise ValueError("Protected PR creation was positively refused before start")
                remote = await self._observe(request)
                if remote.state in {"absent", "branch-present"}:
                    raise ValueError("Exact PR was not read back after creation")
                if remote.state == "merged":
                    return ProtectedGitPublicationReceipt(
                        request.binding, request.operation, request.binding.candidate, remote.pr_url
                    )

            if remote.state != "open" or not remote.pr_url:
                raise ValueError("Exact open PR is unavailable for protected merge")
            health = await self._health(request, remote.pr_url)
            if health.get("state") == "MERGED":
                return ProtectedGitPublicationReceipt(
                    request.binding, request.operation, request.binding.candidate, remote.pr_url
                )

            # An existing auto-merge request is already an in-flight effect of
            # this registered operation.  Any later inability to prove its
            # acceptance checks must therefore reconcile, never invite replay.
            if health.get("autoMergeRequest") is not None:
                effects = max(effects, 1)

            fresh_required = await self._requirements(request)
            if fresh_required != required:
                raise ValueError("Trusted repository check requirements changed before merge")
            await self._wait_for_accepted_checks(request, fresh_required)
            final_required = await self._requirements(request)
            if final_required != required:
                raise ValueError("Trusted repository check requirements changed before merge")

            # Checks can take time. Preserve any original auto-merge that
            # became visible while waiting before choosing a write mode.
            if health.get("autoMergeRequest") is None:
                health = await self._health(request, remote.pr_url)
                if health.get("state") == "MERGED":
                    return ProtectedGitPublicationReceipt(
                        request.binding, request.operation, request.binding.candidate, remote.pr_url
                    )
            if health.get("autoMergeRequest") is None:
                merge_flags = await self._merge_flags(request)
                await request.assert_current()
                effects += 1
                started = await self._write(self._command(
                    request.workspace, "gh", "pr", "merge", remote.pr_url,
                    "--repo", request.binding.repo, *merge_flags,
                    "--match-head-commit", request.binding.candidate,
                ))
                if not started:
                    effects -= 1
                    raise ValueError("Protected merge was positively refused before start")
            else:
                effects = max(effects, 1)

            for index in range(self.poll_attempts):
                remote = await self._observe(request)
                if remote.state == "merged":
                    return ProtectedGitPublicationReceipt(
                        request.binding, request.operation, request.binding.candidate, remote.pr_url
                    )
                if remote.state != "open":
                    raise ValueError("Exact PR outcome changed after protected merge request")
                if index + 1 < self.poll_attempts:
                    await self.pause(self.poll_interval_seconds)
            raise ValueError("Protected merge did not reach terminal canonical readback")
        except UnconfirmedTurn:
            raise
        except Exception as exc:
            if effects:
                raise UnconfirmedTurn(
                    "Protected GitHub write requires same-operation reconciliation"
                ) from exc
            raise Unavailable("Protected GitHub publication was not invoked") from exc
