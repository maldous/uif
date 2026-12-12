"""Foo health composition. Status alone never proves no effects."""
from dataclasses import asdict, dataclass
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .service_identity_readback import IdentityReadbackExpectation, verifies_same_role
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_production_readbacks import FooDeploymentReadback, FooSelectedDestination
from .stokowski_normal_terminal_completion import continuation_fingerprint
from .stokowski_foo_independent_probe import InstalledSourceObservation, NoEffectHealthObservation


@dataclass(frozen=True)
class ListenerReadback:
    """Exact enrollment plus observed process and protected listener inode."""
    path: str
    uid: int
    process: ControlProcessIdentity
    device: int
    inode: int


@dataclass(frozen=True)
class BoundedReadTrace:
    """Measured by a separate effect witness; not a Core status projection."""
    observation_sha256: str
    continuation_sha256: str
    deployment_sha256: str
    selected: ControlProcessIdentity
    model_calls: int
    live_effects: bool
    witness_sha256: str


def bind_foo_independent_health(*, destination, expected_status, listener_enrollments,
        observe_status, observe_live, observe_installed_source, observe_listener, observe_effect_trace):
    """Read only status and listener/process metadata; never send a work request.

    observe_status is enrolled Native status (not admin); observe_listener supplies
    independently verified process/listener metadata with no data-plane request.
    The effect witness must observe the bracketed sequence outside these readers.
    """
    require(type(destination) is FooSelectedDestination
            and type(expected_status) is IdentityReadbackExpectation
            and expected_status.role == 'native'
            and type(listener_enrollments) is tuple and 0 < len(listener_enrollments) <= 8
            and all(callable(x) for x in (observe_status, observe_live, observe_installed_source,
                observe_listener, observe_effect_trace)), 'foo_health_binding')
    require(all(type(pair) is tuple and len(pair) == 2 and type(pair[0]) is str
            and Path(pair[0]).is_absolute() and '..' not in Path(pair[0]).parts
            and str(Path(pair[0])) == pair[0] and Path(pair[0]) != Path('/')
            and type(pair[1]) is int and pair[1] >= 0 for pair in listener_enrollments)
            and len({path for path, _uid in listener_enrollments}) == len(listener_enrollments),
            'foo_health_listener_pins')

    def sample(proof, deployed):
        require(type(proof) is NormalDeliveryContinuation and type(deployed) is FooDeploymentReadback
                and deployed.installation_sha256 == proof.installation_sha256 == expected_status.installation_sha256
                and proof.candidate.binding.repo == destination.repository
                and type(deployed.source_commit) is str and re.fullmatch(r'[0-9a-f]{40}', deployed.source_commit),
                'foo_health_deployment_scope')
        for pin in (deployed.installation_sha256, deployed.release_sha256, deployed.verification_sha256):
            pinned_sha(pin)

        def snapshot():
            live = observe_live(destination)
            require(type(live) is tuple and len(live) == 3
                    and type(live[0]) is ControlProcessIdentity, 'foo_health_live_identity')
            argv_pin, entry_pin = pinned_sha(live[1]), pinned_sha(live[2])
            source = observe_installed_source(destination)
            require(type(source) is InstalledSourceObservation and source.selected == live[0]
                    and source.repository == destination.repository and source.source_commit == deployed.source_commit
                    and source.release_sha256 == deployed.release_sha256 and source.entry_sha256 == entry_pin,
                    'foo_health_exact_source')
            status = observe_status()
            status_projection = verifies_same_role(expected_status, before=status, after=status)
            require(type(status.get('lease_seconds')) is int and 1 <= status['lease_seconds'] <= 300,
                    'foo_health_status_lease')
            listeners = []
            for path, uid in listener_enrollments:
                row = observe_listener(path)
                require(type(row) is ListenerReadback and row.path == path and type(row.uid) is int
                        and row.uid == uid and type(row.process) is ControlProcessIdentity
                        and type(row.device) is int and row.device > 0
                        and type(row.inode) is int and row.inode > 0, 'foo_health_listener')
                listeners.append(asdict(row))
            return live[0], {'source': asdict(source), 'argv_sha256': argv_pin,
                    'authority': status_projection, 'lease_seconds': status['lease_seconds'],
                    'listeners': listeners}

        # The witness wraps these reads, not the reverse. A claim of no effects
        # generated after they already ran cannot qualify as a measurement.
        invocation = []
        continuation_digest = continuation_fingerprint(proof)
        deployment_digest = digest(asdict(deployed))

        def take_snapshot():
            require(not invocation, 'foo_health_snapshot_repeat')
            first, second = snapshot(), snapshot()
            require(first == second, 'foo_health_changed')
            observation = digest({'continuation_sha256': continuation_digest,
                'deployment_sha256': deployment_digest, 'readbacks': first[1]})
            invocation.append((first[0], observation))
            return first[0], observation

        trace = observe_effect_trace(take_snapshot, continuation_digest, deployment_digest)
        require(len(invocation) == 1 and type(trace) is BoundedReadTrace
                and (trace.selected, trace.observation_sha256) == invocation[0]
                and trace.continuation_sha256 == continuation_digest
                and trace.deployment_sha256 == deployment_digest
                and type(trace.model_calls) is int and trace.model_calls == 0
                and trace.live_effects is False, 'foo_health_effect_trace')
        pinned_sha(trace.witness_sha256)
        return NoEffectHealthObservation(trace.selected, deployment_digest, 'passed',
                trace.model_calls, trace.live_effects, digest(asdict(trace)))

    return sample
