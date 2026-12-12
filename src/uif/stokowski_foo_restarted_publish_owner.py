"""Join the Native readback listener to the registered owner and saved original.

No restoration, authority change, or scheduler wake is performed here. The
installer/Native owner must separately restore the exact original while new
intake is fenced before this observer can report success.
"""
import asyncio
from hashlib import sha256
import os
from pathlib import Path
import stat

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
                                     installer_uid, observe_native, observe_installer, timeout=4):
    """Return an unmounted ingress using Native's actual owner registration."""
    require(type(timeout) is int and 1 <= timeout <= 4, "restarted_publish_owner_timeout")

    def owner_for():
        return composition.ordinary_native_broker()._owner("UIF")

    async def capture(expected, owner, loop):
        require(asyncio.get_running_loop() is loop and owner_for() == (owner, loop)
                and owner.project_name == "UIF", "restarted_publish_owner_registration")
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
            return claim, decode(raw, limit=_LIMIT)

        claim, captured_record = await asyncio.to_thread(qualify)
        require(owner_for() == (owner, loop) and owner.running.get(expected.issue_id) is attempt
                and attempt.settlement_record is record and record == captured_record,
                "restarted_publish_owner_changed")
        return claim

    def verify(expected):
        require(type(expected) is ExpectedRestart, "restarted_publish_owner_locator")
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
        observe_installer=observe_installer, read_verified=verify, timeout=timeout)
