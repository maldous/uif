"""Probe-owned activity evidence for the held-reservation cutover guard.

This module is deliberately a reader.  It joins one enrolled Native activity
sample to one accounting bracket.  It does not turn a status projection into
an accounting result, or retain a claim or journal.
"""

from dataclasses import asdict, dataclass
from time import time

from .effect_authority import pinned_sha
from .handoff_store import digest, require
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

    def __post_init__(self):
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
        now = clock()
        require(type(now) in (int, float) and sample.observed_at <= now
                and now - sample.observed_at <= 5
                and verify_installer_exclusion() is True,
                'foo_held_activity_changed')
        return HeldReadback(sample.installation_sha256, sample.release_sha256,
                            sample.native.invocation, sample.observed_at,
                            sample.paused_projects, sample.active_workers,
                            sample.active_writes, (), epoch, baseline, calls, effects)

    return observe
