"""Protected plan-ready outbox. Notices never grant stage or issue authority."""
from dataclasses import asdict
from contextlib import AbstractContextManager
from collections.abc import Callable
import asyncio
import json
import os
from pathlib import Path
import re

from uif.stokowski_foo_plan_ready import Notice, ReadyWake, ReleasedSource, SelectedPlan, Selection, pin

SCHEMA = "uif.foo-plan-ready-notice/1"
_LIMIT = 8192
_LEAF = re.compile(r"[0-9a-f]{64}\.notice")

def _wire(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",",":")).encode("ascii")

def _locator(value: object) -> str:
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}",value):
        raise ValueError("Invalid project or issue locator")
    return value

def _record(notice: Notice) -> bytes:
    raw=_wire({"schema":SCHEMA, "notice":asdict(notice)})
    if len(raw)>_LIMIT:
        raise ValueError("Oversized notice")
    return raw

def _parse(name: str, raw: bytes) -> Notice:
    if len(raw)>_LIMIT:
        raise ValueError("Oversized notice")
    d=json.loads(raw)
    if type(d) is not dict or set(d)!={"schema","notice"} or d["schema"]!=SCHEMA:
        raise ValueError("Invalid plan-ready record")
    n=d["notice"]
    if type(n) is not dict or set(n)!={"release_operation","selection"}:
        raise ValueError("Invalid plan-ready notice")
    try:
        notice=Notice(n["release_operation"],Selection(**n["selection"]))
    except TypeError as e:
        raise ValueError("Invalid plan-ready selection") from e
    _locator(notice.selection.project)
    _locator(notice.selection.issue)
    if name!=notice.operation+".notice" or raw!=_record(notice):
        raise ValueError("Noncanonical notice or changed original")
    return notice

class ProtectedOutbox:
    """Shared leaves are rooted in one fixed enrolled owner's directory.

    Only the metadata owner writes; use the installed root-protected provisioning
    directory/file implementation. No requests may choose storage paths or UID.
    The optional directory adapter is dependency injection for detached fixtures.
    """
    def __init__(self, root: Path, *, enrolled_uid: int = 0,
                 directory: Callable[[Path, int], AbstractContextManager[int]] | None = None) -> None:
        from uif.stokowski_cloudflare.ordinary_provisioning import _protected_directory
        self.root=Path(root)
        if not self.root.is_absolute() or self.root==Path("/") or ".." in self.root.parts:
            raise ValueError("A dedicated absolute outbox directory is required")
        self.uid=enrolled_uid
        self.directory=_protected_directory if directory is None else directory

    def publish(self, notice: Notice) -> bool:
        from uif.stokowski_cloudflare.ordinary_provisioning import _publish_at
        if os.geteuid()!=self.uid:
            raise PermissionError("Only enrolled metadata owner may publish")
        name=notice.operation+".notice"
        raw=_record(notice)
        _parse(name,raw)
        with self.directory(self.root,self.uid) as fd:
            return _publish_at(fd,name,raw,self.uid)

    def names(self) -> tuple[str, ...]:
        with self.directory(self.root,self.uid) as fd:
            return tuple(sorted(n for n in os.listdir(fd) if _LEAF.fullmatch(n)))

    def read(self, name: str) -> Notice | None:
        from uif.stokowski_cloudflare.ordinary_provisioning import _read_record_at
        if not _LEAF.fullmatch(name):
            raise ValueError("Invalid notice leaf")
        with self.directory(self.root,self.uid) as fd:
            raw=_read_record_at(fd,name,self.uid)
        return None if raw is None else _parse(name,raw)

class PlanReadyPublisher:
    """Publish only after both selected approvals and exact release/source exist.

    An adoption hook or durable owner-side reconciliation invokes publish with
    a protected release operation and selector identities, not a caller-supplied
    approval body. selected() must check original policy/stage pins,
    authentication, canonical source and expiration under the enrolled owner.
    No effect on the old release; absence causes this separate notice to defer.
    """
    def __init__(self, selected: SelectedPlan, released_source: ReleasedSource,
                 outbox: ProtectedOutbox) -> None:
        self.selected=selected
        self.released_source=released_source
        self.outbox=outbox

    async def publish(self, release_operation: str, installation: str, project: str,
                      issue: str, scope: str) -> Notice | None:
        pin(release_operation); pin(installation); pin(scope)
        _locator(project); _locator(issue)
        current=await self.selected(project, issue, scope)
        if current is None:
            return None
        if type(current) is not Selection or (current.installation,current.project,current.issue,current.scope)!=(installation,project,issue,scope):
            raise ValueError("Selected policy differs from protected locator")
        async def unchanged() -> bool:
            return (await self.released_source(release_operation,installation,project)==current.source
                    and await self.selected(project,issue,scope)==current)
        if not await unchanged() or not await unchanged():
            return None
        notice=Notice(release_operation,current)
        # Same formation yields same key and bytes; immutable create-only leaf.
        await asyncio.to_thread(self.outbox.publish,notice)
        return notice

class PlanReadyReplay:
    """Read protected leaves, keep retryable notices, and let the consumer ack.

    Called by enrolled Native reconciliation as a sibling of the existing
    release drain, not in release/claim success. A bounded scan rotates through
    pending/acked/stale entries to avoid repeatedly starving later leaves.
    """
    def __init__(self, outbox: ProtectedOutbox, consumer: ReadyWake, *, batch: int = 32) -> None:
        if not 1<=batch<=64:
            raise ValueError("Outbox replay batch out of range")
        self.outbox=outbox
        self.consumer=consumer
        self.batch=batch
        self.cursor: str | None = None
        self.lock=asyncio.Lock()

    async def reconcile(self) -> int:
        from uif.handoff_store import Hold
        if self.lock.locked():
            return 0
        async with self.lock:
            names=await asyncio.to_thread(self.outbox.names)
            if not names:
                self.cursor: str | None = None
                return 0
            idx=next((i for i,n in enumerate(names) if self.cursor is None or n>self.cursor),0)
            order=names[idx:]+names[:idx]
            count=0
            for name in order[:self.batch]:
                self.cursor=name
                try:
                    notice=await asyncio.to_thread(self.outbox.read,name)
                    if notice is not None and await self.consumer.consume(notice):
                        count+=1
                except (Hold, OSError, ValueError):
                    # Foreign ownership, malformed leaves or temporary absence
                    # cannot become authority and cannot starve other notices.
                    continue
            return count
