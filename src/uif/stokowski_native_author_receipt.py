"""Bounded local provenance for an existing native Git author turn.

This is a model-runner seam only.  It neither selects a workspace nor writes
source, checkpoints, settlements, or Git refs.  Core remains responsible for
those effects and for retaining a returned receipt with its original turn.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Awaitable, Callable, Iterable

from .native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from .provider_pool import ProviderRoute
from .stokowski_native_provider_runner import NativeStage


_PATH_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SHA1 = re.compile(r"[0-9a-f]{40}")
_COMMIT = _SHA1
_MODES = frozenset(("100644", "100755"))
_RECEIPT_SCHEMA = "uif.native-author-receipt/1"


@dataclass(frozen=True)
class AuthorFileState:
    path: str
    mode: str | None
    sha256: str | None
    git_blob: str | None


@dataclass(frozen=True)
class PreparedAuthorWorkspace:
    workspace: Path
    directory: tuple[int, int]
    stage: NativeStage
    turn: TurnKey
    route: ProviderRoute
    base_commit: str
    preimage: tuple[AuthorFileState, ...]
    max_file_bytes: int
    workspace_exclusive: bool
    sandbox_workspace_write: bool


@dataclass(frozen=True)
class AuthorCaptureAuthority:
    """Existing Core facts supplied at the runner boundary, never inferred here."""

    source_base_commit: str
    approved_paths: tuple[str, ...]
    operation: str
    workspace_exclusive: bool
    sandbox_workspace_write: bool
    workspace_directory: tuple[int, int] | None = None


@dataclass(frozen=True)
class NativeAuthorReceipt:
    """One child result and exactly its approved workspace postimages."""

    issue_id: str
    identifier: str
    scope_sha256: str
    stage: str
    role: str
    run: int
    attempt: int
    invocation: str
    route_id: str
    client: str
    model: str
    session_id: str
    route: ProviderRoute
    operation: str
    base_commit: str
    workspace_directory: tuple[int, int]
    preimage: tuple[AuthorFileState, ...]
    changed: tuple[AuthorFileState, ...]
    max_file_bytes: int
    workspace_exclusive: bool
    sandbox_workspace_write: bool


def encode_native_author_receipt(receipt: NativeAuthorReceipt) -> bytes:
    """Encode a retained receipt; Core owns its durability and effect binding."""
    if type(receipt) is not NativeAuthorReceipt or not _receipt_is_valid(
        receipt, receipt.route, receipt.operation, receipt.session_id,
    ):
        raise Unavailable("Native author receipt is invalid")
    value = {
        "schema": _RECEIPT_SCHEMA,
        "issue_id": receipt.issue_id, "identifier": receipt.identifier,
        "scope_sha256": receipt.scope_sha256, "stage": receipt.stage, "role": receipt.role,
        "run": receipt.run, "attempt": receipt.attempt, "invocation": receipt.invocation,
        "operation": receipt.operation, "session_id": receipt.session_id,
        "route": _route_projection(receipt.route), "base_commit": receipt.base_commit,
        "workspace_directory": list(receipt.workspace_directory),
        "preimage": [_state_projection(state) for state in receipt.preimage],
        "changed": [_state_projection(state) for state in receipt.changed],
        "max_file_bytes": receipt.max_file_bytes,
        "workspace_exclusive": receipt.workspace_exclusive,
        "sandbox_workspace_write": receipt.sandbox_workspace_write,
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def restore_native_author_receipt(
    raw: bytes,
    *,
    route: ProviderRoute,
    operation: str,
    session_id: str,
) -> NativeAuthorReceipt:
    """Restore only against separately validated route, operation, and session facts."""
    if (
        type(raw) is not bytes or not 0 < len(raw) <= 128 * 1024
        or type(route) is not ProviderRoute or not isinstance(operation, str) or not operation
        or not isinstance(session_id, str) or not session_id
    ):
        raise Unavailable("Native author receipt restore inputs are invalid")
    try:
        value = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        raise Unavailable("Native author receipt is not canonical JSON") from None
    expected = {
        "schema", "issue_id", "identifier", "scope_sha256", "stage", "role", "run", "attempt",
        "invocation", "operation", "session_id", "route", "base_commit", "workspace_directory",
        "preimage", "changed", "max_file_bytes", "workspace_exclusive", "sandbox_workspace_write",
    }
    if type(value) is not dict or set(value) != expected or value.get("schema") != _RECEIPT_SCHEMA:
        raise Unavailable("Native author receipt schema differs")
    if value["route"] != _route_projection(route) or value["operation"] != operation or value["session_id"] != session_id:
        raise Unavailable("Native author receipt external binding differs")
    try:
        directory = tuple(value["workspace_directory"])
        receipt = NativeAuthorReceipt(
            value["issue_id"], value["identifier"], value["scope_sha256"], value["stage"], value["role"],
            value["run"], value["attempt"], value["invocation"], route.route_id, route.client, route.model,
            session_id, route, operation, value["base_commit"], directory,
            tuple(_state_from_projection(item) for item in value["preimage"]),
            tuple(_state_from_projection(item) for item in value["changed"]), value["max_file_bytes"],
            value["workspace_exclusive"], value["sandbox_workspace_write"],
        )
    except (KeyError, TypeError, ValueError):
        raise Unavailable("Native author receipt fields are malformed") from None
    if not _receipt_is_valid(receipt, route, operation, session_id) or encode_native_author_receipt(receipt) != raw:
        raise Unavailable("Native author receipt is not a canonical exact binding")
    return receipt


async def prepare_author_workspace(
    workspace: Path,
    stage: NativeStage,
    turn: TurnKey,
    route: ProviderRoute,
    authority: AuthorCaptureAuthority,
    assert_current: Callable[[], Awaitable[None]],
    *,
    max_file_bytes: int,
) -> PreparedAuthorWorkspace:
    """Pin the clean, admitted local source before the one author child starts."""
    if (
        not isinstance(workspace, Path) or not workspace.is_absolute()
        or type(stage) is not NativeStage or type(turn) is not TurnKey
        or type(route) is not ProviderRoute or type(authority) is not AuthorCaptureAuthority
        or not callable(assert_current) or type(max_file_bytes) is not int
        or not 0 < max_file_bytes <= 25 * 1024 * 1024
        or (stage.stage, stage.role) != ("investigate", "author")
        or stage.workspace != workspace
        or (turn.issue_id, turn.stage, turn.run, turn.attempt, turn.runner, turn.model)
        != (stage.issue_id, stage.stage, stage.run, stage.attempt, route.client, route.model)
        or not isinstance(turn.invocation, str) or not re.fullmatch(r"[0-9a-f]{32}", turn.invocation)
        or "author" not in route.roles
        or stage.permission_mode not in {"auto", "workspace-write"}
        or authority.workspace_exclusive is not True or authority.sandbox_workspace_write is not True
        or authority.operation != turn.invocation or not _COMMIT.fullmatch(authority.source_base_commit)
    ):
        raise Unavailable("Native author provenance inputs are not exact")
    await assert_current()
    prepared = await asyncio.to_thread(
        _prepare_snapshot, workspace, stage, turn, route, authority, max_file_bytes,
    )
    await assert_current()
    return prepared


def _prepare_snapshot(
    workspace: Path,
    stage: NativeStage,
    turn: TurnKey,
    route: ProviderRoute,
    authority: AuthorCaptureAuthority,
    max_file_bytes: int,
) -> PreparedAuthorWorkspace:
    directory = _directory_identity(workspace)
    if directory is None:
        raise Unavailable("Native author workspace is unavailable")
    if authority.workspace_directory is not None and directory != authority.workspace_directory:
        raise Unavailable("Native author workspace differs from the granted checkout")
    paths = _approved_paths(authority.approved_paths)
    base = _required_git(workspace, "rev-parse", "HEAD^{commit}").strip()
    if base != authority.source_base_commit:
        raise Unavailable("Native author base commit is unavailable")
    # Core's later checkpoint stages all tracked and untracked product source,
    # so any pre-existing change would be indistinguishable from the child.
    if _git(workspace, "diff", "--quiet", "HEAD", "--") is None or _git(
        workspace, "diff", "--cached", "--quiet", "HEAD", "--",
    ) is None or _git(workspace, "ls-files", "--others", "--exclude-standard", "-z"):
        raise Unavailable("Native author workspace is not a clean source baseline")
    preimage = tuple(_same_base_state(workspace, directory, base, path, max_file_bytes) for path in paths)
    if authority.workspace_directory is not None and _directory_identity(workspace) != directory:
        raise Unavailable("Native author workspace changed during granted checkout capture")
    return PreparedAuthorWorkspace(
        workspace, directory, stage, turn, route, base, preimage, max_file_bytes,
        authority.workspace_exclusive, authority.sandbox_workspace_write,
    )


async def capture_author_postimage(
    prepared: PreparedAuthorWorkspace,
    result: ModelResult,
    assert_current: Callable[[], Awaitable[None]],
) -> NativeAuthorReceipt:
    """Read one completed author's changed postimages under existing custody."""
    try:
        if (
            type(prepared) is not PreparedAuthorWorkspace or type(result) is not ModelResult
            or not callable(assert_current) or result.turn != prepared.turn
            or not isinstance(result.session_id, str) or not result.session_id
        ):
            raise ValueError("Native author postimage result is not correlated")
        await assert_current()
        states = await asyncio.to_thread(_capture_postimage_states, prepared)
        await assert_current()
        changed = tuple(
            state for prior, state in zip(prepared.preimage, states) if state != prior
        )
        if not changed:
            raise ValueError("Native author did not change an approved source path")
        return NativeAuthorReceipt(
            prepared.stage.issue_id, prepared.stage.issue_identifier, prepared.stage.scope_sha256,
            prepared.stage.stage, prepared.stage.role, prepared.stage.run, prepared.stage.attempt,
            prepared.turn.invocation, prepared.route.route_id, prepared.route.client,
            prepared.route.model, result.session_id, prepared.route, prepared.turn.invocation,
            prepared.base_commit, prepared.directory, prepared.preimage, changed,
            prepared.max_file_bytes, prepared.workspace_exclusive, prepared.sandbox_workspace_write,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # A result exists: no post-result defect can safely be reported as a
        # pre-send denial or used to choose a replacement route.
        raise UnconfirmedTurn("Native author postimage outcome requires reconciliation") from exc


def _capture_postimage_states(prepared: PreparedAuthorWorkspace) -> tuple[AuthorFileState, ...]:
    if _directory_identity(prepared.workspace) != prepared.directory:
        raise Unavailable("Native author workspace identity changed")
    return tuple(
        _filesystem_state(prepared.workspace, prepared.directory, prior.path, prepared.max_file_bytes)
        for prior in prepared.preimage
    )


def verify_author_candidate(
    workspace: Path,
    stage: NativeStage,
    route: ProviderRoute,
    receipt: NativeAuthorReceipt,
    checkpoint: dict,
) -> None:
    """Require Core's candidate commit to contain exactly the retained postimages.

    This is intentionally synchronous for an already admitted review caller;
    a native async integration must invoke it through ``asyncio.to_thread``.
    """
    if (
        not isinstance(workspace, Path) or type(stage) is not NativeStage
        or type(route) is not ProviderRoute or type(receipt) is not NativeAuthorReceipt
        or type(checkpoint) is not dict or workspace != stage.workspace
        or (stage.stage, stage.role) != ("independent-review", "review")
        or stage.permission_mode != "plan"
        or (receipt.issue_id, receipt.identifier, receipt.scope_sha256, receipt.run)
        != (stage.issue_id, stage.issue_identifier, stage.scope_sha256, stage.run)
        or (receipt.stage, receipt.role) != ("investigate", "author")
        or not _receipt_is_valid(receipt, route, receipt.invocation, receipt.session_id)
        or checkpoint.get("repo") != route.repository
        or "author" not in route.roles
    ):
        raise Unavailable("Native author receipt does not match review custody")
    expected = {
        "issue": stage.issue_identifier, "issue_id": stage.issue_id,
        "state": "independent-review", "run": stage.run,
        "scope_sha256": stage.scope_sha256, "kind": "git",
        "repo": checkpoint.get("repo"), "base": checkpoint.get("base"),
        "candidate": checkpoint.get("candidate"), "branch": checkpoint.get("branch"),
        "invocation": checkpoint.get("invocation"),
        "integration_baseline": receipt.base_commit,
        "human_context_sha256": checkpoint.get("human_context_sha256"),
    }
    if checkpoint != expected or not (
        _COMMIT.fullmatch(receipt.base_commit)
        and _COMMIT.fullmatch(checkpoint["candidate"])
        and checkpoint["candidate"] != receipt.base_commit
        and isinstance(checkpoint["branch"], str) and checkpoint["branch"].startswith("stokowski/")
        and isinstance(checkpoint["invocation"], str) and re.fullmatch(r"[0-9a-f]{32}", checkpoint["invocation"])
        and isinstance(checkpoint["human_context_sha256"], str) and _SHA256.fullmatch(checkpoint["human_context_sha256"])
    ):
        raise Unavailable("Core candidate checkpoint is not exact")
    if _directory_identity(workspace) != receipt.workspace_directory:
        raise Unavailable("Native review workspace is unavailable")
    if (
        _required_git(workspace, "rev-parse", "HEAD^{commit}").strip() != checkpoint["candidate"]
        or _required_git(workspace, "branch", "--show-current").strip() != checkpoint["branch"]
    ):
        raise Unavailable("Native review workspace moved from the candidate")
    changed_paths = _required_git(workspace, "diff-tree", "--no-commit-id", "--no-renames", "--name-only", "-z",
                                  "-r", receipt.base_commit, checkpoint["candidate"])
    actual_paths = tuple(path for path in changed_paths.split("\0") if path)
    expected_paths = tuple(state.path for state in receipt.changed)
    if actual_paths != expected_paths or len(set(path.casefold() for path in actual_paths)) != len(actual_paths):
        raise Unavailable("Core candidate paths differ from the author receipt")
    for state in receipt.changed:
        if _tree_state(workspace, checkpoint["candidate"], state.path, receipt.max_file_bytes) != state:
            raise Unavailable("Core candidate postimage differs from the author receipt")
    for state in receipt.preimage:
        if _tree_state(workspace, receipt.base_commit, state.path, receipt.max_file_bytes) != state:
            raise Unavailable("Core candidate baseline differs from the author receipt")
        if state.path in {changed.path for changed in receipt.changed} and _tree_state(
            workspace, checkpoint["candidate"], state.path, receipt.max_file_bytes,
        ) == state:
            raise Unavailable("Core candidate retained an unchanged author postimage")


def _approved_paths(values: Iterable[str]) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)):
        raise Unavailable("Native approved paths are invalid")
    try:
        paths = tuple(values)
    except TypeError:
        raise Unavailable("Native approved paths are invalid") from None
    if not paths or len(paths) > 64 or tuple(sorted(paths)) != paths or len(set(paths)) != len(paths):
        raise Unavailable("Native approved paths are not canonical")
    if len({path.casefold() for path in paths if isinstance(path, str)}) != len(paths):
        raise Unavailable("Native approved paths have a case alias")
    for path in paths:
        if not isinstance(path, str) or not _safe_path(path):
            raise Unavailable("Native approved path is unsafe")
    return paths


