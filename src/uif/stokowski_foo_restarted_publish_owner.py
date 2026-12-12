"""Join the Native readback listener to the registered owner and saved original.

The default route remains read-only. Only the separately selected restore
route can reopen a sealed original on paused Native.
"""
import asyncio
from hashlib import sha256
import os
from pathlib import Path
import stat

from .stokowski_foo_quiesce_owner import Quiesce, quiesce_verified_worker
from .handoff_store import decode, require
from .stokowski_normal_delivery_native import current_verified_delivery
from .stokowski_foo_restarted_publish_readback import ExpectedRestart, bind_restarted_publish_readback
from .stokowski_foo_restarted_publish_transport import bind_restarted_publish_ingress

_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
_LIMIT = 65536


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_ctime_ns, info.st_mtime_ns)


def read_restarted_publish_settlement(workspace, directory_identity, native_uid):
    """Read the fixed Native settlement member without following a symlink."""
    require(isinstance(workspace, Path) and workspace.is_absolute()
            and workspace.resolve(strict=True) == workspace, "restarted_publish_workspace")
    parent = os.open(workspace, _FLAGS | os.O_DIRECTORY)
    try:
        info = os.fstat(parent)
        require((info.st_dev, info.st_ino) == directory_identity and info.st_uid == native_uid,
                "restarted_publish_workspace")
        journal = os.open(".stokowski", _FLAGS | os.O_DIRECTORY, dir_fd=parent)
        try:
            directory = os.fstat(journal)
            require(directory.st_uid == native_uid and not directory.st_mode & 0o022,
                    "restarted_publish_journal")
            leaf = os.open("settlement.json", _FLAGS | os.O_NONBLOCK, dir_fd=journal)
            with os.fdopen(leaf, "rb") as stream:
                prior = os.fstat(stream.fileno())
                require(stat.S_ISREG(prior.st_mode) and prior.st_uid == native_uid
                        and prior.st_nlink == 1 and not prior.st_mode & 0o022
                        and 0 < prior.st_size <= _LIMIT, "restarted_publish_settlement_custody")
                raw = stream.read(_LIMIT + 1)
                current_workspace = workspace.lstat()
                require(len(raw) == prior.st_size and _identity(prior) ==
                        _identity(os.fstat(stream.fileno())) ==
                        _identity(os.stat("settlement.json", dir_fd=journal, follow_symlinks=False))
                        and _identity(directory) == _identity(
                            os.stat(".stokowski", dir_fd=parent, follow_symlinks=False))
                        and (current_workspace.st_dev, current_workspace.st_ino) == directory_identity,
                        "restarted_publish_settlement_changed")
                return raw
        finally:
            os.close(journal)
    finally:
        os.close(parent)


def bind_foo_restarted_publish_owner(*, composition, native_uid, installation_sha256,
                                     installer_uid, observe_native, observe_installer, timeout=4,
                                     restore=None, quiesce_fence=None, restart_pause=None):
    """Return an unmounted ingress using Native's actual owner registration."""
    require(type(timeout) is int and 1 <= timeout <= 4, "restarted_publish_owner_timeout")

    require(restore is None or asyncio.iscoroutinefunction(restore), "restarted_publish_restore_binding")
    restoring = set()

    def owner_for():
        return composition.ordinary_native_broker()._owner("UIF")

    async def capture(expected, owner, loop):
        require(asyncio.get_running_loop() is loop and owner_for() == (owner, loop)
                and owner.project_name == "UIF", "restarted_publish_owner_registration")
        if restore is not None:
            require(not restoring, "restarted_publish_restore_busy")
            restoring.add(expected.issue_id)
            try:
                await restore(expected, owner, loop)
            finally:
                restoring.discard(expected.issue_id)
        attempt = owner.running.get(expected.issue_id)
        record = getattr(attempt, "settlement_record", None)
        require(type(record) is dict and attempt.state_name == "publish"
                and (record.get("issue_id"), record.get("scope_sha256"), record.get("run"))
                == (expected.issue_id, expected.scope_sha256, expected.run),
                "restarted_publish_owner_original")

        def qualify():
            def current(issue_id):
                require(issue_id == expected.issue_id, "restarted_publish_owner_scope")
                return current_verified_delivery(composition, issue_id)

            pair = current(expected.issue_id)
            require(pair is not None, "restarted_publish_continuation_absent")
            proof, _ = pair

            def settlement(issue_id):
                require(issue_id == expected.issue_id, "restarted_publish_owner_scope")
                return read_restarted_publish_settlement(
                    proof.workspace, proof.workspace_directory, native_uid)

            claim = bind_restarted_publish_readback(observe_native=observe_native,
                read_settlement=settlement, read_current_delivery=current,
                now=lambda: composition.remote.clock().timestamp())(expected)
            raw = settlement(expected.issue_id)
            require(sha256(raw).hexdigest() == expected.checkpoint_sha256,
                    "restarted_publish_owner_changed")
            return claim, decode(raw, limit=_LIMIT), proof

        claim, captured_record, proof = await asyncio.to_thread(qualify)
        require(owner_for() == (owner, loop) and owner.running.get(expected.issue_id) is attempt
                and attempt.settlement_record is record and record == captured_record,
                "restarted_publish_owner_changed")
        if quiesce_fence is not None:
            enabled = restart_pause is not None and owner.pool.is_paused("UIF") is False
            quiesce_verified_worker(owner, attempt, expected, proof, quiesce_fence)
            if enabled:
                restart_pause.remember(expected)
        elif restart_pause is not None and restore is not None:
            restart_pause.restored(expected, owner, proof)
        return claim

    def verify(expected):
        require(type(expected) is (Quiesce if quiesce_fence is not None else ExpectedRestart), "restarted_publish_owner_locator")
        owner, loop = owner_for()
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        require(loop.is_running() and not loop.is_closed() and loop is not running,
                "restarted_publish_owner_loop")
        task = asyncio.run_coroutine_threadsafe(capture(expected, owner, loop), loop)
        try:
            return task.result(timeout=timeout)
        except TimeoutError:
            task.cancel()
            raise

    return bind_restarted_publish_ingress(installation_sha256=installation_sha256,
        native_uid=native_uid, installer_uid=installer_uid, observe_native=observe_native,
        observe_installer=observe_installer, read_verified=verify, timeout=timeout,
        restore=restore is not None, quiesce=quiesce_fence is not None)


