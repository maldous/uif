"""Enrolled-owner adapter for one typed protected Publish original.

No listener is mounted here. The enrolled owner binds its own no-effect probe,
source and current-custody readers. A caller supplies an operation and digest,
never a path, grant, source, effect or proof body.
"""
from dataclasses import asdict, dataclass
import fcntl
import os
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.ordinary_provisioning import (
    _protected_directory, _publish_at, _read_record_at,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from .stokowski_normal_delivery_transport import parse_continuation
from .stokowski_normal_terminal_completion import continuation_fingerprint

from .stokowski_foo_independent_probe import PreparedProbeOriginal


@dataclass(frozen=True)
class ProbeOriginalLocator:
    operation: str
    continuation_sha256: str

    def __post_init__(self):
        require(type(self.operation) is str and re.fullmatch(r"[0-9a-f]{32}", self.operation),
                "foo_probe_owner_operation")
        pinned_sha(self.continuation_sha256)


def _separate_roots(*roots):
    require(all(type(p) is type(Path("/")) and p.is_absolute()
                and p != Path("/") and ".." not in p.parts for p in roots)
            and all(not a.is_relative_to(b) and not b.is_relative_to(a)
                    for i,a in enumerate(roots) for b in roots[i+1:]),
            "foo_probe_owner_custody_roots")


def bind_protected_probe_original_reader(*, input_root, publisher_enrollment_sha256):
    """Select a typed continuation only from the separately retained publisher original."""
    _separate_roots(input_root)
    publisher = pinned_sha(publisher_enrollment_sha256)

    def read(locator):
        require(type(locator) is ProbeOriginalLocator, "foo_probe_owner_locator")
        row = protected_record(input_root / ("publish-" + locator.operation + ".json"))
        require(type(row) is dict and set(row) == {"schema", "publisher_enrollment_sha256",
                "operation", "continuation_sha256", "continuation"}
                and (row["schema"], row["publisher_enrollment_sha256"], row["operation"],
                     row["continuation_sha256"]) ==
                    ("uif.foo-protected-publish-probe-input/1", publisher, locator.operation,
                     locator.continuation_sha256), "foo_probe_owner_input")
        proof = parse_continuation(row["continuation"])
        require(continuation_fingerprint(proof) == locator.continuation_sha256,
                "foo_probe_owner_input_pin")
        return proof

    return read


def _exact_output(locator, proof, output, enrollment):
    require(type(output) is PreparedProbeOriginal and type(output.raw) is bytes
            and type(output.health_original) is bytes
            and max(len(output.raw), len(output.health_original)) <= 16384,
            "foo_probe_owner_output")
    row, health = decode(output.raw, limit=16384), decode(output.health_original, limit=16384)
    require(output.raw == wire(row) and output.health_original == wire(health)
            and type(row) is type(health) is dict
            and set(row) == {"schema", "enrollment_sha256", "continuation_sha256", "deployment_sha256", "probe"}
            and set(health) == {"schema", "owner", "enrollment_sha256", "continuation_sha256",
                                "operation", "source", "health"}
            and row["schema"] == "uif.foo-enrolled-probe-original/1"
            and health["schema"] == "uif.foo-independent-probe-observation/1"
            and row["enrollment_sha256"] == health["enrollment_sha256"] == enrollment
            and row["continuation_sha256"] == health["continuation_sha256"] == locator.continuation_sha256
            and health["operation"] == locator.operation, "foo_probe_owner_output_schema")
    typed_owner = ControlProcessIdentity(**health["owner"])
    require(asdict(typed_owner) == health["owner"], "foo_probe_owner_output_identity")
    probe, observation, source = row["probe"], health["health"], health["source"]
    b = proof.candidate.binding
    dep = pinned_sha(row["deployment_sha256"])
    require(output.leaf == "probe-" + dep + ".json"
            and type(probe) is type(observation) is type(source) is dict
            and set(probe) == {"schema", "issue_id", "candidate", "source_commit", "outcome",
                               "model_calls", "live_effects", "receipt_sha256", "deployment_sha256"}
            and (probe["schema"], probe["issue_id"], probe["candidate"], probe["source_commit"],
                 probe["outcome"], probe["deployment_sha256"]) ==
                ("uif.native-issue-readback/1", b.issue_id, b.candidate, source.get("source_commit"),
                 "passed", dep)
            and source.get("repository") == b.repo
            and observation.get("selected") == source.get("selected")
            and observation.get("deployment_sha256") == dep
            and observation.get("outcome") == "passed"
            and type(probe["model_calls"]) is type(observation.get("model_calls")) is int
            and probe["model_calls"] == observation["model_calls"] == 0
            and probe["live_effects"] is observation.get("live_effects") is False
            and probe["receipt_sha256"] == digest(health), "foo_probe_owner_output_formation")
    return typed_owner, row, health


def bind_foo_protected_probe_owner(*, owner_unit, probe_enrollment_sha256, publisher_enrollment_sha256,
        input_root, journal_root, receipt_root, health_root, prepare, confirm_retained_current,
        observe_current_claim):
    """Reserve one operation, retain health first, then publish exact receipt.

    confirm_retained_current reobserves canonical/source/custody without rerunning
    a previously completed health measurement. A pending durable package is an
    original across a process restart, not permission to probe a second time.
    """
    _separate_roots(input_root, journal_root, receipt_root, health_root)
    enrollment = pinned_sha(probe_enrollment_sha256)
    publisher = pinned_sha(publisher_enrollment_sha256)
    require(enrollment != publisher and callable(prepare) and callable(confirm_retained_current)
            and callable(observe_current_claim),
            "foo_probe_owner_enrollment")
    source = bind_protected_probe_original_reader(input_root=input_root,
                                                  publisher_enrollment_sha256=publisher)
    live_owner = bind_control_systemd_identity(owner_unit)

    def this_owner():
        observed = live_owner()
        require(os.getresuid() == (0,0,0) and type(observed) is ControlProcessIdentity
                and observed.pid == os.getpid(), "foo_probe_owner_current")
        return observed

    def publish(locator):
        require(type(locator) is ProbeOriginalLocator, "foo_probe_owner_locator")
        owner = this_owner()
        proof = source(locator)
        require(type(proof) is NormalDeliveryContinuation and proof.claim.project == "UIF"
                and proof.claim.attempt_id == dict(proof.stage_attempts)["publish"],
                "foo_probe_owner_publish_fence")
        def same_source():
            return source(locator) == proof and observe_current_claim(proof) == proof.claim

        require(same_source(), "foo_probe_owner_publish_fence")
        name = "pending-" + locator.operation + ".json"
        with _protected_directory(journal_root, 0) as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            pending = _read_record_at(fd, name, 0)
            if pending is None:
                # A lost reply before the pending package exists cannot
                # distinguish an interrupted measurement from an unused slot.
                reservation = "measurement-" + locator.operation + ".json"
                request = wire({"schema": "uif.foo-probe-measurement-intent/1",
                    "locator": asdict(locator), "enrollment_sha256": enrollment,
                    "publisher_enrollment_sha256": publisher})
                require(_publish_at(fd, reservation, request, 0) is True,
                        "foo_probe_owner_measurement_uncertain")
                output = prepare(proof, locator.operation)
                author, row, health = _exact_output(locator, proof, output, enrollment)
                require(author == owner and this_owner() == owner and same_source(),
                        "foo_probe_owner_source_changed")
                pending = wire({"schema": "uif.foo-independent-probe-pending/1",
                    "locator": asdict(locator), "leaf": output.leaf, "probe_original": row,
                    "health_original": health})
                _publish_at(fd, name, pending, 0)
            saved = decode(pending, limit=65536)
            require(type(saved) is dict and set(saved) == {"schema", "locator", "leaf",
                    "probe_original", "health_original"}
                    and saved["schema"] == "uif.foo-independent-probe-pending/1"
                    and asdict(locator) == saved["locator"] and wire(saved) == pending,
                    "foo_probe_owner_conflicting_original")
            output = PreparedProbeOriginal(saved["leaf"], wire(saved["probe_original"]),
                                          wire(saved["health_original"]))
            _, row, health = _exact_output(locator, proof, output, enrollment)
            require(confirm_retained_current(proof, locator.operation, row, health) is True
                    and this_owner() == owner and same_source(),
                    "foo_probe_owner_retained_stale")
            health_leaf = "health-" + row["probe"]["receipt_sha256"] + ".json"
            with _protected_directory(health_root, 0) as backing:
                _publish_at(backing, health_leaf, output.health_original, 0)
                require(_read_record_at(backing, health_leaf, 0) == output.health_original,
                        "foo_probe_owner_health_readback")
            require(confirm_retained_current(proof, locator.operation, row, health) is True
                    and this_owner() == owner and same_source(),
                    "foo_probe_owner_source_changed")
            with _protected_directory(receipt_root, 0) as final:
                _publish_at(final, output.leaf, output.raw, 0)
                require(_read_record_at(final, output.leaf, 0) == output.raw,
                        "foo_probe_owner_receipt_readback")
            require(this_owner() == owner and same_source()
                    and _read_record_at(fd, name, 0) == pending, "foo_probe_owner_retained_changed")
            return {"probe_leaf": output.leaf, "probe_sha256": digest(row), "health_leaf": health_leaf}

    return publish
