"""Retain evidence only from the installer and independently observed probe."""
from dataclasses import asdict, dataclass, replace
import fcntl
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.ordinary_provisioning import (
    _protected_directory, _publish_at, _read_record_at,
)
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_production_readbacks import FooDeploymentReadback, FooSelectedDestination
from .stokowski_foo_publication_completion import publication_completion


@dataclass(frozen=True)
class FooVerifiedInstall:
    """Returned by the enrolled install observer, not constructed from PR state."""
    formation: dict
    previous: ControlProcessIdentity
    selected: ControlProcessIdentity
    previous_selection_sha256: str | None
    argv_sha256: str
    entry_sha256: str


def bind_foo_deployment_evidence_writer(*, destination, evidence_root, observe_install,
        observe_live, observe_canonical, observe_probe, verify_selected):
    """Persist an exact installation and a no-effect probe for a real publication.

    The installer and probe observers provide independently retained originals.
    This binder never installs, starts a process, applies a patch, runs a probe
    or changes Linear. In particular, a merge alone has no success path here.
    """
    require(type(destination) is FooSelectedDestination and
            all(isinstance(path, Path) and path.is_absolute() and path != Path("/")
                and ".." not in path.parts for path in
                (destination.selection_path, destination.receipt_root, evidence_root))
            and len({destination.selection_path.parent, destination.receipt_root, evidence_root}) == 3
            and all(callable(port) for port in (observe_install, observe_live, observe_canonical,
                                                observe_probe, verify_selected)),
            "foo_deployment_evidence_writer_binding")

    def publish(proof, operation):
        require(os.getresuid() == (0,0,0) and type(proof) is NormalDeliveryContinuation
                and proof.claim.project == "UIF"
                and proof.claim.attempt_id == dict(proof.stage_attempts)["publish"]
                and type(operation) is str and re.fullmatch(r"[0-9a-f]{32}", operation),
                "foo_deployment_evidence_writer_owner")
        b = proof.candidate.binding
        scope = {"issue_id": b.issue_id, "scope_sha256": b.scope_sha256,
                 "repository": b.repo, "run": b.run, "candidate": b.candidate}
        require(b.repo == destination.repository, "foo_deployment_evidence_writer_repository")
        canonical = decode(wire(observe_canonical(proof, operation)))
        require(type(canonical) is dict and type(canonical.get("pr")) is dict,
                "foo_deployment_evidence_writer_canonical")
        install = observe_install(proof, operation)
        require(type(install) is FooVerifiedInstall
                and type(install.formation) is dict and set(install.formation) ==
                    {*scope, "installation_sha256", "source_commit", "release_sha256"}
                and all(install.formation[key] == val for key, val in scope.items())
                and install.formation["installation_sha256"] == proof.installation_sha256
                and type(install.previous) is ControlProcessIdentity
                and type(install.selected) is ControlProcessIdentity
                and install.previous.invocation != install.selected.invocation,
                "foo_deployment_evidence_writer_install")
        install = replace(install, formation=dict(install.formation))
        f = install.formation
        receipt = {"schema": "uif.foo-destination-install-receipt/1", "formation": f,
                   "destination_unit": destination.unit, "invocation_id": install.selected.invocation,
                   "argv_sha256": pinned_sha(install.argv_sha256), "entry_sha256": pinned_sha(install.entry_sha256)}
        deployed = FooDeploymentReadback(proof.installation_sha256, pinned_sha(f["release_sha256"]),
                                          f["source_commit"], digest(receipt))
        probe = decode(wire(observe_probe(proof, deployed)))
        publication_completion(proof, publication_operation=operation, canonical=canonical,
                               deployment=asdict(deployed), probe=probe)
        selected = {"schema": "uif.foo-live-destination-selection/1", "unit": destination.unit,
            "repository": b.repo, "installation_sha256": proof.installation_sha256,
            "release_sha256": deployed.release_sha256, "source_commit": deployed.source_commit,
            "invocation_id": install.selected.invocation, "argv_sha256": install.argv_sha256,
            "entry_sha256": install.entry_sha256}
        evidence = {"schema": "uif.foo-publication-deployment-record/1", "formation": scope,
                    "deployment": asdict(deployed), "probe_sha256": digest(probe)}
        raw = wire(selected)
        selection = destination.selection_path
        with _protected_directory(selection.parent, 0) as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            prior = _read_record_at(fd, selection.name, 0)
            if prior != raw:
                actual = None if prior is None else digest(__import__(
                    "uif.handoff_store", fromlist=["decode"]).decode(prior))
                require(actual == install.previous_selection_sha256,
                        "foo_deployment_evidence_writer_predecessor")
                if actual is not None:
                    pinned_sha(install.previous_selection_sha256)
            require(observe_live(destination) == (install.selected, install.argv_sha256, install.entry_sha256)
                    and observe_install(proof, operation) == install
                    and observe_canonical(proof, operation) == canonical
                    and observe_probe(proof, deployed) == probe,
                    "foo_deployment_evidence_writer_changed")
            with _protected_directory(destination.receipt_root, 0) as receipts:
                _publish_at(receipts, "install-" + digest(f) + ".json", wire(receipt), 0)
            if prior != raw:
                with NamedTemporaryFile(dir=selection.parent, prefix=".deployment-", delete=False) as output:
                    temporary = Path(output.name)
                    try:
                        output.write(raw)
                        output.flush()
                        os.fchmod(output.fileno(), stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
                        os.fsync(output.fileno())
                        require(_read_record_at(fd, selection.name, 0) == prior and
                                observe_live(destination) == (install.selected, install.argv_sha256, install.entry_sha256),
                                "foo_deployment_evidence_writer_changed")
                        os.replace(temporary.name, selection.name, src_dir_fd=fd, dst_dir_fd=fd)
                        os.fsync(fd)
                    finally:
                        temporary.unlink(missing_ok=True)
            require(verify_selected(f) == deployed, "foo_deployment_evidence_writer_readback")
            with _protected_directory(evidence_root, 0) as root:
                _publish_at(root, "probe-" + digest(probe) + ".json", wire(probe), 0)
                _publish_at(root, "deployment-" + digest(scope) + ".json", wire(evidence), 0)
        return deployed

    return publish


def bind_enrolled_foo_deployment_evidence_writer(*, destination, evidence_root,
        observe_install, observe_canonical, observe_probe):
    """Bind the existing installer and probe to this fixed systemd destination."""
    from .stokowski_foo_production_readbacks import (
        bind_foo_live_destination_observer, bind_foo_systemd_active_deployment,
    )
    return bind_foo_deployment_evidence_writer(destination=destination, evidence_root=evidence_root,
        observe_install=observe_install, observe_live=bind_foo_live_destination_observer(destination),
        observe_canonical=observe_canonical, observe_probe=observe_probe,
        verify_selected=bind_foo_systemd_active_deployment(destination=destination))
