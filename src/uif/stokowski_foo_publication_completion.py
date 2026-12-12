"""Ordinary delivery completion from verified Git publication and deployment.

This evidence never asserts that Linear changed state. Historic terminal
effects and their receipts keep their existing, separate contract.
"""
from dataclasses import asdict
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_retired_deployment_evidence import _canonical_identity
from .stokowski_normal_terminal_completion import continuation_fingerprint

SCHEMA = "uif.foo-publication-completion/1"


def publication_completion(proof, *, publication_operation, canonical, deployment, probe):
    require(type(proof) is NormalDeliveryContinuation and proof.claim.project == "UIF"
            and proof.claim.attempt_id == dict(proof.stage_attempts)["publish"]
            and type(publication_operation) is str and re.fullmatch(r"[0-9a-f]{32}", publication_operation),
            "foo_publication_completion_original")
    binding = proof.candidate.binding
    # Same merge identity validation used by the retired deployment reader,
    # without constructing or reading any Linear terminal original.
    from types import SimpleNamespace
    original = SimpleNamespace(issue_id=binding.issue_id, scope_sha256=binding.scope_sha256,
        repository=binding.repo, candidate=binding.candidate, run=binding.run)
    identity = _canonical_identity(original, canonical)
    require(identity["binding"] == asdict(binding), "foo_publication_completion_candidate")
    merge = identity["merge_commit"]
    _validate_deployed(proof, merge, deployment, probe)
    return {"schema": SCHEMA, "project": proof.claim.project, "issue_id": binding.issue_id,
            "scope_sha256": binding.scope_sha256, "candidate": binding.candidate,
            "run": binding.run, "publication_operation": publication_operation,
            "continuation_sha256": continuation_fingerprint(proof),
            "publish_attempt": proof.claim.attempt_id, "canonical_sha256": digest(identity),
            "deployment": deployment, "probe": probe}


def _validate_deployed(proof, merge, deployment, probe):
    binding = proof.candidate.binding
    require(type(deployment) is dict
            and set(deployment) == {"installation_sha256", "release_sha256",
                                    "source_commit", "verification_sha256"}
            and deployment["source_commit"] == merge
            and deployment["installation_sha256"] == proof.installation_sha256,
            "foo_publication_completion_deployment")
    for name in ("release_sha256", "verification_sha256"):
        pinned_sha(deployment[name])
    require(type(probe) is dict and set(probe) == {"schema", "issue_id", "candidate",
            "source_commit", "outcome", "model_calls", "live_effects", "receipt_sha256",
            "deployment_sha256"}
            and (probe["schema"], probe["issue_id"], probe["candidate"], probe["source_commit"],
                 probe["outcome"], probe["deployment_sha256"]) ==
                ("uif.native-issue-readback/1", binding.issue_id, binding.candidate, merge,
                 "passed", digest(deployment))
            and type(probe["model_calls"]) is int and probe["model_calls"] == 0
            and probe["live_effects"] is False, "foo_publication_completion_probe")
    pinned_sha(probe["receipt_sha256"])


def validate_publication_completion(record, proof):
    """Validate a typed capture from Control's independently enrolled reader."""
    require(type(record) is dict and set(record) == {"schema", "project", "issue_id", "scope_sha256",
            "candidate", "run", "publication_operation", "continuation_sha256", "publish_attempt",
            "canonical_sha256", "deployment", "probe"}
            and type(proof) is NormalDeliveryContinuation, "foo_publication_completion_shape")
    binding = proof.candidate.binding
    require((record["schema"], record["project"], record["issue_id"], record["scope_sha256"],
             record["candidate"], record["run"], record["publish_attempt"]) ==
            (SCHEMA, proof.claim.project, binding.issue_id, binding.scope_sha256, binding.candidate,
             binding.run, proof.claim.attempt_id)
            and proof.claim.project == "UIF"
            and record["publish_attempt"] == dict(proof.stage_attempts)["publish"]
            and record["continuation_sha256"] == continuation_fingerprint(proof)
            and type(record["publication_operation"]) is str
            and re.fullmatch(r"[0-9a-f]{32}", record["publication_operation"]),
            "foo_publication_completion_original")
    pinned_sha(record["canonical_sha256"])
    deployment = record["deployment"]
    merge = deployment.get("source_commit") if type(deployment) is dict else None
    require(type(merge) is str and re.fullmatch(r"[0-9a-f]{40}", merge),
            "foo_publication_completion_merge")
    _validate_deployed(proof, merge, deployment, record["probe"])
    return record


async def observe_publication_completion(proof, *, read_publication, read_deployment, read_probe):
    """Bracket the readback; a change never produces a completion."""
    require(all(callable(read) for read in (read_publication, read_deployment, read_probe)),
            "foo_publication_completion_readers")
    operation, canonical = await read_publication(proof)
    deployed = await read_deployment(proof)
    probe = await read_probe(proof, deployed)
    record = publication_completion(proof, publication_operation=operation,
                                    canonical=canonical, deployment=deployed, probe=probe)
    require(await read_publication(proof) == (operation, canonical)
            and await read_deployment(proof) == deployed
            and await read_probe(proof, deployed) == probe, "foo_publication_completion_changed")
    return record
