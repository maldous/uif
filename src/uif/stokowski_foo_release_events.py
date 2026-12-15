"""Deliver existing normal-release notices from Native reconciliation.

The notice names an operation. It is never evidence of authority release:
the enrolled refill handler independently re-reads the actual release.
"""
import asyncio
from contextlib import contextmanager
import fcntl
import stat
from dataclasses import asdict
import os
from pathlib import Path
import re
import time

from .effect_authority import ReleaseReceipt, pinned_sha
from .handoff_store import Hold, digest, require, wire
from .stokowski_cloudflare.native_composition import _handoff_directory, _retain_handoff_original
from .stokowski_native_terminal_settlement import NativeTerminalOriginal
from .stokowski_diagnostics import record_diagnostic


def _release_diagnostic(stage, outcome, reason, started, *, operation=None):
    """Best-effort bounded observation; never changes release or refill behavior."""
    try:
        record_diagnostic("native", stage, outcome, reason, started, operation=operation)
    except Exception:
        pass


async def finish_release_worker(func, *args):
    """Keep the release fence until the worker returns, even during task shutdown."""
    # The executor future is not an asyncio Task. A shutdown that cancels
    # every task therefore cannot cancel it; shield also prevents propagation.
    pending = asyncio.get_running_loop().run_in_executor(None, func, *args)
    try:
        return await asyncio.shield(pending)
    except asyncio.CancelledError:
        while not pending.done():
            try:
                await asyncio.shield(pending)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not pending.cancelled():
            pending.exception()
        raise


@contextmanager
def release_transition_lock(root, native_uid, *, exclusive):
    """The enrolled Native-owned event directory is the shared lock object."""
    require(isinstance(root, Path) and root.is_absolute() and root != Path("/")
            and ".." not in root.parts and type(native_uid) is int and native_uid > 0,
            "foo_release_transition_binding")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        def current():
            info = os.fstat(fd)
            require(root.resolve(strict=True) == root and os.path.samestat(root.lstat(), info)
                    and info.st_uid == native_uid and stat.S_IMODE(info.st_mode) == 0o700,
                    "foo_release_transition_custody")
            return fd

        current()
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise Hold("foo_release_transition_busy") from error
        current()
        yield current
        current()
    finally:
        os.close(fd)


class FooNativeReleaseEvents:
    def __init__(self, root, publication):
        require(isinstance(root, Path) and root.is_absolute() and callable(getattr(publication, "read", None)),
                "foo_release_event_binding")
        self._root = root
        self._publication = publication
        self._consume = None
        self._drain_lock = asyncio.Lock()
        self._handled = set()

    def subscribe(self, consume):
        require(callable(consume) and self._consume is None, "foo_release_event_consumer")
        self._consume = consume

    def record_retired(self, proof, receipt):
        require(type(receipt) is ReleaseReceipt and receipt.completion.accepted
                and receipt.completion.fence == proof.claim.lease.fence,
                "foo_release_event_receipt")
        row = self._publication.read(proof.workspace, Path(".stokowski/settlement.json"))
        require(type(row) is dict and row.get("phase") == "complete"
                and row.get("terminal_retired") is True and row.get("state") == "publish",
                "foo_release_event_retired")
        original = NativeTerminalOriginal(**row["native_terminal_original"])
        binding = proof.candidate.binding
        require((original.project, original.issue_id, original.issue_identifier, original.repository,
                 original.scope_sha256, original.candidate, original.run)
                == ("UIF", binding.issue_id, binding.issue, binding.repo, binding.scope_sha256,
                    binding.candidate, binding.run),
                "foo_release_event_original")
        name = original.operation + ".notice"
        _retain_handoff_original(self._root, name, wire({"terminal_operation": original.operation,
            "release_sha256": digest(asdict(receipt))}), 8192)

    def publication_transition(self, native_uid):
        return release_transition_lock(self._root, native_uid, exclusive=False)

    async def record_publication_intent(self, completion_sha256, request_sha256):
        """Commit intent under the release fence before touching Authority."""
        pin = pinned_sha(completion_sha256)
        await finish_release_worker(_retain_handoff_original, self._root, pin + ".release-intent",
            wire({"publication_completion_sha256": pin, "release_request_sha256":
                  pinned_sha(request_sha256)}), 8192)

    async def record_publication(self, proof, receipt, completion_sha256):
        """Write an existing release notice using the non-Linear completion digest."""
        from .effect_authority import pinned_sha

        started = time.monotonic()
        pin = pinned_sha(completion_sha256)
        require(type(receipt) is ReleaseReceipt and receipt.completion.accepted
                and receipt.completion.fence == proof.claim.lease.fence
                and receipt.completion.receipt_sha256 == pin,
                "foo_release_event_publication_receipt")
        await finish_release_worker(_retain_handoff_original, self._root, pin + ".notice",
            wire({"publication_completion_sha256": pin, "release_sha256": digest(asdict(receipt))}), 8192)
        _release_diagnostic("settlement", "observed", "release_notice_written", started,
                            operation=pin)

    def _pending(self):
        try:
            with _handoff_directory(self._root) as directory:
                names = os.listdir(directory)
        except FileNotFoundError:
            return ()
        markers = set(names)
        return tuple(name.removesuffix(".notice") for name in sorted(names)
                     if re.fullmatch(r"[0-9a-f]{64}\.notice", name)
                     and name.removesuffix(".notice") + ".delivered" not in markers)

    async def reconcile(self, owner):
        if (self._consume is None or owner.project_name != "UIF" or owner.pool is None
                or owner.pool.is_paused("UIF") or self._drain_lock.locked()):
            return
        async with self._drain_lock:
            for operation in await asyncio.to_thread(self._pending):
                if owner.pool.is_paused("UIF"):
                    return
                try:
                    started = time.monotonic()
                    if operation not in self._handled:
                        if await self._consume(operation) is not True:
                            continue
                        self._handled.add(operation)
                        _release_diagnostic("refill", "observed", "refill_wake_accepted", started,
                                            operation=operation)
                    await asyncio.to_thread(_retain_handoff_original, self._root,
                        operation + ".delivered", wire({"terminal_operation": operation}), 8192)
                    self._handled.discard(operation)
                except (Hold, OSError, ValueError):
                    # Retain the original and allow independently ready peers
                    # through. The existing owner reconciliation will retry.
                    continue