def _route_projection(route: ProviderRoute) -> dict:
    return {
        "route_id": route.route_id, "provider": route.provider, "client": route.client,
        "model": route.model, "client_build_sha256": route.client_build_sha256,
        "account_sha256": route.account_sha256, "credential_epoch_sha256": route.credential_epoch_sha256,
        "adapter_route_sha256": route.adapter_route_sha256, "workspace_id": route.workspace_id,
        "project_id": route.project_id, "repository": route.repository, "roles": sorted(route.roles),
    }


def _state_projection(state: AuthorFileState) -> dict:
    return {"path": state.path, "mode": state.mode, "sha256": state.sha256, "git_blob": state.git_blob}


def _state_from_projection(value: object) -> AuthorFileState:
    if type(value) is not dict or set(value) != {"path", "mode", "sha256", "git_blob"}:
        raise ValueError("invalid author file state")
    return AuthorFileState(value["path"], value["mode"], value["sha256"], value["git_blob"])


def _receipt_is_valid(receipt: NativeAuthorReceipt, route: ProviderRoute, operation: str, session_id: str) -> bool:
    return (
        type(receipt) is NativeAuthorReceipt and type(route) is ProviderRoute
        and isinstance(receipt.issue_id, str) and bool(receipt.issue_id)
        and isinstance(receipt.identifier, str) and bool(receipt.identifier)
        and isinstance(receipt.scope_sha256, str) and _SHA256.fullmatch(receipt.scope_sha256)
        and (receipt.stage, receipt.role) == ("investigate", "author")
        and type(receipt.run) is int and receipt.run > 0
        and (receipt.route_id, receipt.client, receipt.model) == (route.route_id, route.client, route.model)
        and receipt.route == route and receipt.operation == operation == receipt.invocation
        and receipt.session_id == session_id and isinstance(receipt.session_id, str) and bool(receipt.session_id)
        and isinstance(receipt.invocation, str) and re.fullmatch(r"[0-9a-f]{32}", receipt.invocation)
        and type(receipt.attempt) is int and receipt.attempt >= 0
        and type(receipt.max_file_bytes) is int and 0 < receipt.max_file_bytes <= 25 * 1024 * 1024
        and type(receipt.workspace_directory) is tuple and len(receipt.workspace_directory) == 2
        and all(type(value) is int and value >= 0 for value in receipt.workspace_directory)
        and receipt.workspace_exclusive is True and receipt.sandbox_workspace_write is True
        and _COMMIT.fullmatch(receipt.base_commit)
        and _receipt_states_are_canonical(receipt.preimage)
        and _receipt_states_are_canonical(receipt.changed)
        and {state.path for state in receipt.changed} <= {state.path for state in receipt.preimage}
    )


