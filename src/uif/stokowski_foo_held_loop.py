"""Bounded Native-loop bridge for a held UIF recovery observation.

The bridge is installed by the enrolled launcher.  It captures an existing
``MultiOrchestrator`` instance and its running event loop, then offers a
read-only foreign-thread observation.  Its ordinary held path never dispatches or changes Core. A separately enrolled
forward bootstrap handoff can install the authenticated one-use resume owner.
"""

import asyncio
from dataclasses import asdict, dataclass, replace
from collections.abc import Callable
from functools import wraps
from hashlib import sha256
import os
from pathlib import Path
import threading

from .handoff_store import Hold, decode, digest, require, wire


def _settlement_pins(owner, attempt):
    """Compare the exact Core continuation with its private on-disk original."""
    from .stokowski_cloudflare.native_composition import _handoff_directory, _retained_handoff_bytes

    root = owner.cfg.workspace.resolved_root()
    require(isinstance(root, Path) and root.is_absolute(), 'foo_held_loop_settlement_root')
    workspace = root / attempt.issue_identifier
    limit = 512 * 1024
    with _handoff_directory(workspace) as work, _handoff_directory(workspace / '.stokowski') as fd:
        info = os.fstat(work)
        raw = _retained_handoff_bytes(fd, 'settlement.json', limit)
        record = decode(raw, limit=limit)
        require(wire(record) == wire(getattr(attempt, 'settlement_record', None))
                and record.get('issue_id') == attempt.issue_id
                and record.get('identifier') == attempt.issue_identifier
                and record.get('state') == attempt.state_name
                and record.get('session_id') == attempt.session_id
                and wire(record.get('attempt')) == wire(attempt.attempt)
                and record.get('phase') != 'complete', 'foo_held_loop_settlement_original')
        return dict(settlement_sha256=sha256(raw).hexdigest(),
                    workspace_sha256=digest(dict(path=str(workspace), device=info.st_dev, inode=info.st_ino)))


@dataclass(frozen=True)
class NativeResumeHandoff:
    """Protected launch-time capability for the forward bootstrap reader only.

    The activity factory must provide an actual owner-loop accounted reader
    supporting both all-paused and UIF-only resumed states. The ordinary held
    sample is deliberately not reused because it requires every lane paused.
    """
    enrollment_path: Path
    enrollment_sha256: str
    intent: object
    manifest_sha256: str
    binding_sha256: str
    projects: tuple[str, ...]
    bind_activity_on_loop: Callable
    read_user_stop_on_loop: Callable
    verify_scope_on_loop: Callable

    def __post_init__(self):
        from .effect_authority import pinned_sha
        from .stokowski_foo_held_cutover import HeldOverlayIntent
        require(isinstance(self.enrollment_path,Path) and self.enrollment_path.is_absolute()
                and type(self.intent) is HeldOverlayIntent
                and type(self.projects) is tuple and len(self.projects) == 6
                and self.projects == tuple(sorted(set(self.projects))) and 'UIF' in self.projects
                and all(callable(port) for port in (self.bind_activity_on_loop,
                    self.read_user_stop_on_loop,self.verify_scope_on_loop)), 'foo_held_resume_handoff')
        for pin in (self.enrollment_sha256,self.manifest_sha256,self.binding_sha256):
            pinned_sha(pin)

    def bind(self,manager,loop,verify_lifecycle):
        from .stokowski_foo_held_installer import _port_identity
        require(callable(verify_lifecycle)
                and _port_identity(manager.resume) not in {_port_identity(port) for port in (
                    self.bind_activity_on_loop,self.read_user_stop_on_loop,self.verify_scope_on_loop)},
                'foo_held_resume_ports')
        from .stokowski_foo_isolation_resume_owner import bind_native_isolation_resume_owner
        activity = self.bind_activity_on_loop(manager,loop)
        require(callable(activity),'foo_held_resume_activity')
        return bind_native_isolation_resume_owner(manager=manager,loop=loop,
            enrollment_path=self.enrollment_path,enrollment_sha256=self.enrollment_sha256,
            intent=self.intent,manifest_sha256=self.manifest_sha256,
            read_activity_on_loop=activity,read_user_stop_on_loop=self.read_user_stop_on_loop,
            verify_scope_on_loop=lambda entry: verify_lifecycle() is True
                and self.verify_scope_on_loop(entry) is True and verify_lifecycle() is True)


