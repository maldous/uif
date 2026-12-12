"""Independent Foo probe receipt builder; no writes or effects.

Callbacks must come from separately pinned owner enrollment. This module does
not mount a listener, enroll an identity, run a command, or retain a receipt.
In particular, selected source must come from the real protected installed
artifact, not the current branch ref or the final verifier's output.
"""
from dataclasses import asdict, dataclass, replace
import re
from types import SimpleNamespace

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_deployment_evidence_writer import FooVerifiedInstall
from .stokowski_foo_production_readbacks import FooDeploymentReadback, FooSelectedDestination
from .stokowski_foo_publication_completion import publication_completion
from .stokowski_foo_retired_deployment_evidence import _canonical_identity
from .stokowski_normal_terminal_completion import continuation_fingerprint


@dataclass(frozen=True)
class InstalledSourceObservation:
    """Independently checked source of the loaded destination invocation."""
    selected: ControlProcessIdentity
    repository: str
    source_commit: str
    release_sha256: str
    entry_sha256: str
    install_original_sha256: str | None = None


@dataclass(frozen=True)
class NoEffectHealthObservation:
    """Read-only bounded probe evidence, not a requested/assumed outcome."""
    selected: ControlProcessIdentity
    deployment_sha256: str
    outcome: str
    model_calls: int
    live_effects: bool
    trace_sha256: str


@dataclass(frozen=True)
class PreparedProbeOriginal:
    """Unwritten exact payload; custody belongs to the enrolled probe owner."""
    leaf: str
    raw: bytes
    health_original: bytes


def bind_foo_no_effect_probe_original(*, destination, install_enrollment_sha256,
        probe_enrollment_sha256, observe_probe_owner, observe_install, observe_live,
        observe_installed_source, observe_canonical, observe_health):
    """Prepare the existing probe-original schema after fresh bracketed reads.

    The installer reader authenticates its retained original; the independently
    enrolled probe owner's identity is reobserved before returning. Health
    is measured once; the other reads are bracketed to detect changed inputs.
    Nothing here reads the final deployment selection or its verifier.
    """
    install_id = pinned_sha(install_enrollment_sha256)
    probe_id = pinned_sha(probe_enrollment_sha256)
    require(type(destination) is FooSelectedDestination and install_id != probe_id
            and all(callable(p) for p in (observe_probe_owner, observe_install,
                observe_live, observe_installed_source, observe_canonical,
                observe_health)), "foo_independent_probe_binding")

    def installed(proof, operation, expected_formation):
        observed = observe_install(proof, operation)
        require(type(observed) is FooVerifiedInstall and type(observed.formation) is dict
                and observed.formation == expected_formation
                and type(observed.previous) is ControlProcessIdentity
                and type(observed.selected) is ControlProcessIdentity
                and observed.previous.invocation != observed.selected.invocation,
                "foo_independent_probe_install")
        return replace(observed, formation=dict(observed.formation),
                       argv_sha256=pinned_sha(observed.argv_sha256),
                       entry_sha256=pinned_sha(observed.entry_sha256))

    def prepare(proof, operation):
        require(type(proof) is NormalDeliveryContinuation and proof.claim.project == "UIF"
                and proof.claim.attempt_id == dict(proof.stage_attempts)["publish"]
                and type(operation) is str and re.fullmatch(r"[0-9a-f]{32}", operation),
                "foo_independent_probe_original")
        owner = observe_probe_owner()
        require(type(owner) is ControlProcessIdentity, "foo_independent_probe_owner")
        b = proof.candidate.binding
        require(b.repo == destination.repository, "foo_independent_probe_repository")
        identity = SimpleNamespace(issue_id=b.issue_id, scope_sha256=b.scope_sha256,
                                   repository=b.repo, candidate=b.candidate, run=b.run)
        canonical = decode(wire(observe_canonical(proof, operation)))
        merged = _canonical_identity(identity, canonical)
        require(merged["binding"] == asdict(b), "foo_independent_probe_candidate")
        source_commit = merged["merge_commit"]
        source = observe_installed_source(destination)
        require(type(source) is InstalledSourceObservation and
                (source.repository, source.source_commit) == (b.repo, source_commit),
                "foo_independent_probe_source")
        formation = dict(vars(identity), installation_sha256=proof.installation_sha256,
                         source_commit=source_commit, release_sha256=pinned_sha(source.release_sha256))
        install = installed(proof, operation, formation)
        require(source.selected == install.selected and source.entry_sha256 == install.entry_sha256
                and owner.pid not in (install.previous.pid, install.selected.pid),
                "foo_independent_probe_source_identity")
        if source.install_original_sha256 is not None:
            # The production source observer pins the exact original, including
            # operation and continuation, rather than another similar install.
            expected_original = {"schema": "uif.foo-enrolled-install-original/1",
                "enrollment_sha256": install_id, "operation": operation,
                "continuation_sha256": continuation_fingerprint(proof),
                "formation": install.formation, "previous": asdict(install.previous),
                "selected": asdict(install.selected),
                "previous_selection_sha256": install.previous_selection_sha256,
                "argv_sha256": install.argv_sha256, "entry_sha256": install.entry_sha256}
            require(pinned_sha(source.install_original_sha256) == digest(expected_original),
                    "foo_independent_probe_exact_install_original")
        live = (install.selected, install.argv_sha256, install.entry_sha256)
        require(observe_live(destination) == live, "foo_independent_probe_live")
        install_receipt = {"schema": "uif.foo-destination-install-receipt/1",
                           "formation": formation, "destination_unit": destination.unit,
                           "invocation_id": install.selected.invocation,
                           "argv_sha256": install.argv_sha256, "entry_sha256": install.entry_sha256}
        deployment = asdict(FooDeploymentReadback(proof.installation_sha256, formation["release_sha256"],
                                                 source_commit, digest(install_receipt)))
        pin = digest(deployment)
        health = observe_health(proof, FooDeploymentReadback(**deployment))
        require(type(health) is NoEffectHealthObservation and health.selected == install.selected
                and health.deployment_sha256 == pin and health.outcome == "passed"
                and type(health.model_calls) is int and health.model_calls == 0
                and health.live_effects is False, "foo_independent_probe_health")
        pinned_sha(health.trace_sha256)
        source_record = asdict(source)
        if source.install_original_sha256 is None:
            # Preserve retained originals made before the production pin field.
            source_record.pop("install_original_sha256")
        health_original = wire({"schema": "uif.foo-independent-probe-observation/1",
            "owner": asdict(owner), "enrollment_sha256": probe_id,
            "continuation_sha256": continuation_fingerprint(proof), "operation": operation,
            "source": source_record, "health": asdict(health)})
        probe = {"schema": "uif.native-issue-readback/1", "issue_id": b.issue_id,
                 "candidate": b.candidate, "source_commit": source_commit,
                 "outcome": health.outcome, "model_calls": health.model_calls,
                 "live_effects": health.live_effects, "receipt_sha256": digest(decode(health_original)),
                 "deployment_sha256": pin}
        publication_completion(proof, publication_operation=operation, canonical=canonical,
                               deployment=deployment, probe=probe)
        require(observe_probe_owner() == owner and observe_live(destination) == live
                and observe_installed_source(destination) == source
                and installed(proof, operation, formation) == install
                and decode(wire(observe_canonical(proof, operation))) == canonical,
                "foo_independent_probe_changed")
        raw = wire({"schema": "uif.foo-enrolled-probe-original/1", "enrollment_sha256": probe_id,
                    "continuation_sha256": continuation_fingerprint(proof),
                    "deployment_sha256": pin, "probe": probe})
        return PreparedProbeOriginal("probe-" + pin + ".json", raw, health_original)

    return prepare