def _safe_path(path: str) -> bool:
    parts = path.split("/")
    return bool(parts) and all(
        _PATH_PART.fullmatch(part) and part not in {".git", ".stokowski", "node_modules"}
        for part in parts
    )


def _receipt_states_are_canonical(states: tuple[AuthorFileState, ...]) -> bool:
    return (
        bool(states) and tuple(sorted(state.path for state in states)) == tuple(state.path for state in states)
        and len({state.path for state in states}) == len(states)
        and len({state.path.casefold() for state in states}) == len(states)
        and all(
            type(state) is AuthorFileState and _safe_path(state.path)
            and ((state.mode, state.sha256, state.git_blob) == (None, None, None)
                 or (state.mode in _MODES and isinstance(state.sha256, str) and _SHA256.fullmatch(state.sha256)
                     and isinstance(state.git_blob, str) and _SHA1.fullmatch(state.git_blob)))
            for state in states
        )
    )


def _directory_identity(path: Path) -> tuple[int, int] | None:
    try:
        details = path.stat(follow_symlinks=False)
    except OSError:
        return None
    return (details.st_dev, details.st_ino) if stat.S_ISDIR(details.st_mode) else None


def _filesystem_state(root: Path, expected_directory: tuple[int, int], path: str, limit: int) -> AuthorFileState:
    parent = _open_root(root, expected_directory)
    try:
        parts = path.split("/")
        for part in parts[:-1]:
            try:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            except FileNotFoundError:
                return AuthorFileState(path, None, None, None)
            except OSError as exc:
                raise Unavailable("Native author source path is unsafe") from exc
            os.close(parent)
            parent = child
        try:
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        except FileNotFoundError:
            return AuthorFileState(path, None, None, None)
        except OSError as exc:
            raise Unavailable("Native author source path is unsafe") from exc
        try:
            details = os.fstat(fd)
            if not stat.S_ISREG(details.st_mode) or details.st_size > limit:
                raise Unavailable("Native author source path is not a bounded regular file")
            data = bytearray()
            while len(data) <= details.st_size:
                block = os.read(fd, min(65536, details.st_size + 1 - len(data)))
                if not block:
                    break
                data.extend(block)
            after = os.fstat(fd)
            if (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (
                details.st_dev, details.st_ino, details.st_size, details.st_mtime_ns, details.st_ctime_ns,
            ) or len(data) != details.st_size:
                raise Unavailable("Native author source path changed during read")
            raw = bytes(data)
            mode = "100755" if details.st_mode & 0o111 else "100644"
            return AuthorFileState(path, mode, hashlib.sha256(raw).hexdigest(), _git_blob(raw))
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def _same_base_state(workspace: Path, directory: tuple[int, int], base: str, path: str, limit: int) -> AuthorFileState:
    current = _filesystem_state(workspace, directory, path, limit)
    tree = _tree_state(workspace, base, path)
    if current != tree:
        raise Unavailable("Native author source preimage differs from the approved base")
    return current


def _open_root(path: Path, expected: tuple[int, int]) -> int:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise Unavailable("Native author workspace is unavailable") from exc
    details = os.fstat(fd)
    if not stat.S_ISDIR(details.st_mode) or (details.st_dev, details.st_ino) != expected:
        os.close(fd)
        raise Unavailable("Native author workspace identity changed")
    return fd


def _tree_state(workspace: Path, commit: str, path: str, limit: int = 25 * 1024 * 1024) -> AuthorFileState:
    raw = _git(workspace, "ls-tree", "-z", commit, "--", path)
    if not raw:
        return AuthorFileState(path, None, None, None)
    fields = raw.rstrip("\0").split("\t", 1)
    if len(fields) != 2:
        raise Unavailable("Native Git tree record is malformed")
    details, recorded_path = fields
    fields = details.split(" ")
    if len(fields) != 3 or recorded_path != path or fields[1] != "blob" or fields[0] not in _MODES or not _SHA1.fullmatch(fields[2]):
        raise Unavailable("Native Git tree path is unsafe")
    try:
        size = _required_git(workspace, "cat-file", "-s", fields[2]).strip()
        if not size.isdecimal() or int(size) > limit:
            raise Unavailable("Native Git tree path exceeds the author receipt bound")
        data = _git_bytes(workspace, "cat-file", "blob", fields[2])
    except Unavailable:
        raise
    return AuthorFileState(path, fields[0], hashlib.sha256(data).hexdigest(), fields[2])


def _git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def _git(path: Path, *args: str) -> str | None:
    completed = _git_process(path, *args)
    if completed.returncode == 0:
        return completed.stdout.decode("utf-8")
    if args[:2] in (("diff", "--quiet"), ("diff", "--cached")) and completed.returncode == 1:
        return None
    raise Unavailable("Native Git provenance observation failed")


def _required_git(path: Path, *args: str) -> str:
    value = _git(path, *args)
    if value is None:
        raise Unavailable("Native Git provenance observation failed")
    return value


def _git_bytes(path: Path, *args: str) -> bytes:
    completed = _git_process(path, *args)
    if completed.returncode:
        raise Unavailable("Native Git provenance observation failed")
    return completed.stdout


def _git_process(path: Path, *args: str):
    import subprocess
    return subprocess.run(
        ["/usr/bin/git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args],
        cwd=path,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_GLOBAL": "/dev/null",
             "GIT_CONFIG_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
             "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=False,
    )
