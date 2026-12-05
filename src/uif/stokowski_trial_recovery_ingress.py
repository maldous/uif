"""Fixed native owner ingress for the sealed UIF-1374 recovery original."""

import asyncio
import json
import re

from .stokowski_cloudflare.ordinary_owner_transport import _peer_equals, _read_deadline
from .stokowski_trial_unknown_recovery import OPERATION, RUN6

_DIAGNOSTICS = frozenset({
    "linear-issue-missing", "linear-scope-changed", "linear-state-changed",
    "linear-tracking-changed", "linear-marker-mismatch", "later-report-present",
    "owner-scope-mismatch", "original-owner-missing", "original-task-still-running",
    "in-memory-original-mismatch", "owner-changed-during-read", "pre-fence-checks-match",
})


def bind_trial_recovery_ingress(*, owner_uid, release_sha256, read_identity, recover=None, diagnose=None, operation_id=OPERATION):
    """Bind a protected peer to status or the single configured owner action.

    The existing owner transport provides the connected socket and the
    commissioned peer UID. This module does not open a listener or grant an
    operator role. Omit the recovery callback for a readback-only installation.
    """
    if (
        type(owner_uid) is not int or owner_uid < 0
        or not isinstance(release_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", release_sha256)
        or not callable(read_identity) or (recover is not None and not callable(recover))
        or (diagnose is not None and not callable(diagnose))
    ):
        raise ValueError("Recovery ingress lacks its commissioned owner binding")

    def receive(connection):
        _peer_equals(connection, owner_uid)
        raw = _read_deadline(connection, 4, limit=1024)
        request = json.loads(raw)
        if (
            type(request) is not dict or request.keys() != {"operation", "release_sha256", "action"}
            or request["operation"] != operation_id or request["release_sha256"] != release_sha256
            or request["action"] not in ("status", "recover")
        ):
            raise ValueError("Recovery ingress request does not match the sealed owner operation")
        return request["action"]

    async def handle(connection):
        action = await asyncio.to_thread(receive, connection)
        if action == "status":
            # The native owner reads its current task and exact held original.
            try:
                identity = await read_identity() is True
            except (OSError, ValueError, RuntimeError):
                if diagnose is None:
                    raise
                identity = False
            response = {
                "operation": operation_id, "release_sha256": release_sha256,
                "identity_matches": identity, "recovery_mounted": recover is not None,
            }
            if diagnose is not None:
                try:
                    reason = await asyncio.wait_for(diagnose(), timeout=20)
                except Exception:
                    reason = None
                if type(reason) is not str or reason not in _DIAGNOSTICS:
                    reason = "diagnostic-unavailable"
                elif reason == "pre-fence-checks-match" and not identity:
                    reason = "retained-identity-mismatch"
                response["diagnostic"] = reason
        elif recover is None:
            response = {"operation": operation_id, "accepted": False}
        else:
            response = {"operation": operation_id, "accepted": await recover(operation_id) is True}
        connection.settimeout(4)
        await asyncio.to_thread(connection.sendall, json.dumps(response, sort_keys=True).encode("ascii"))

    return handle


def bind_trial_live_recovery_ingress(*, owner, publication, owner_uid, release_sha256,
                                     expected_sha256, parse_tracking, authenticate_owner, read_identity, diagnose=None, original_spec=RUN6):
    """Compose the existing Core action into the owner-only transport."""
    from .stokowski_trial_unknown_recovery import bind_trial_unknown_owner_action

    recover = bind_trial_unknown_owner_action(
        owner, publication, expected_sha256, parse_tracking, authenticate_owner, original_spec=original_spec,
    )
    return bind_trial_recovery_ingress(
        owner_uid=owner_uid, release_sha256=release_sha256, read_identity=read_identity, recover=recover, diagnose=diagnose,
        operation_id=original_spec.operation,
    )


def install_trial_recovery_owner(orchestrator, publication, *, mount, owner_uid, release_sha256,
                                 expected_sha256, parse_tracking, authenticate_owner, read_identity, diagnose=None, original_spec=RUN6):
    """Mount the fixed action with the enrolled UIF owner's service lifetime."""
    from functools import wraps

    if not all(callable(callback) for callback in (mount, authenticate_owner, read_identity)):
        raise ValueError("Trial recovery has no protected owner mount")
    original_start = orchestrator.Orchestrator.start
    if getattr(original_start, "_uif1374_recovery_owner", False):
        raise ValueError("Trial recovery owner is already installed")

    @wraps(original_start)
    async def start(owner):
        if owner.project_name != "UIF":
            return await original_start(owner)

        async def identity():
            return await read_identity(owner)

        async def authenticate(operation, digest):
            return await authenticate_owner(owner, operation, digest)

        async def diagnose_owner():
            return await diagnose(owner)

        handler = bind_trial_live_recovery_ingress(
            owner=owner, publication=publication, owner_uid=owner_uid, release_sha256=release_sha256,
            expected_sha256=expected_sha256, parse_tracking=parse_tracking,
            authenticate_owner=authenticate, read_identity=identity,
            diagnose=diagnose_owner if diagnose is not None else None, original_spec=original_spec,
        )
        async with mount(handler):
            return await original_start(owner)

    start._uif1374_recovery_owner = True
    orchestrator.Orchestrator.start = start
