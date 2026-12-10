"""Keep the existing same-fence lease live during a long Stock Author RPC.

Only the enrolled writable Author invocation establishes this context. Receive
I/O may wait in a joined child task; authority checks and renewal are requested
by the original Native worker. No claim acquisition, replacement or expired
fence restoration is provided here. A failed live check leaves an accepted turn
to the existing Stock Author's UnconfirmedTurn handling.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from math import isfinite
import time

from .native_model_adapter import Unavailable
from .stokowski_native_author_receipt import PreparedAuthorWorkspace
from .stokowski_native_provider_runner import ModelCall
from .stokowski_native_stock_author import StockNativeAuthorPort
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission
from .stokowski_cloudflare.remote_authority import NativeAssignment
from .stokowski_cloudflare.shared_admission import NativeClaim


def _require(value, reason):
    if not value:
        raise Unavailable(reason)


async def _joined_read(callback):
    """Keep current()+resolver in one copied context and join a canceled read.

    current() installs the authenticated claim ContextVar used by the resolver.
    Running those two calls in separate to_thread contexts would lose that fact.
    """
    read = asyncio.create_task(asyncio.to_thread(callback))
    canceled = False
    while True:
        try:
            result = await asyncio.shield(read)
            break
        except asyncio.CancelledError:
            canceled = True
            if read.done():
                if not read.cancelled():
                    read.exception()
                raise
        except BaseException:
            if canceled:
                raise asyncio.CancelledError from None
            raise
    if canceled:
        raise asyncio.CancelledError
    return result


@dataclass
class _Heartbeat:
    composition: object
    port: StockNativeAuthorPort
    call: ModelCall
    prepared: PreparedAuthorWorkspace
    worker: asyncio.Task
    interval: float
    original: tuple | None = None
    due: float = 0

    def _snapshot(self):
        # This is the existing holder's current/renewal port. It rejects an
        # expired, changed or unverified original before returning a claim.
        claim = self.composition.current(self.call.stage.issue_id)
        admission = self.composition.resolve_writable_author_admission(claim)
        pair = self.composition._running.get()
        _require(pair is not None and len(pair) == 2, "Writable Author heartbeat lost its holder")
        grant, bound = pair
        _require(type(grant) is NativeAssignment and type(bound) is NativeClaim
                 and type(claim) is NativeClaim and type(admission) is WritableNativeAuthorAdmission,
                 "Writable Author heartbeat lacks an enrolled original")
        stage, prepared, route = self.call.stage, self.prepared, self.port.route
        _require(claim.project == admission.project == bound.project == "UIF"
                 and claim.attempt_id == bound.attempt_id
                 and grant.attempts == (claim.attempt_id,)
                 and claim.lease.fence == bound.lease.fence
                 and claim.lease.fence.scope == grant.scope
                 and claim.lease.fence.source == grant.source
                 and claim.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch
                 and admission.assignment == grant
                 and grant.scope.key.issue_id == stage.issue_id
                 and grant.scope_sha256 == stage.scope_sha256
                 and (grant.scope.key.workspace_id, grant.scope.key.project_id, grant.source.repository)
                    == (route.workspace_id, route.project_id, route.repository)
                 and admission.workspace == stage.workspace == prepared.workspace
                 and admission.workspace_directory == prepared.directory
                 and prepared.stage == stage and prepared.turn == self.call.turn
                 and prepared.route == route and prepared.base_commit == grant.source.head,
                 "Writable Author heartbeat original changed")
        identity = (grant, claim.project, claim.attempt_id, claim.lease.fence, admission)
        _require(self.original is None or self.original == identity,
                 "Writable Author heartbeat cannot substitute a fence or admission")
        remaining = claim.lease.expires_at - self.composition.remote.clock().timestamp()
        _require(remaining > 0, "Writable Author heartbeat cannot restore an expired lease")
        return identity, remaining

    async def beat(self):
        _require(asyncio.current_task() is self.worker and not self.worker.cancelling(),
                 "Writable Author heartbeat requires the original Native worker")
        await self.call.assert_current()
        identity, remaining = await _joined_read(self._snapshot)
        _require(asyncio.current_task() is self.worker and not self.worker.cancelling(),
                 "Writable Author heartbeat lost its Native worker")
        await self.call.assert_current()
        self.original = identity
        self.due = time.monotonic() + min(self.interval, max(0.01, remaining / 3))

    async def receive(self, rpc, original_receive):
        _require(asyncio.current_task() is self.worker,
                 "Writable Author receive changed its Native worker")
        if time.monotonic() >= self.due:
            await self.beat()
        pending = asyncio.create_task(original_receive(rpc))
        try:
            while True:
                done, _ = await asyncio.wait((pending,), timeout=max(0, self.due - time.monotonic()))
                if done:
                    return pending.result()
                await self.beat()
        finally:
            if not pending.done():
                pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)


def install_writable_stock_author_heartbeat(composition, *, interval_seconds=20):
    """Mount once from the protected Native delivery factory, before dispatch.

    This does not observe/renew anything at installation. The long writable
    Stock Author call must later prove its actual current task and registered
    retained admission. Short turns, metadata, Review and read-only senders
    retain their existing receive path.
    """
    from .stokowski_cloudflare.native_composition import NativeComposition
    from .stokowski_cloudflare.stock_codex import _StockRPC
    from . import stokowski_native_stock_author as stock_author

    _require(type(composition) is NativeComposition
             and callable(composition.current) and callable(composition.resolve_writable_author_admission)
             and type(interval_seconds) in (int, float) and isfinite(interval_seconds)
             and 0 < interval_seconds <= 30, "Expected the existing Native writable holder")
    installed = getattr(stock_author._author_result, "_uif_writable_heartbeat", None)
    if installed is not None:
        _require(installed == (composition, interval_seconds), "Writable heartbeat owner is already bound")
        return
    context = ContextVar("native_writable_stock_heartbeat", default=None)
    original_author, original_receive = stock_author._author_result, _StockRPC.receive

    @wraps(original_author)
    async def author(port, call, prepared, reservation):
        pair = composition._running.get()
        if (type(port) is not StockNativeAuthorPort or port.max_turn_seconds <= 60
                or type(call) is not ModelCall or call.stage.role != "author"
                or call.stage.permission_mode not in {"auto", "workspace-write"}
                or pair is None or len(pair) != 2 or type(pair[1]) is not NativeClaim
                or pair[1].project != "UIF"
                or getattr(composition, "_writable_author_runtime", None) is None):
            return await original_author(port, call, prepared, reservation)
        _require(type(prepared) is PreparedAuthorWorkspace and callable(call.assert_current)
                 and (port.route.provider, port.route.client, port.route.roles)
                    == ("codex", "codex", frozenset({"author"}))
                 and (call.stage.stage, call.stage.role) == ("investigate", "author"),
                 "Long Stock Author heartbeat lacks its prepared original")
        state = _Heartbeat(composition, port, call, prepared, asyncio.current_task(), interval_seconds)
        await state.beat()
        token = context.set(state)
        try:
            return await original_author(port, call, prepared, reservation)
        finally:
            context.reset(token)

    @wraps(original_receive)
    async def receive(rpc):
        state = context.get()
        return (await original_receive(rpc) if state is None
                else await state.receive(rpc, original_receive))

    author._uif_writable_heartbeat = (composition, interval_seconds)
    stock_author._author_result, _StockRPC.receive = author, receive
