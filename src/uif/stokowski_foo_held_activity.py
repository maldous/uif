"""Probe-owned activity evidence for the held-reservation cutover guard.

This module is deliberately a reader.  It joins one enrolled Native activity
sample to one accounting bracket.  It does not turn a status projection into
an accounting result, or retain a claim or journal.
"""

from dataclasses import asdict, dataclass
from time import time

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_held_cutover import HeldReadback
from .stokowski_foo_independent_health import BoundedReadTrace
from .quota_handoff import token


@dataclass(frozen=True)
class NativeHeldActivity:
    """A single authenticated Native activity sample supplied by its owner."""

    installation_sha256: str
    release_sha256: str
    operation_sha256: str
    observed_at: int
    paused_projects: tuple[str, ...]
    active_workers: int
    active_writes: int
    native: ControlProcessIdentity
    retained_projection_sha256: str | None = None
    capture_sha256: str | None = None
    settlements_sha256: str | None = None

    def __post_init__(self):
        if self.settlements_sha256 is not None:
            pinned_sha(self.settlements_sha256)
        if self.capture_sha256 is not None:
            pinned_sha(self.capture_sha256)
        if self.retained_projection_sha256 is not None:
            pinned_sha(self.retained_projection_sha256)
        for pin in (self.installation_sha256, self.release_sha256, self.operation_sha256):
            pinned_sha(pin)
        require(type(self.observed_at) is int and self.observed_at > 0
                and type(self.paused_projects) is tuple
                and all(token(project) for project in self.paused_projects)
                and self.paused_projects == tuple(sorted(set(self.paused_projects)))
                and all(type(value) is int and value >= 0
                        for value in (self.active_workers, self.active_writes))
                and type(self.native) is ControlProcessIdentity,
                'foo_held_activity_sample')

    @property
    def observation_sha256(self):
        """Pin the authenticated sample itself, never a caller-supplied label."""
        return digest(asdict(self))


def bind_foo_held_activity_readback(*, installation_sha256, release_sha256,
                                    operation_sha256, continuation_sha256,
                                    deployment_sha256, read_native_activity,
                                    observe_accounted_trace,
                                    verify_installer_exclusion, clock=time):
    """Return a held activity readback bound to one fresh accounting epoch.

    ``read_native_activity`` is the enrolled Native owner reader.  The
    independently enrolled Probe supplies ``observe_accounted_trace``, normally
    ``bind_foo_accounted_read_trace`` with ``include_coverage=True``.
    Each invocation samples Native exactly
    once inside that accounting bracket.  The caller still joins Authority and
    journals, and the coupled installer still owns release selection.
    """
    pins = tuple(pinned_sha(value) for value in (
        installation_sha256, release_sha256, operation_sha256,
        continuation_sha256, deployment_sha256,
    ))
    installation, release, operation, continuation, deployment = pins
    require(all(callable(port) for port in (read_native_activity,
                                             observe_accounted_trace,
                                             verify_installer_exclusion, clock)),
            'foo_held_activity_binding')

    def observe():
        require(verify_installer_exclusion() is True, 'foo_held_activity_exclusion')
        sample = None

        def measured_sample():
            nonlocal sample
            require(sample is None, 'foo_held_activity_multiple_samples')
            sample = read_native_activity()
            require(type(sample) is NativeHeldActivity
                    and sample.installation_sha256 == installation
                    and sample.release_sha256 == release
                    and sample.operation_sha256 == operation,
                    'foo_held_activity_binding_changed')
            now = clock()
            require(type(now) in (int, float) and sample.observed_at <= now,
                    'foo_held_activity_future')
            # The Native producer stamps this sample while this callback is
            # running. `observe_accounted_trace` surrounds that exact callback
            # with its authenticated before/after Accounting event and returns
            # a witness bound to `observation_sha256`.  That correlation, the
            # sampled Native identity and the exclusion checks below are the
            # freshness proof; elapsed wall time is not a failure verdict.
            return sample.native, sample.observation_sha256

        observation = observe_accounted_trace(measured_sample, continuation, deployment)
        require(type(observation) is tuple and len(observation) == 5, 'foo_held_activity_coverage')
        trace, epoch, baseline, calls, effects = observation
        pinned_sha(epoch)
        pinned_sha(baseline)
        require(type(trace) is BoundedReadTrace and type(sample) is NativeHeldActivity
                and trace.selected == sample.native
                and trace.observation_sha256 == sample.observation_sha256
                and trace.continuation_sha256 == continuation
                and trace.deployment_sha256 == deployment
                and type(trace.model_calls) is int and trace.model_calls == 0
                and trace.live_effects is False and pinned_sha(trace.witness_sha256),
                'foo_held_activity_accounting')
        require(verify_installer_exclusion() is True,
                'foo_held_activity_changed')
        return HeldReadback(sample.installation_sha256, sample.release_sha256,
                            sample.native.invocation, sample.observed_at,
                            sample.paused_projects, sample.active_workers,
                            sample.active_writes, (), epoch, baseline, calls, effects,
                            sample.retained_projection_sha256, sample.settlements_sha256)

    return observe