def bind_enrolled_foo_no_effect_probe_original(*, destination, install_root, probe_root,
        install_enrollment_sha256, probe_enrollment_sha256, observe_probe_owner,
        observe_installed_source, observe_canonical, observe_health):
    """Use the shipped protected install and live systemd observers.

    Enrollment still owns the independent source/health callbacks and eventual
    create-only write of both returned byte strings. The installer and probe
    roots are checked for separation by the original-reader binder.
    """
    from .stokowski_foo_deployment_owner_originals import bind_foo_deployment_owner_originals
    from .stokowski_foo_production_readbacks import bind_foo_live_destination_observer

    observe_install, _ = bind_foo_deployment_owner_originals(install_root=install_root,
        probe_root=probe_root, install_enrollment_sha256=install_enrollment_sha256,
        probe_enrollment_sha256=probe_enrollment_sha256)
    return bind_foo_no_effect_probe_original(destination=destination,
        install_enrollment_sha256=install_enrollment_sha256, probe_enrollment_sha256=probe_enrollment_sha256,
        observe_probe_owner=observe_probe_owner, observe_install=observe_install,
        observe_live=bind_foo_live_destination_observer(destination),
        observe_installed_source=observe_installed_source, observe_canonical=observe_canonical,
        observe_health=observe_health)


def bind_foo_probe_retained_confirmation(*, destination, install_enrollment_sha256,
        probe_enrollment_sha256, observe_install, observe_live, observe_installed_source,
        observe_canonical):
    """Re-derive a pending receipt using retained observations, not a second probe.

    The enclosing enrolled owner authenticates its current invocation and reads
    the saved package from protected, create-only custody. The old probe-owner
    identity in the health bytes is provenance of that measurement, so replay
    can safely use those bytes after a process restart without relabelling it.
    """
    def confirm(proof, operation, row, health):
        data = dict(health["health"])
        data["selected"] = ControlProcessIdentity(**data["selected"])
        recorded = NoEffectHealthObservation(**data)
        author = ControlProcessIdentity(**health["owner"])
        prepare = bind_foo_no_effect_probe_original(destination=destination,
            install_enrollment_sha256=install_enrollment_sha256, probe_enrollment_sha256=probe_enrollment_sha256,
            observe_probe_owner=lambda:author, observe_install=observe_install, observe_live=observe_live,
            observe_installed_source=observe_installed_source, observe_canonical=observe_canonical,
            observe_health=lambda _proof,_deployment:recorded)
        selected = prepare(proof, operation)
        return selected.raw == wire(row) and selected.health_original == wire(health)

    return confirm
