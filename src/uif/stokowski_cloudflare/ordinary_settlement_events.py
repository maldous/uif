"""Loop-bound, no-write wake coalescing for one ordinary settlement.

This adapter deliberately schedules no new vendor work itself.  A completion
notification is not a verdict, a claim, or permission to settle.  The supplied
resolver may shield an existing same-owner vendor task, but it receives a
private, freshly validated notice only after the existing integration has
re-read the retained local notice and current active owner/attempt.
"""

import asyncio
import inspect
from dataclasses import dataclass

from ..effect_authority import ClaimFence, pinned_sha
from ..handoff_store import Hold, require
from ..quota_handoff import token
from .native_composition import OrdinaryCompletionSignal


def _signal(value):
    """Validate a locator without treating it as settlement evidence."""
    require(type(value) is OrdinaryCompletionSignal and type(value.fence) is ClaimFence,
            'ordinary_settlement_event_signal')
    token(value.project)
    token(value.attempt_id)
    require(type(value.run) is int and 0 < value.run <= 2**53 - 1,
            'ordinary_settlement_event_signal')
    for pin in (value.claim_request_id, value.grant_sha256, value.scope_sha256,
                value.completion_sha256):
        pinned_sha(pin)
    return value


@dataclass(frozen=True)
class CurrentNativeSettlement:
    """Private result of the existing retained-notice and owner-current read."""

    owner: object
    signal: OrdinaryCompletionSignal
    candidate: object = None


class NativeSettlementEventLoop:
    """Coalesce wakes for one pinned native owner and immutable completion.

    ``wake`` transfers only an already typed locator onto ``loop``.  It retains
    neither a history nor a deduplication set: one immutable signal and one
    pending bit are the entire event state.  ``resolve`` receives only a
    validated ``CurrentNativeSettlement`` and is where the owning runtime may
    await/shield a same-owner task, revalidate, and attach a successor task to
    its existing vendor custody.
    """

    def __init__(self, *, loop, owner, signal, observe_current, resolve, on_hold=None):
        require(isinstance(loop, asyncio.AbstractEventLoop) and owner is not None
                and callable(observe_current) and callable(resolve)
                and (on_hold is None or callable(on_hold)),
                'ordinary_settlement_event_binding')
        self._loop = loop
        self._owner = owner
        self._signal = _signal(signal)
        self._observe_current = observe_current
        self._resolve = resolve
        self._on_hold = on_hold or (lambda _error: None)
        self._pending = False
        self._queued_callbacks = 0
        self._task = None
        self._closed = False

    @property
    def signal(self):
        return self._signal

    def wake(self, signal):
        """Queue one no-write wake for the exact configured completion.

        A false result is a refusal: callers must not turn a different or
        changed attempt into a retry.  Duplicate valid wakes are accepted but
        coalesced by the loop.
        """
        try:
            accepted = _signal(signal) == self._signal and not self._closed
        except (Hold, TypeError, ValueError):
            accepted = False
        if not accepted:
            return False
        self._queued_callbacks += 1
        self._loop.call_soon_threadsafe(self._enqueue, signal)
        return True

    def close(self):
        """Deregister on owner shutdown without cancelling an active resolver."""
        self._closed = True
        self._pending = False

    async def wait_idle(self):
        """Test/support hook: wait until submitted wakes have been consumed."""
        while self._queued_callbacks or self._pending or self._task is not None:
            await asyncio.sleep(0)

    def _enqueue(self, signal):
        self._queued_callbacks -= 1
        if self._closed or signal != self._signal:
            return
        # A pending pass, including the one currently resolving, owns all
        # duplicates.  A wake during that pass leaves exactly one rerun bit.
        self._pending = True
        if self._task is None:
            self._task = self._loop.create_task(self._drain())

    def _current(self):
        current = self._observe_current(self._owner, self._signal)
        require(type(current) is CurrentNativeSettlement
                and current.owner is self._owner and current.signal == self._signal,
                'ordinary_settlement_event_current')
        return current

    async def _drain(self):
        try:
            while self._pending and not self._closed:
                # A wake from this point through the resolver sets one rerun.
                self._pending = False
                try:
                    current = self._current()
                    outcome = self._resolve(current)
                    if inspect.isawaitable(outcome):
                        await outcome
                except (Hold, OSError, RuntimeError, TypeError, ValueError) as error:
                    # The event never manufactures a fallback.  The existing
                    # reconciliation reader remains responsible for recovery.
                    self._on_hold(error)
        finally:
            self._task = None
            # A notifier may have queued a wake after the loop's last pending
            # check but before task teardown.  Preserve exactly one next pass.
            if self._pending and not self._closed:
                self._task = self._loop.create_task(self._drain())