class HeldNativeLoop:
    """Read one stable held Native projection through its owning event loop."""

    def __init__(self, *, destination, installation_sha256, operation_sha256,
                 selection_sha256, verify_exclusion, read_custody,
                 isolated_direction=None, resume_handoff=None):
        from .effect_authority import pinned_sha

        self.destination = destination
        self.installation_sha256 = pinned_sha(installation_sha256)
        self.operation_sha256 = pinned_sha(operation_sha256)
        self.selection_sha256 = pinned_sha(selection_sha256)
        require(isolated_direction in (None, 'forward', 'rollback')
                and callable(verify_exclusion) and callable(read_custody),
                'foo_held_loop_binding')
        self.verify_exclusion, self.read_custody = verify_exclusion, read_custody
        require(resume_handoff is None or type(resume_handoff) is NativeResumeHandoff
                and isolated_direction == 'forward', 'foo_held_resume_direction')
        self.resume_handoff = resume_handoff
        self.resume_receiver = None
        self.isolated_direction = isolated_direction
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
                selection_sha256=self.selection_sha256, verify_exclusion=self.verify_exclusion,
                isolated_direction=self.isolated_direction)
            if self.resume_handoff is not None:
                self.resume_receiver = self.resume_handoff.bind(manager,loop,lambda:
                    self.manager is manager and self.loop is loop
                    and self.thread_id == threading.get_ident()
                    and getattr(self.manager_type,'_uif_held_native_loop',None) is self)

    def resume_ingress(self,peer,raw,record):
        if self.resume_handoff is None:
            return False
        with self.lock:
            receiver = self.resume_receiver
        require(callable(receiver),'foo_held_resume_unavailable')
        return receiver(peer,raw,record)

    def _close(self, manager, loop):
        with self.lock:
            if self.manager is manager and self.loop is loop:
                self.manager = self.loop = self.sample = self.thread_id = self.resume_receiver = None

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
        from stokowski.models import RunAttempt
        from uuid import UUID
        import re

        rows = []
        objects, issue_ids, identifiers = [], set(), set()
        for project, owner in sorted(manager.orchestrators.items()):
            require(type(project) is str and project == owner.project_name,
                    'foo_held_loop_settlements')
            for issue_id, attempt in sorted(owner.running.items()):
                if attempt.status == 'settling':
                    require(type(attempt) is RunAttempt and attempt.issue_id == issue_id
                            and type(issue_id) is str and str(UUID(issue_id)) == issue_id
                            and issue_id not in issue_ids
                            and type(attempt.issue_identifier) is str
                            and re.fullmatch(r'[A-Z][A-Z0-9]+-[1-9][0-9]*', attempt.issue_identifier)
                            and attempt.issue_identifier not in identifiers
                            and (attempt.state_name is None or type(attempt.state_name) is str)
                            and (attempt.attempt is None or type(attempt.attempt) is int
                                 and attempt.attempt > 0)
                            and (attempt.session_id is None or type(attempt.session_id) is str),
                            'foo_held_loop_settlements')
                    issue_ids.add(issue_id)
                    identifiers.add(attempt.issue_identifier)
                    row = dict(project=project, issue_id=issue_id,
                        issue_identifier=attempt.issue_identifier, state_name=attempt.state_name,
                        attempt=attempt.attempt, session_id=attempt.session_id, status=attempt.status,
                        **_settlement_pins(owner, attempt))
                    if attempt.session_id is None:
                        # A null-session settlement is retained only as the
                        # exact, independently scoped original.  It is not a
                        # no-start reconstruction or a continuation permit.
                        from .stokowski_foo_held_settlements import scoped_settlement_original
                        require(type(owner._slot_held) is set and issue_id in owner._slot_held
                                and issue_id in owner.claimed, 'foo_held_loop_scoped_slot')
                        row['slot_held'] = issue_id in owner._slot_held
                        row['scoped_author_original'] = scoped_settlement_original(
                            attempt.settlement_record)
                    rows.append(row)
                    objects.append((project, issue_id, id(attempt)))
        return tuple(rows), tuple(objects)

    def _one(self):
        from .stokowski_foo_held_checkpoint import capture_foo_held_failed_checkpoint
        from .stokowski_foo_isolated_hold import (
            InertUnavailableHold,
            read_inert_unavailable_hold,
        )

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
        inert = getattr(owner, '_uif_isolated_unavailable_holds', {})
        require(type(inert) is dict, 'foo_held_loop_isolated')
        if inert:
            require(self.isolated_direction is not None and len(inert) == 1
                    and not any(item.status == 'failed' for item in owner.running.values()),
                    'foo_held_loop_isolated')
            issue_id, hold = next(iter(inert.items()))
            require(type(hold) is InertUnavailableHold and issue_id == hold.reservation.issue_id
                    and hold.direction == self.isolated_direction
                    and read_inert_unavailable_hold(owner, hold) is hold,
                    'foo_held_loop_isolated')
            pins = {name: getattr(hold.reservation, name) for name in (
                'claim_sha256', 'fence_sha256', 'journal_sha256', 'replay_fence_sha256',
                'owner_sha256', 'workspace_sha256', 'original_sha256')}
            require(self.read_custody(issue_id) == pins and self.verify_exclusion() is True,
                    'foo_held_loop_isolated_custody')
            checkpoint = hold
        else:
            require(self.isolated_direction is None, 'foo_held_loop_isolated')
            failed = [(issue_id, item) for issue_id, item in owner.running.items()
                      if item.status == 'failed']
            require(len(failed) == 1, 'foo_held_loop_failed')
            issue_id, attempt = failed[0]
            checkpoint = capture_foo_held_failed_checkpoint(owner, project='UIF', issue_id=issue_id,
                issue_identifier=attempt.issue_identifier, read_custody=lambda: self.read_custody(issue_id),
                verify_exclusion=self.verify_exclusion)
        settlements, settlement_objects = self._settled_rows(self.manager)
        return activity, checkpoint, self._retry_rows(owner), settlements, settlement_objects

    async def _read(self):
        first = self._one()
        second = self._one()
        def normalized(activity):
            value = asdict(activity)
            value['observed_at'] = 0
            return value
        require(normalized(first[0]) == normalized(second[0])
                and first[1:4] == second[1:4] and first[4] == second[4]
                and self.verify_exclusion() is True,
                'foo_held_loop_changed')
        return replace(first[0], settlements_sha256=digest(list(first[3]))), *first[1:3]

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
            # Completion of the owner-loop future is the stable-observation
            # event. A wall-clock cutoff would convert scheduler delay into a
            # false state transition and cancel a valid read.
            return future.result()
        except (Hold, asyncio.CancelledError):
            raise
        except Exception as exc:
            raise Hold('foo_held_loop_unavailable') from exc
