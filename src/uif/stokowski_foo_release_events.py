"""Deliver existing normal-release notices from Native reconciliation.

The notice names an operation. It is never evidence of authority release:
the enrolled refill handler independently re-reads the actual release.
"""
import asyncio
from dataclasses import asdict
import os
from pathlib import Path
import re

from .effect_authority import ReleaseReceipt
from .handoff_store import Hold, digest, require, wire
from .stokowski_cloudflare.native_composition import _handoff_directory, _retain_handoff_original
from .stokowski_native_terminal_settlement import NativeTerminalOriginal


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

    async def record_publication(self, proof, receipt, completion_sha256):
        """Write an existing release notice using the non-Linear completion digest."""
        from .effect_authority import pinned_sha

        pin = pinned_sha(completion_sha256)
        require(type(receipt) is ReleaseReceipt and receipt.completion.accepted
                and receipt.completion.fence == proof.claim.lease.fence
                and receipt.completion.receipt_sha256 == pin,
                "foo_release_event_publication_receipt")
        await asyncio.to_thread(_retain_handoff_original, self._root, pin + ".notice",
            wire({"publication_completion_sha256": pin, "release_sha256": digest(asdict(receipt))}), 8192)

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
                    if operation not in self._handled:
                        if await self._consume(operation) is not True:
                            continue
                        self._handled.add(operation)
                    await asyncio.to_thread(_retain_handoff_original, self._root,
                        operation + ".delivered", wire({"terminal_operation": operation}), 8192)
                    self._handled.discard(operation)
                except (Hold, OSError, ValueError):
                    # Retain the original and allow independently ready peers
                    # through. The existing owner reconciliation will retry.
                    continue