def bind_paused_publish_restore(*, composition, publication, fence, native_uid, observe_native):
    """Restore an authenticated retained Control decision and Core settlement.

    Called only by the separate installer-authenticated restore ingress.
    Native's ordinary admission, dispatch, and unpause paths are never invoked.
    """
    from .stokowski_foo_publish_fence import PublishFence

    require(type(fence) is PublishFence, "restarted_publish_fence")

    async def restore(expected, owner, loop):
        def paused():
            require(asyncio.get_running_loop() is loop
                    and composition.ordinary_native_broker()._owner("UIF") == (owner, loop)
                    and owner.project_name == "UIF" and owner.pool.is_paused("UIF") is True,
                    "restarted_publish_intake_open")

        paused()
        key = expected.issue_id
        issue = await owner._ensure_linear_client().fetch_issue(key, owner.cfg.tracker.project_slug)
        paused()
        require(issue is not None and issue.id == key and publication.scope(issue) == expected.scope_sha256
                and key not in owner._pending_gates, "restarted_publish_live_issue")
        comments = await owner._publication_comments(key)
        paused()

        def validate(proof):
            binding = proof.candidate.binding
            require((binding.issue, binding.issue_id, binding.scope_sha256, binding.run)
                    == (issue.identifier, key, expected.scope_sha256, expected.run)
                    and fence.permits_restore(expected, proof), "restarted_publish_unsealed")

            def current(_):
                claim = composition.remote.read_claim("UIF", key, False)
                require(claim is not None and composition.remote.verify_claim(
                    composition.remote.identity, claim) is True, "restarted_publish_claim")
                return proof, claim

            def settlement(_):
                return read_restarted_publish_settlement(proof.workspace, proof.workspace_directory, native_uid)

            bind_restarted_publish_readback(observe_native=observe_native, read_settlement=settlement,
                read_current_delivery=current, now=lambda: composition.remote.clock().timestamp())(expected)
            raw = settlement(key)
            record = decode(raw, limit=_LIMIT)
            require(sha256(raw).hexdigest() == expected.checkpoint_sha256
                    and record.get("kind") == "worker" and record.get("identifier") == issue.identifier
                    and not record.get("attempted") and "native_terminal_original" not in record,
                    "restarted_publish_unqualified_checkpoint")
            return True

        def reopen():
            pair = current_verified_delivery(composition, key)
            if pair is None:
                reader = composition._normal_delivery_reader
                require(callable(reader), "restarted_publish_control_unavailable")
                reader(owner, issue, expected.scope_sha256, before_restore=validate)
                pair = current_verified_delivery(composition, key)
            require(pair is not None and validate(pair[0]), "restarted_publish_restore_unconfirmed")
            return pair[0]

        # Control and checkout verification must not block the owner loop.
        proof = await asyncio.to_thread(reopen)
        paused()
        require(owner._settlement_path(issue) == proof.workspace, "restarted_publish_core_workspace")
        if key not in owner.running:
            require(key not in owner.claimed and key not in owner._tasks
                    and key not in owner._issue_current_state and key not in owner._issue_state_runs,
                    "restarted_publish_core_conflict")
            # Core reconstructs its own RunAttempt. The paused publication
            # settlement adapter holds this task until ordinary resumption.
            await owner._resolve_current_state(issue, comments=comments)
        paused()
        attempt = owner.running.get(key)
        require(attempt is not None and attempt.status == "settling"
                and key in owner.claimed and owner._issue_current_state.get(key) == "publish"
                and owner._issue_state_runs.get(key) == expected.run,
                "restarted_publish_core_original")

    return restore


def bind_foo_publish_restart_routes(*, composition, publication, config, fence, native_unit, installer_unit,
                                    restart_pause=None):
    """Mount both messages on the enrolled Native root evidence listener."""
    from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
    from .stokowski_foo_restarted_publish_transport import _SCHEMA, _RESTORE, _QUIESCE

    native = bind_control_systemd_identity(native_unit)
    uid = config.native_workspace_endpoint.uid
    restore = bind_paused_publish_restore(composition=composition, publication=publication,
        native_uid=uid, fence=fence, observe_native=native)
    require(fence.installation_sha256 == config.installation_sha256, "restarted_publish_installation")
    args = dict(composition=composition, native_uid=uid, installation_sha256=config.installation_sha256,
                restart_pause=restart_pause,
                installer_uid=0, observe_native=native, observe_installer=bind_control_systemd_identity(installer_unit))
    routes = {_QUIESCE: bind_foo_restarted_publish_owner(**args, quiesce_fence=fence),
              _SCHEMA: bind_foo_restarted_publish_owner(**args),
              _RESTORE: bind_foo_restarted_publish_owner(**args, restore=restore)}

    def receive(peer, raw, record, previous, fallback):
        route = routes.get(record.get("schema")) if type(record) is dict and type(record.get("schema")) is str else None
        if route is None:
            return previous(peer, raw, record, fallback)
        route(peer, raw)
        return True

    return receive
