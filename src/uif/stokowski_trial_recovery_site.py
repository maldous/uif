"""Fixed owner socket for the retained UIF-1374 assessment."""

import asyncio
from contextlib import asynccontextmanager, suppress
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import stat

from .stokowski_trial_recovery_ingress import install_trial_recovery_owner
from .stokowski_trial_unknown_recovery import ISSUE_ID, RUN6, RUN7, RUN8, RUN9, RUN9_ORIGINAL, RUN10, RUN10_ORIGINAL, RUN11, RUN11_ORIGINAL, SCOPE_SHA256, inspect_trial_recovery, verified_provider_receipt

SOCKET = Path("/run/uif1374-native-recovery/owner.sock")
ORIGINAL = "9443ae43ad24ee33ce833fa6e488d558c0a2a6ec9640652b983c54ab60ed7992"
RUN7_ORIGINAL = "0f6204159af3484afb669fe715195c9bc1d6fed2badc635701c63905b224f345"


@asynccontextmanager
async def mount_owner_socket(handler):
    parent = SOCKET.parent.lstat()
    if (
        not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid()
        or stat.S_IMODE(parent.st_mode) != 0o700
    ):
        raise PermissionError("Recovery socket directory has wrong custody")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(SOCKET))
        created = SOCKET.lstat()
        try:
            SOCKET.chmod(0o600)
            listener.listen(2)
            listener.setblocking(False)

            async def accept():
                loop = asyncio.get_running_loop()
                while True:
                    connection, _ = await loop.sock_accept(listener)
                    with connection:
                        try:
                            await handler(connection)
                        except (OSError, ValueError, RuntimeError):
                            # A failed or uncertain request stays with the original.
                            continue

            task = asyncio.create_task(accept())
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        finally:
            current = SOCKET.lstat()
            if (current.st_dev, current.st_ino) == (created.st_dev, created.st_ino):
                SOCKET.unlink()


RUN8_ORIGINAL = "7b8d004ddc20c5d62c42f9995990fa3feec9c5122f975915f6f55e98fca488e3"


def bind_site_recovery(orchestrator, publication, release_digest, parse_tracking, *, original_spec=RUN6):
    """Use the active Core task and authenticated issue for all identity reads."""
    originals = {RUN6: ORIGINAL, RUN7: RUN7_ORIGINAL, RUN8: RUN8_ORIGINAL, RUN9: RUN9_ORIGINAL, RUN10: RUN10_ORIGINAL, RUN11: RUN11_ORIGINAL}
    if original_spec not in originals:
        raise ValueError("Unknown fixed recovery original")
    expected = originals[original_spec]

    async def read_identity(owner):
        issue = await owner._ensure_linear_client().fetch_issue(ISSUE_ID, owner.cfg.tracker.project_slug)
        attempt = owner.running.get(ISSUE_ID)
        old = owner._tasks.get(ISSUE_ID)
        if (
            issue is None or issue.id != ISSUE_ID or publication.scope(issue) != SCOPE_SHA256
            or attempt is None or old is None or not old.done() or ISSUE_ID not in owner.claimed
            or owner._issue_state_runs.get(ISSUE_ID) != original_spec.run
        ):
            return False
        try:
            directory = publication._open_scoped_directory(owner._settlement_path(issue), (".stokowski",))
            try:
                raw = publication._read_regular_bytes("settlement.json", dir_fd=directory, max_bytes=1048576)
            finally:
                os.close(directory)
        except (OSError, ValueError):
            return False
        if sha256(raw).hexdigest() != expected:
            return False
        row = json.loads(raw)
        return (
            row.get("phase") == "report-unknown" and row.get("run") == original_spec.run
            and row.get("provider_intent", {}).get("invocation") == original_spec.operation
            and owner.running.get(ISSUE_ID) is attempt and owner._tasks.get(ISSUE_ID) is old
        )

    async def authenticate(owner, operation, digest):
        if operation != original_spec.operation or digest != expected or not await read_identity(owner):
            return False
        try:
            verified_provider_receipt(original_spec)
        except (OSError, ValueError):
            return False
        return True

    async def diagnose(owner):
        issue = await owner._ensure_linear_client().fetch_issue(ISSUE_ID, owner.cfg.tracker.project_slug)
        if issue is None:
            return "linear-issue-missing"
        _, reason = await inspect_trial_recovery(owner, issue, publication, parse_tracking, original_spec=original_spec)
        return reason or "pre-fence-checks-match"

    install_trial_recovery_owner(
        orchestrator, publication, mount=mount_owner_socket, owner_uid=0, release_sha256=release_digest,
        expected_sha256=expected, parse_tracking=parse_tracking, authenticate_owner=authenticate,
        read_identity=read_identity, diagnose=diagnose, original_spec=original_spec,
    )