def _retained_projection(manager, operation, native, *, isolated_direction=None, resume_projects=None):
    """Read the actual cold-restored objects, independent of durable records."""
    from stokowski.models import RetryEntry, RunAttempt
    from .stokowski_cloudflare.retained_failed_holds import HeldFailedReservation
    from .handoff_store import wire
    from .stokowski_foo_isolated_hold import (
        InertUnavailableHold,
        encode_inert_hold,
        read_inert_unavailable_hold,
        scoped_settling_slot_ids,
    )

    require(isolated_direction in (None, "forward", "rollback"),
            'foo_held_native_isolated_mode')
    inert = []
    for project, owner in manager.orchestrators.items():
        holds = getattr(owner, '_uif_isolated_unavailable_holds', {})
        require(type(holds) is dict, 'foo_held_native_isolated_hold')
        if holds:
            require(isolated_direction is not None and len(holds) == 1,
                    'foo_held_native_isolated_hold')
            issue_id, hold = next(iter(holds.items()))
            require(type(hold) is InertUnavailableHold and issue_id == hold.reservation.issue_id
                    and hold.direction == isolated_direction
                    and read_inert_unavailable_hold(owner, hold, resume_projects=resume_projects) is hold,
                    'foo_held_native_isolated_hold')
            inert.append((project, owner, hold))
    if inert:
        require(len(inert) == 1 and not any(
                    getattr(owner, '_retained_startup_failed_ids', frozenset())
                    for owner in manager.orchestrators.values()),
                'foo_held_native_isolated_hold')
        project, owner, hold = inert[0]
        scoped_slots = scoped_settling_slot_ids(owner)
        retry_ids = getattr(owner, '_retained_startup_retry_ids', None)
        require(type(retry_ids) is frozenset and retry_ids and retry_ids == set(owner.retry_attempts)
                and retry_ids.isdisjoint(owner.running) and retry_ids.isdisjoint(owner.claimed)
                and retry_ids.isdisjoint(owner._tasks) and not owner._retry_timers,
                'foo_held_native_retained_retries')
        retries = []
        for key in sorted(retry_ids):
            retry = owner.retry_attempts[key]
            require(type(retry) is RetryEntry and retry.issue_id == key
                    and type(retry.attempt) is int and retry.attempt > 0
                    and type(retry.due_at_ms) in (int, float) and retry.due_at_ms == 0
                    and retry.error == 'paused', 'foo_held_native_retained_retry_row')
            retries.append(dict(issue_id=key, issue_identifier=retry.identifier,
                                attempt=retry.attempt, error=retry.error,
                                status=None, state_name=None, session_id=None))
        raw_hold = decode(encode_inert_hold(hold), limit=8192)
        require(type(raw_hold) is dict and set(raw_hold) == {'schema', 'hold'},
                'foo_held_native_isolated_hold')
        require(owner._slot_held == scoped_slots | {hold.reservation.issue_id}
                and manager.pool.project_running(project) == manager.pool.total_running()
                == len(scoped_slots) + 1
                and all(not lane._slot_held for name, lane in manager.orchestrators.items()
                        if name != project), 'foo_held_native_retained_slots')
        return digest(dict(operation_sha256=operation, invocation=native.invocation,
                           project=project, failed_sha256=digest([raw_hold['hold']]),
                           retrying_sha256=digest(retries)))
    require(isolated_direction is None, 'foo_held_native_isolated_hold')

    projections = []
    for project, owner in manager.orchestrators.items():
        ids = getattr(owner, '_retained_startup_failed_ids', frozenset())
        if not ids:
            continue
        require(type(ids) is frozenset and ids == owner._slot_held
                and ids <= owner.claimed <= set(owner.running)
                and all(type(item) is RunAttempt and item.issue_id == key
                        and (key in ids or item.status == 'settling') for key, item in owner.running.items())
                and manager.pool.project_running(project) == len(ids)
                and ids == {key for key, item in owner.running.items() if item.status == 'failed'},
                'foo_held_native_retained_slots')
        rows = []
        for key in sorted(ids):
            item = owner.running[key]
            saved = getattr(item, '_uif_retained_failed', None)
            require(type(item) is RunAttempt and type(saved) is HeldFailedReservation
                    and saved.issue_id == key and getattr(item, '_uif_retained_recipient', None) is True
                    and key not in owner._tasks and key not in owner._retry_timers
                    and key not in owner.retry_attempts and all(
                        wire(getattr(item, name)) == wire(getattr(saved, name))
                        for name in ('issue_id', 'issue_identifier', 'attempt', 'state_name',
                                     'status', 'session_id', 'error')), 'foo_held_native_retained_row')
            rows.append(asdict(saved))
        retry_ids = getattr(owner, '_retained_startup_retry_ids', None)
        require(type(retry_ids) is frozenset and retry_ids and retry_ids == set(owner.retry_attempts)
                and retry_ids.isdisjoint(owner.running) and retry_ids.isdisjoint(owner.claimed)
                and retry_ids.isdisjoint(owner._tasks) and not owner._retry_timers,
                'foo_held_native_retained_retries')
        retries = []
        for key in sorted(retry_ids):
            retry = owner.retry_attempts[key]
            require(type(retry) is RetryEntry and retry.issue_id == key
                    and type(retry.attempt) is int and retry.attempt > 0
                    and type(retry.due_at_ms) in (int, float) and retry.due_at_ms == 0
                    and retry.error == 'paused', 'foo_held_native_retained_retry_row')
            retries.append(dict(issue_id=key, issue_identifier=retry.identifier,
                                attempt=retry.attempt, error=retry.error,
                                status=None, state_name=None, session_id=None))
        projections.append((project, rows, retries))
    if not projections:
        return None
    require(len(projections) == 1 and manager.pool.total_running() == len(projections[0][1]),
            'foo_held_native_retained_slots')
    project, rows, retries = projections[0]
    require(all(not lane._slot_held and manager.pool.project_running(name) == 0
                for name, lane in manager.orchestrators.items() if name != project),
            'foo_held_native_retained_slots')
    return digest(dict(operation_sha256=operation, invocation=native.invocation,
                       project=project, failed_sha256=digest(rows), retrying_sha256=digest(retries)))


