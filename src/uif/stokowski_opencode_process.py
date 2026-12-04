"""Supervise one enrolled OpenCode CLI child without discovering configuration.

This adapter deliberately receives an immutable execution context from the
native owner.  It does not read a user's OpenCode files, inherited environment,
or credentials.  The caller supplies the exact working directory and complete
environment that were separately qualified for the selected ``OpenCodeCommand``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import signal
from typing import Awaitable, Callable

from .native_model_adapter import (
    OpenCodeCommand, OpenCodeProcess, opencode_agent, unique_opencode_json_object,
)


_ENVIRONMENT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_READ_SIZE = 64 * 1024


@dataclass(frozen=True)
class OpenCodeExecutionContext:
    """A complete, owner-supplied child-execution boundary.

    ``environment`` is a tuple rather than a mapping so this frozen value
    cannot be changed after the executor is reserved.  It is used as the full
    child environment; no parent environment is inherited.
    """

    cwd: Path
    uid: int
    environment: tuple[tuple[str, str], ...] = field(repr=False)
    stdout_limit_bytes: int
    stderr_limit_bytes: int
    terminate_grace_seconds: float
    sandbox_sha256: str | None = None


async def _capture(stream: asyncio.StreamReader, limit: int, overflow: asyncio.Event) -> bytes:
    value = bytearray()
    while True:
        block = await stream.read(_READ_SIZE)
        if not block:
            return bytes(value)
        remaining = limit - len(value)
        if remaining <= 0:
            overflow.set()
            return bytes(value)
        value.extend(block[:remaining])
        if len(block) > remaining:
            overflow.set()
            return bytes(value)


def _group_exists(group_id: int) -> bool:
    try:
        os.killpg(group_id, 0)
    except ProcessLookupError:
        return False
    return True


async def _stop(process: asyncio.subprocess.Process, group_id: int, grace_seconds: float) -> bool:
    """Stop only the dedicated process group created for this enrolled child."""
    if group_id != process.pid or group_id <= 0:
        return False
    try:
        os.killpg(group_id, signal.SIGTERM)
    except ProcessLookupError:
        return True
    if process.returncode is None:
        try:
            await asyncio.wait_for(process.wait(), timeout=grace_seconds)
        except asyncio.TimeoutError:
            pass
    # The direct child may already have exited while it left a descendant in
    # its dedicated group.  Let TERM take effect before escalating the same
    # known group; never signal a caller/parent process group.
    if _group_exists(group_id):
        await asyncio.sleep(grace_seconds)
    if _group_exists(group_id):
        try:
            os.killpg(group_id, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.returncode is None:
        await process.wait()
    return True


def _bounded_text(value: bytes, limit: int) -> tuple[str, bool]:
    """Decode only a valid bounded byte sequence; never expand diagnostics."""
    if len(value) > limit:
        return "", True
    try:
        return value.decode("utf-8", "strict"), False
    except UnicodeDecodeError:
        return "", True


def _diagnostic(value: bytes, note: str, limit: int) -> tuple[str, bool]:
    suffix = note.encode("utf-8", "strict")
    if value and suffix:
        value = value + b"\n" + suffix
    elif suffix:
        value = suffix
    value = value[:limit]
    return _bounded_text(value, limit)


def _early_process(context: object, *, started: bool, note: str) -> OpenCodeProcess:
    """Return an early outcome without allowing diagnostics to exceed a valid cap."""
    limit = getattr(context, "stderr_limit_bytes", None)
    if type(limit) is not int or not 0 < limit <= 1024 * 1024:
        limit = 0
    diagnostic, _invalid = _diagnostic(b"", note, limit)
    return OpenCodeProcess(started, None, "", diagnostic)


async def _stop_leader(process: asyncio.subprocess.Process, grace_seconds: float) -> None:
    """Conservative fallback if creating a dedicated group could not be verified."""
    if process.returncode is not None:
        return
    try:
        process.kill()
    except ProcessLookupError:
        return
    await asyncio.wait_for(process.wait(), timeout=grace_seconds)


def _text_note(existing: str, next_note: str) -> str:
    return existing or next_note


def _environment(context: OpenCodeExecutionContext) -> dict[str, str] | None:
    if (
        type(context) is not OpenCodeExecutionContext
        or not isinstance(context.cwd, Path)
        or not context.cwd.is_absolute()
        or not context.cwd.is_dir()
        or type(context.uid) is not int
        or context.uid != os.getuid() or context.uid != os.geteuid()
        or type(context.stdout_limit_bytes) is not int
        or type(context.stderr_limit_bytes) is not int
        or not 0 < context.stdout_limit_bytes <= 1024 * 1024
        or not 0 < context.stderr_limit_bytes <= 1024 * 1024
        or type(context.terminate_grace_seconds) not in (int, float)
        or isinstance(context.terminate_grace_seconds, bool)
        or not 0 < context.terminate_grace_seconds <= 30
        or type(context.environment) is not tuple
    ):
        return None
    values: dict[str, str] = {}
    for item in context.environment:
        if (
            type(item) is not tuple or len(item) != 2
            or type(item[0]) is not str or not _ENVIRONMENT_NAME.fullmatch(item[0])
            or type(item[1]) is not str or "\x00" in item[1]
            or item[0] in values
        ):
            return None
        values[item[0]] = item[1]
    return values


def _launch_pins_match(command: OpenCodeCommand, context: OpenCodeExecutionContext,
                       environment: dict[str, str]) -> bool:
    agent = opencode_agent(command.permission_mode)
    if (
        agent is None or not isinstance(command.workspace, Path)
        or command.workspace != context.cwd
        or len(command.argv) != 14 or not Path(command.argv[0]).is_absolute()
        or command.argv[1:6] != ("--standalone", "run", "--format", "json", "--model")
        or command.argv[6] != f"{command.provider_id}/{command.model}"
        or command.argv[7:13] != ("--agent", agent, "--title", "UIF native turn", "--archived", "--")
        or environment.get("OPENCODE_DISABLE_PROJECT_CONFIG") != "true"
        or any(name in environment for name in (
            "OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_PERMISSION",
        ))
    ):
        return False
    config_text = environment.get("OPENCODE_CONFIG_CONTENT")
    if config_text is None:
        return False
    try:
        if (context.cwd.resolve(strict=True) != context.cwd
                or sha256(config_text.encode()).hexdigest() != command.configuration_sha256):
            return False
        config = json.loads(config_text, object_pairs_hook=unique_opencode_json_object)
        permission = {
            "*": "deny", "read": "allow", "grep": "allow", "glob": "allow", "list": "allow",
        }
        if agent == "uif-workspace":
            permission["edit"] = "allow"
        selected = config["agent"][agent]
        if (selected["mode"] != "primary"
                or list(selected["permission"].items()) != list(permission.items())):
            return False
        binary = Path(command.argv[0])
        if not binary.is_file():
            return False
        with binary.open("rb") as executable:
            return file_digest(executable, "sha256").hexdigest() == command.binary_sha256
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        return False


def _writable_sandbox(command, context, environment):
    """Keep the credentialed child outside host state and Core metadata."""
    binary = Path("/usr/bin/bwrap")
    try:
        with binary.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != context.sandbox_sha256:
                return None
        for name in (".git", ".stokowski"):
            member = context.cwd / name
            if not member.is_dir() or member.is_symlink():
                return None
    except OSError:
        return None

    cwd = str(context.cwd)
    executable = command.argv[0]
    argv = [str(binary), "--unshare-user", "--unshare-pid", "--unshare-ipc",
            "--unshare-uts", "--as-pid-1", "--die-with-parent", "--cap-drop", "ALL",
            "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/tmp", "--dir", "/tmp/uif-home",
            "--ro-bind", "/etc/ssl/certs", "/etc/ssl/certs",
            "--ro-bind", "/etc/resolv.conf", "/etc/resolv.conf",
            "--ro-bind", executable, executable, "--bind", cwd, cwd]
    for name in (".git", ".stokowski"):
        member = str(context.cwd / name)
        argv.extend(("--ro-bind", member, member))
    env = dict(environment)
    env.update(HOME="/tmp/uif-home", PATH="/usr/bin:/bin",
               XDG_CONFIG_HOME="/tmp/uif-home/config",
               XDG_DATA_HOME="/tmp/uif-home/data",
               XDG_CACHE_HOME="/tmp/uif-home/cache",
               XDG_STATE_HOME="/tmp/uif-home/state")
    return (*argv, "--chdir", cwd, "--", *command.argv), env


async def execute_opencode_process(
    command: OpenCodeCommand, *, context: OpenCodeExecutionContext,
) -> OpenCodeProcess:
    """Execute exactly one supplied command and retain bounded child output.

    A construction failure proves no child started.  Once ``create_subprocess``
    succeeds, timeout, cancellation, output overflow and reader failures are
    all handled as started/uncertain outcomes.  This adapter never retries or
    selects another provider.
    """

    environment = _environment(context)
    if (
        type(command) is not OpenCodeCommand
        or not command.argv
        or any(type(argument) is not str or not argument or "\x00" in argument
               for argument in command.argv)
        or type(command.timeout_seconds) is not int
        or not 0 < command.timeout_seconds <= 3600
        or environment is None
    ):
        return _early_process(context, started=False, note="invalid enrolled process context")
    if not await asyncio.to_thread(_launch_pins_match, command, context, environment):
        return _early_process(context, started=False, note="enrolled OpenCode launch pins changed")
    argv = command.argv
    if command.permission_mode in {"auto", "workspace-write"}:
        isolated = await asyncio.to_thread(_writable_sandbox, command, context, environment)
        if isolated is None:
            return _early_process(context, started=False, note="writable workspace sandbox unavailable")
        argv, environment = isolated
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(context.cwd),
            env=environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        return _early_process(context, started=False, note=f"child did not start: {type(exc).__name__}")

    try:
        group_id = os.getpgid(process.pid)
    except OSError:
        await _stop_leader(process, context.terminate_grace_seconds)
        return _early_process(context, started=True, note="dedicated child group could not be verified")
    if group_id != process.pid:
        await _stop_leader(process, context.terminate_grace_seconds)
        return _early_process(context, started=True, note="child did not receive an enrolled unique process group")

    overflow = asyncio.Event()
    stdout_task = asyncio.create_task(_capture(process.stdout, context.stdout_limit_bytes, overflow))
    stderr_task = asyncio.create_task(_capture(process.stderr, context.stderr_limit_bytes, overflow))
    wait_task = asyncio.create_task(process.wait())
    overflow_task = asyncio.create_task(overflow.wait())
    returncode: int | None = None
    note = ""
    try:
        done, _pending = await asyncio.wait(
            {wait_task, overflow_task}, timeout=command.timeout_seconds,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if overflow_task in done and overflow.is_set():
            note = "child output exceeded retained bound"
            if not await _stop(process, group_id, context.terminate_grace_seconds):
                note = "enrolled child group could not be stopped"
        elif wait_task in done:
            returncode = wait_task.result()
            if _group_exists(group_id):
                note = "dedicated child group survived leader exit"
                returncode = None
                if not await _stop(process, group_id, context.terminate_grace_seconds):
                    note = "enrolled child group could not be stopped"
        else:
            note = "child timed out after start"
            if not await _stop(process, group_id, context.terminate_grace_seconds):
                note = "enrolled child group could not be stopped"
    except asyncio.CancelledError:
        await _stop(process, group_id, context.terminate_grace_seconds)
        raise
    except BaseException as exc:
        note = f"child supervision failed after start: {type(exc).__name__}"
        if not await _stop(process, group_id, context.terminate_grace_seconds):
            note = "enrolled child group could not be stopped"
    finally:
        overflow_task.cancel()
        await asyncio.gather(overflow_task, return_exceptions=True)
        if process.returncode is None:
            if not await _stop(process, group_id, context.terminate_grace_seconds):
                note = "enrolled child group could not be stopped"
        stdout, stderr = await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
        capture_failed = False
        if isinstance(stdout, BaseException):
            stdout = b""
            note = _text_note(note, "stdout capture failed after start")
            capture_failed = True
        if isinstance(stderr, BaseException):
            stderr = b""
            note = _text_note(note, "stderr capture failed after start")
            capture_failed = True
        if overflow.is_set():
            note = _text_note(note, "child output exceeded retained bound")
            capture_failed = True
            if not await _stop(process, group_id, context.terminate_grace_seconds):
                note = "enrolled child group could not be stopped"
    stdout_text, stdout_invalid = _bounded_text(stdout, context.stdout_limit_bytes)
    stderr_text, stderr_invalid = _diagnostic(stderr, note, context.stderr_limit_bytes)
    if stdout_invalid:
        note = _text_note(note, "stdout was not strict UTF-8")
    if stderr_invalid:
        note = _text_note(note, "stderr was not strict UTF-8")
        stderr_text, _ = _diagnostic(b"", note, context.stderr_limit_bytes)
    if stdout_invalid or stderr_invalid or capture_failed or overflow.is_set():
        returncode = None
    if returncode is None and not note and process.returncode is not None:
        returncode = process.returncode
    if note and not stderr_invalid:
        stderr_text, diagnostic_invalid = _diagnostic(stderr, note, context.stderr_limit_bytes)
        if diagnostic_invalid:
            returncode = None
            stderr_text, _ = _diagnostic(b"", "stderr was not strict UTF-8", context.stderr_limit_bytes)
    return OpenCodeProcess(True, returncode, stdout_text, stderr_text)


def supervised_opencode_executor(
    context: OpenCodeExecutionContext,
) -> Callable[[OpenCodeCommand], Awaitable[OpenCodeProcess]]:
    """Bind one immutable execution context for the enrolled sender."""

    if _environment(context) is None:
        raise ValueError("Invalid enrolled OpenCode execution context")

    async def execute(command: OpenCodeCommand) -> OpenCodeProcess:
        return await execute_opencode_process(command, context=context)

    return execute
