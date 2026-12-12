"""Durably receive publisher wake locators from the enrolled Control owner."""
import asyncio
from dataclasses import asdict
import os
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _retain_handoff_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _ADMISSION, _notify, owner_ingress
from .stokowski_foo_normal_owner_package import FooAdmissionPublisherPorts
from .stokowski_foo_retirement_fence import shared_retirement_fence
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission

_SCHEMA = "uif.foo-admission-publisher-inbox/1"
_LIMIT = 8192


def bind_foo_publisher_notify(*, publisher_endpoint, control_uid, release_sha256, timeout=10):
    """Control-only advisory notification; acknowledgement is not publication."""
    release = pinned_sha(release_sha256)
    require(type(publisher_endpoint) is OwnerEndpoint and publisher_endpoint.uid == 0
            and type(control_uid) is int and control_uid > 0
            and type(timeout) is int and 1 <= timeout <= 60, "foo_publisher_notify_binding")

    def notify(hint):
        require(os.getuid() == os.geteuid() == control_uid
                and type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "foo_publisher_notify_scope")
        _notify(publisher_endpoint, release, _ADMISSION, hint, timeout)

    return notify


class FooAdmissionPublisherInbox:
    """One owner loop drains durable input; no scan of Linear or issue allowlist."""
    def __init__(self, *, root, publisher, control_uid, release_sha256):
        require(isinstance(root, Path) and root.is_absolute() and root != Path("/")
                and ".." not in root.parts and type(publisher) is FooAdmissionPublisherPorts
                and type(control_uid) is int and control_uid > 0, "foo_publisher_inbox_binding")
        self._root = root
        self._publisher = publisher
        self._control_uid = control_uid
        self._release = pinned_sha(release_sha256)
        self._loop = None
        self._ready = asyncio.Event()
        self._draining = asyncio.Lock()

    def _record(self, hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "foo_publisher_inbox_locator")
        return {"schema": _SCHEMA, "release_sha256": self._release, "hint": asdict(hint)}

    def retain(self, hint):
        require(os.getresuid() == (0, 0, 0), "foo_publisher_inbox_owner")
        record = self._record(hint)
        name = digest(record) + ".request"
        with shared_retirement_fence():
            _retain_handoff_original(self._root, name, wire(record), _LIMIT)
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._ready.set)

    def ingress(self):
        # The existing framed Unix protocol authenticates the Control UID.
        return owner_ingress(kind=_ADMISSION, native_uid=self._control_uid,
                             release_sha256=self._release, receive=self.retain)

    def _pending(self):
        try:
            with _handoff_directory(self._root) as fd:
                names = os.listdir(fd)
                known = set(names)
                rows = []
                for name in sorted(names):
                    if (not re.fullmatch(r"[0-9a-f]{64}\.request", name)
                            or name.removesuffix(".request") + ".published" in known):
                        continue
                    try:
                        raw = _retained_handoff_bytes(fd, name, _LIMIT)
                        record = decode(raw, limit=_LIMIT)
                        hint = OrdinaryAdmissionCandidate(**record["hint"])
                        require(record == self._record(hint) and raw == wire(record)
                                and name == digest(record) + ".request", "foo_publisher_inbox_original")
                        rows.append((name.removesuffix(".request"), hint))
                    except (Hold, OSError, KeyError, TypeError, ValueError):
                        continue  # Preserve the held original; do not affect another issue.
                return tuple(rows)
        except FileNotFoundError:
            return ()

    def _publish_original(self, operation, hint):
        with shared_retirement_fence():
            published = self._publisher.publish(hint)
            require(type(published) is WritableNativeAuthorAdmission
                    and (published.project, published.assignment.scope.key.issue_id,
                         published.assignment.scope_sha256)
                    == (hint.project, hint.issue_id, hint.scope_sha256), 'foo_publisher_inbox_receipt')
            _retain_handoff_original(self._root, operation + '.published',
                wire({'operation': operation, 'admission': digest(asdict(published) |
                    {'workspace': str(published.workspace)})}), _LIMIT)

    async def drain(self):
        require(os.getresuid() == (0, 0, 0), "foo_publisher_inbox_owner")
        async with self._draining:
            retry = False
            for operation, hint in await asyncio.to_thread(self._pending):
                # The worker owns the shared fence through the durable marker.
                # Keep the sole drainer until that worker has finished as well.
                worker = asyncio.create_task(asyncio.to_thread(self._publish_original, operation, hint))
                cancelled = False
                try:
                    while not worker.done():
                        try:
                            await asyncio.shield(worker)
                        except asyncio.CancelledError:
                            cancelled = True
                    worker.result()
                except Hold as error:
                    retry |= error.args == ('foo_retirement_fence_busy',)
                except OSError:
                    pass
                if cancelled:
                    raise asyncio.CancelledError
            if retry and self._loop is not None:
                self._loop.call_later(1, self._ready.set)

    async def run(self, stop):
        require(self._loop is None and isinstance(stop, asyncio.Event), "foo_publisher_inbox_loop")
        self._loop = asyncio.get_running_loop()
        self._ready.set()  # Recover prior notices before sleeping.
        halt = asyncio.create_task(stop.wait())
        try:
            while not stop.is_set():
                notice = asyncio.create_task(self._ready.wait())
                try:
                    await asyncio.wait((notice, halt), return_when=asyncio.FIRST_COMPLETED)
                finally:
                    notice.cancel()
                    await asyncio.gather(notice, return_exceptions=True)
                self._ready.clear()
                if not stop.is_set():
                    await self.drain()
        finally:
            self._loop = None
            halt.cancel()
            await asyncio.gather(halt, return_exceptions=True)