def bind_native_held_sample(*, manager, destination, installation_sha256, operation_sha256,
                            selection_sha256, verify_exclusion, isolated_direction=None,
                            clock=time):
    return _bind_native_sample(manager=manager,destination=destination,
        installation_sha256=installation_sha256,operation_sha256=operation_sha256,
        selection_sha256=selection_sha256,verify_exclusion=verify_exclusion,
        isolated_direction=isolated_direction,clock=clock,resume_projects=None)


def bind_native_resume_sample(*, manager, destination, installation_sha256, operation_sha256,
                              selection_sha256, verify_exclusion, projects, clock=time):
    """Dedicated forward resume sample; report actual pauses without relabelling."""
    require(type(projects) is tuple and len(projects) == 6 and 'UIF' in projects
            and projects == tuple(sorted(set(projects))), 'foo_resume_native_roster')
    return _bind_native_sample(manager=manager,destination=destination,
        installation_sha256=installation_sha256,operation_sha256=operation_sha256,
        selection_sha256=selection_sha256,verify_exclusion=verify_exclusion,
        isolated_direction='forward',clock=clock,resume_projects=projects)


def _bind_native_sample(*, manager, destination, installation_sha256, operation_sha256,
                        selection_sha256, verify_exclusion, isolated_direction, clock,resume_projects):
    """Sample on the enrolled Native loop inside Probe's independent bracket.

    Count registered tasks (including managed admission and settlement work)
    separately from reserved capacity. A disconnected reporter cannot present a
    zero. This read has no authority to freeze, clear or restart anything.
    """
    import os
    from stokowski.orchestrator import MultiOrchestrator
    from stokowski.pool import ConcurrencyPool
    from . import stokowski_foo_effect_feed as feed
    from .stokowski_cloudflare.remote_authority import protected_record
    from .stokowski_cloudflare.ordinary_owner_transport import _peer_equals
    from .stokowski_foo_production_readbacks import bind_foo_live_destination_observer

    installation = pinned_sha(installation_sha256)
    operation = pinned_sha(operation_sha256)
    selection = pinned_sha(selection_sha256)
    require(isolated_direction in (None, 'forward', 'rollback')
            and type(manager) is MultiOrchestrator and type(manager.pool) is ConcurrencyPool
            and callable(verify_exclusion), 'foo_held_native_manager')
    live = bind_foo_live_destination_observer(destination)

    def sample():
        require(verify_exclusion() is True, 'foo_held_activity_exclusion')
        selected = live(destination)
        native, _, entry = selected
        record = protected_record(destination.selection_path)
        require(native.pid == os.getpid() and digest(record) == selection
                and record['schema'] == 'uif.stokowski-commissioned-normal/1'
                and record['mode'] == 'normal' and record['unit'] == destination.unit
                and record['launcher_sha256'] == entry, 'foo_held_native_selection')
        stream = feed._stream
        require(type(stream) is feed.EventStream and stream.pid == native.pid
                and callable(stream.feed), 'foo_held_native_reporter')
        peer = stream.feed()
        pool = manager.pool
        registered = manager.orchestrators
        require(registered and set(pool.running_per_project) <= set(registered)
                and set(pool.per_project_caps) <= set(registered)
                and all(owner.project_name == name and owner.pool is pool
                        for name, owner in registered.items()), 'foo_held_native_roster')
        counts = []
        for owner in registered.values():
            count = owner.get_state_snapshot()['counts']['tracked_tasks']
            require(type(count) is int and count >= sum(not t.done() for t in owner._tasks.values()),
                    'foo_held_native_workers')
            counts.append(count)
        if resume_projects is None:
            require(all(pool.is_paused(name) for name in registered), 'foo_held_native_unpaused')
            paused = tuple(sorted(registered))
        else:
            require(tuple(sorted(registered)) == resume_projects,'foo_resume_native_roster')
            paused = tuple(sorted(name for name in registered if pool.is_paused(name)))
            require(paused in (resume_projects,tuple(name for name in resume_projects if name!='UIF')),
                    'foo_resume_native_unpaused')
        projection = _retained_projection(manager, operation, native,
                                         isolated_direction=isolated_direction,
                                         resume_projects=resume_projects)
        with stream.lock:
            require(stream.connection is not None and stream.selected == peer
                    and not stream.reconnecting, 'foo_held_native_reporter')
            _peer_equals(stream.connection, stream.feed_uid, peer.pid)
            pending = stream.pending
            observed = int(clock())
        require(live(destination) == selected and stream is feed._stream and stream.feed() == peer
                and digest(protected_record(destination.selection_path)) == selection
                and verify_exclusion() is True, 'foo_held_native_changed')
        return NativeHeldActivity(installation, record['release_sha256'], operation, observed,
                                  paused, sum(counts), pending, native, projection)
    return sample
