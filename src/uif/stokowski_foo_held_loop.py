"""Bounded Native-loop bridge for a held UIF recovery observation.

The bridge is installed by the enrolled launcher.  It captures an existing
``MultiOrchestrator`` instance and its running event loop, then offers a
read-only foreign-thread observation.  It never dispatches, pauses, resumes,
or edits a Core object.
"""

import asyncio
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict
from functools import wraps
import threading

from .handoff_store import Hold, require


class HeldNativeLoop:
    """Read one stable held Native projection through its owning event loop."""

    def __init__(self, *, destination, installation_sha256, operation_sha256,
                 selection_sha256, verify_exclusion, read_custody):
        from .effect_authority import pinned_sha

        self.destination = destination
        self.installation_sha256 = pinned_sha(installation_sha256)
        self.operation_sha256 = pinned_sha(operation_sha256)
        self.selection_sha256 = pinned_sha(selection_sha256)
        require(callable(verify_exclusion) and callable(read_custody),
                'foo_held_loop_binding')
        self.verify_exclusion, self.read_custody = verify_exclusion, read_custody
        self.manager_type = self.manager = self.loop = self.sample = self.start = None
        self.thread_id = None
        self.lock = threading.Lock()

    def install(self, manager_type):
        """Chain the installed Core start method and capture its own loop."""
        from stokowski.orchestrator import MultiOrchestrator

        require(manager_type is MultiOrchestrator and self.manager_type is None
                and callable(getattr(manager_type, 'start', None))
                and not hasattr(manager_type, '_uif_held_native_loop'),
                'foo_held_loop_install')
        previous = manager_type.start
        bridge = self

        @wraps(previous)
        async def start(manager, *args, **kwargs):
            bridge._capture(manager, asyncio.get_running_loop(), manager_type)
            try:
                return await previous(manager, *args, **kwargs)
            finally:
                bridge._close(manager, asyncio.get_running_loop())

        self.manager_type, self.start = manager_type, start
        manager_type._uif_held_native_loop = self
        manager_type.start = start

    def _capture(self, manager, loop, manager_type):
        from .stokowski_foo_held_activity import bind_native_held_sample

        with self.lock:
            require(manager_type is self.manager_type
                    and getattr(manager_type, '_uif_held_native_loop', None) is self
                    and self.manager is None and self.loop is None
                    and loop.is_running(), 'foo_held_loop_capture')
            self.manager = manager
            self.loop = loop
            self.thread_id = threading.get_ident()
            self.sample = bind_native_held_sample(manager=manager, destination=self.destination,
                installation_sha256=self.installation_sha256, operation_sha256=self.operation_sha256,
                selection_sha256=self.selection_sha256, verify_exclusion=self.verify_exclusion)

    def _close(self, manager, loop):
        with self.lock:
            if self.manager is manager and self.loop is loop:
                self.manager = self.loop = self.sample = self.thread_id = None

    @staticmethod
    def _retry_rows(owner):
        from stokowski.models import RetryEntry

        retries = getattr(owner, 'retry_attempts', None)
        ids = getattr(owner, '_retained_startup_retry_ids', None)
        require(type(retries) is dict and type(ids) is frozenset and ids
                and ids == set(retries) and not getattr(owner, '_retry_timers', None),
                'foo_held_loop_retries')
        require(ids.isdisjoint(owner.claimed) and ids.isdisjoint(owner.running)
                and ids.isdisjoint(owner._tasks), 'foo_held_loop_retries')
        rows = []
        for issue_id in sorted(ids):
            retry = retries[issue_id]
            require(type(retry) is RetryEntry and retry.issue_id == issue_id
                    and type(retry.attempt) is int and retry.attempt > 0
                    and type(retry.due_at_ms) in (int, float) and retry.due_at_ms == 0
                    and retry.error == 'paused',
                    'foo_held_loop_retry')
            rows.append(dict(issue_id=issue_id, issue_identifier=retry.identifier,
                             attempt=retry.attempt, error=retry.error,
                             status=None, state_name=None, session_id=None))
        return tuple(rows)

    @staticmethod
    def _settled_rows(manager):
        rows = []
        for project, owner in sorted(manager.orchestrators.items()):
            for issue_id, attempt in sorted(owner.running.items()):
                if attempt.status == 'settling':
                    rows.append((project, issue_id, id(attempt), attempt.state_name,
                                 attempt.attempt, attempt.session_id))
        return tuple(rows)

    def _one(self):
        from .stokowski_foo_held_checkpoint import capture_foo_held_failed_checkpoint

        require(getattr(self.manager_type, '_uif_held_native_loop', None) is self
                and self.manager is not None
                and asyncio.get_running_loop() is self.loop
                and threading.get_ident() == self.thread_id
                and self.verify_exclusion() is True, 'foo_held_loop_changed')
        activity = self.sample()
        require(activity.active_workers == activity.active_writes == 0,
                'foo_held_loop_activity')
        owner = self.manager.orchestrators.get('UIF')
        require(owner is not None and owner.project_name == 'UIF', 'foo_held_loop_uif')
        failed = [(issue_id, item) for issue_id, item in owner.running.items()
                  if item.status == 'failed']
        require(len(failed) == 1, 'foo_held_loop_failed')
        issue_id, attempt = failed[0]
        checkpoint = capture_foo_held_failed_checkpoint(owner, project='UIF', issue_id=issue_id,
            issue_identifier=attempt.issue_identifier, read_custody=lambda: self.read_custody(issue_id),
            verify_exclusion=self.verify_exclusion)
        return activity, checkpoint, self._retry_rows(owner), self._settled_rows(self.manager)

    async def _read(self):
        first = self._one()
        second = self._one()
        def normalized(activity):
            value = asdict(activity)
            value['observed_at'] = 0
            return value
        require(normalized(first[0]) == normalized(second[0])
                and 0 <= second[0].observed_at - first[0].observed_at <= 2
                and first[1:3] == second[1:3] and first[3] == second[3]
                and self.verify_exclusion() is True,
                'foo_held_loop_changed')
        return first[:3]

    def read(self):
        """Read from another thread without running work in its caller loop."""
        with self.lock:
            loop, manager = self.loop, self.manager
        require(loop is not None and manager is not None and loop.is_running(),
                'foo_held_loop_unavailable')
        try:
            caller_loop = asyncio.get_running_loop()
        except RuntimeError:
            caller_loop = None
        require(caller_loop is not loop and threading.get_ident() != self.thread_id,
                'foo_held_loop_same_loop')
        reading = self._read()
        try:
            future = asyncio.run_coroutine_threadsafe(reading, loop)
        except RuntimeError as exc:
            reading.close()
            raise Hold('foo_held_loop_unavailable') from exc
        try:
            return future.result(timeout=2)
        except FutureTimeout as exc:
            future.cancel()
            raise Hold('foo_held_loop_timeout') from exc
        except (Hold, asyncio.CancelledError):
            raise
        except Exception as exc:
            raise Hold('foo_held_loop_unavailable') from exc
