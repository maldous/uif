"""Consume independently retained installer and probe originals for normal UIF."""
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_deployment_evidence_writer import FooVerifiedInstall
from .stokowski_foo_production_readbacks import FooDeploymentReadback
from .stokowski_normal_terminal_completion import continuation_fingerprint


def bind_foo_deployment_owner_originals(*, install_root, probe_root, install_enrollment_sha256,
                                        probe_enrollment_sha256):
    """Read by authorized operation or exact deployment, not by caller paths.

    The deployment verifier does not manufacture these receipts. They come
    from the protected installer and independent no-effect probe owner.
    """
    for root in (install_root, probe_root):
        require(isinstance(root, Path) and root.is_absolute() and root != Path("/")
                and ".." not in root.parts, "foo_deployment_original_root")
    require(not install_root.is_relative_to(probe_root) and not probe_root.is_relative_to(install_root),
            "foo_deployment_original_owners_overlap")
    install_id = pinned_sha(install_enrollment_sha256)
    probe_id = pinned_sha(probe_enrollment_sha256)
    require(install_id != probe_id, "foo_deployment_original_owners_overlap")

    def observe_install(proof, operation):
        require(type(proof) is NormalDeliveryContinuation and type(operation) is str
                and re.fullmatch(r"[0-9a-f]{32}", operation), "foo_deployment_original_install_locator")
        record = protected_record(install_root / ("install-" + operation + ".json"))
        require(type(record) is dict and set(record) == {"schema", "enrollment_sha256", "operation",
                "continuation_sha256", "formation", "previous", "selected", "previous_selection_sha256",
                "argv_sha256", "entry_sha256"} and
                (record["schema"], record["enrollment_sha256"], record["operation"], record["continuation_sha256"]) ==
                ("uif.foo-enrolled-install-original/1", install_id, operation, continuation_fingerprint(proof)),
                "foo_deployment_original_install")
        b = proof.candidate.binding
        formation = record["formation"]
        require(type(formation) is dict and set(formation) == {"issue_id", "scope_sha256", "candidate",
                "repository", "run", "installation_sha256", "source_commit", "release_sha256"}
                and (formation["issue_id"], formation["scope_sha256"], formation["candidate"],
                     formation["repository"], formation["run"], formation["installation_sha256"]) ==
                    (b.issue_id,b.scope_sha256,b.candidate,b.repo,b.run,proof.installation_sha256)
                and type(formation["source_commit"]) is str and re.fullmatch(r"[0-9a-f]{40}", formation["source_commit"]),
                "foo_deployment_original_formation")
        pinned_sha(formation["release_sha256"])
        previous, selected = (ControlProcessIdentity(**record[key]) for key in ("previous", "selected"))
        require(previous.invocation != selected.invocation, "foo_deployment_original_install_invocation")
        expected = record["previous_selection_sha256"]
        if expected is not None:
            pinned_sha(expected)
        return FooVerifiedInstall(formation, previous, selected, expected,
                                  pinned_sha(record["argv_sha256"]), pinned_sha(record["entry_sha256"]))

    def observe_probe(proof, deployed):
        from dataclasses import asdict

        require(type(proof) is NormalDeliveryContinuation and type(deployed) is FooDeploymentReadback,
                "foo_deployment_original_probe_locator")
        deployment_pin = digest(asdict(deployed))
        record = protected_record(probe_root / ("probe-" + deployment_pin + ".json"))
        require(type(record) is dict and set(record) == {"schema", "enrollment_sha256", "continuation_sha256",
                "deployment_sha256", "probe"}
                and (record["schema"],record["enrollment_sha256"],record["continuation_sha256"],
                     record["deployment_sha256"]) == ("uif.foo-enrolled-probe-original/1",
                probe_id, continuation_fingerprint(proof), deployment_pin),
                "foo_deployment_original_probe")
        return record["probe"]

    return observe_install, observe_probe
