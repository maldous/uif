"""Typed, non-authoritative records for waking already-enrolled Native intake."""
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

import asyncio
import hashlib
import json
import re

def pin(x: object) -> str:
    if not isinstance(x,str) or not re.fullmatch(r"[0-9a-f]{64}",x):
        raise ValueError("bad identity")
    return x

@dataclass(frozen=True)
class Selection:
    installation: str
    project: str
    issue: str
    scope: str
    source: str
    writable: str
    stages: str
    def __post_init__(self) -> None:
        for value in (self.installation,self.scope,self.source,self.writable,self.stages):
            pin(value)
        if not self.project or not self.issue:
            raise ValueError("missing scope")

@dataclass(frozen=True)
class Notice:
    release_operation: str
    selection: Selection
    def __post_init__(self) -> None:
        pin(self.release_operation)
    @property
    def operation(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self),sort_keys=True,separators=(",",":")).encode()).hexdigest()

SelectedPlan = Callable[[str, str, str], Awaitable[Selection | None]]
ReleasedSource = Callable[[str, str, str], Awaitable[str | None]]


class WakeJournal(Protocol):
    def delivered(self, key: str) -> bool: ...
    def ack(self, key: str) -> None: ...


class ReadyWake:
    """Consume protected, immutable plan-ready notices after release/source refresh.

    selected() must use enrolled Control's ordinary lookup and verify both exact
    live heads, unexpired grant and Native's canonical source. released_source()
    joins independently retained release+source refresh and rereads the selection.
    Paths, approvals and enrolment identities never originate from a notice.
    Acks record request acceptance, not execution. Pending remains on pause or
    missing inputs. Ambiguous crash before ack can safely request another scan:
    coalescing and existing issue claims guard duplicate work.
    """
    def __init__(self, selected: SelectedPlan, released_source: ReleasedSource,
                 can_wake: Callable[[], bool], request_wake: Callable[[str], bool],
                 journal: WakeJournal) -> None:
        self.selected=selected
        self.released_source=released_source
        self.can_wake=can_wake
        self.request_wake=request_wake
        self.journal=journal
        self.lock=asyncio.Lock()

    async def consume(self, notice: Notice) -> bool:
        if type(notice) is not Notice:
            raise ValueError("typed notice required")
        async with self.lock:
            key=notice.operation
            if self.journal.delivered(key):
                return True
            if not self.can_wake():
                return False
            expected=notice.selection
            if not await self._matches(notice):
                return False
            # Repeat both observations before asking the owner's loop to scan.
            if not await self._matches(notice) or not self.can_wake():
                return False
            # Adapter calls the enrolled owner's existing coalescing wake
            # synchronously, with same-loop pause/stop recheck, returning True
            # only when accepted. Missing/lost acknowledgement remains pending.
            if self.request_wake(expected.project) is not True:
                return False
            self.journal.ack(key)
            return True

    async def _matches(self, notice: Notice) -> bool:
        x=notice.selection
        observed=await self.released_source(notice.release_operation,x.installation,x.project)
        selected=await self.selected(x.project,x.issue,x.scope)
        return observed==x.source and selected==x

class NativeAckJournal:
    """Reuse the installed Native durable no-replace original storage.

    Private Native-owned directory, distinct from the root metadata outbox.
    Consumers must retry pending notices from that outbox; these are wake
    receipts only and never confer stage or issue authority.
    """
    def __init__(self, root: Path) -> None:
        self.root=Path(root)

    @staticmethod
    def _raw(key: str) -> bytes:
        from uif.handoff_store import wire
        return wire({"schema":"uif.foo-plan-ready-wake/1","operation":pin(key)})

    def delivered(self, key: str) -> bool:
        from uif.stokowski_cloudflare.native_composition import _handoff_directory,_retained_handoff_bytes
        expected=self._raw(key)
        with _handoff_directory(self.root) as fd:
            try:
                raw=_retained_handoff_bytes(fd,pin(key)+".delivered",256)
            except FileNotFoundError:
                return False
        if raw!=expected:
            raise ValueError("wake receipt mismatch")
        return True

    def ack(self, key: str) -> None:
        from uif.stokowski_cloudflare.native_composition import _retain_handoff_original
        _retain_handoff_original(self.root,pin(key)+".delivered",self._raw(key),256)
