"""Ordinary delivery completion from verified Git publication and deployment.

This evidence never asserts that Linear changed state. Historic terminal
effects and their receipts keep their existing, separate contract.
"""
from dataclasses import asdict
import re

from .effect_authority import pinned_sha
import time
from .stokowski_diagnostics import record_diagnostic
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
    started = time.monotonic()
    operation, canonical = await read_publication(proof)
    deployed = await read_deployment(proof)
    probe = await read_probe(proof, deployed)
    record = publication_completion(proof, publication_operation=operation,
                                    canonical=canonical, deployment=deployed, probe=probe)
    require(await read_publication(proof) == (operation, canonical)
            and await read_deployment(proof) == deployed
            and await read_probe(proof, deployed) == probe, "foo_publication_completion_changed")
    record_diagnostic("control", "publication", "verified", "stable-publication-deployment-probe", started, operation=operation)
    return record


class FooPublicationCompletionJournal:
    """Retain the attested original independently of Linear's issue status."""

    def __init__(self, root):
        from pathlib import Path
        require(isinstance(root, Path) and root.is_absolute() and ".." not in root.parts,
                "foo_publication_journal_binding")
        self.root = root

    @staticmethod
    def _formation(project, issue_id, scope_sha256):
        from uuid import UUID
        try:
            canonical = str(UUID(issue_id))
        except (TypeError, ValueError, AttributeError):
            canonical = None
        require(project == "UIF" and type(issue_id) is str and issue_id == canonical,
                "foo_publication_journal_formation")
        return digest({"project": project, "issue_id": issue_id, "scope_sha256": pinned_sha(scope_sha256)})

    def record(self, capture, proof, attestation):
        from .handoff_store import wire
        from .stokowski_cloudflare.native_composition import _retain_handoff_original
        from .stokowski_normal_delivery_transport import continuation_document

        validated = validate_publication_completion(capture, proof)
        pin = digest(validated)
        expected = {"completion": {"fence": asdict(proof.claim.lease.fence), "accepted": True,
                                   "receipt_sha256": pin}}
        require(attestation == expected, "foo_publication_journal_attestation")
        formation = self._formation(capture["project"], capture["issue_id"], capture["scope_sha256"])
        raw = wire({"schema": "uif.foo-publication-journal/1", "capture": validated,
                    "continuation": continuation_document(proof), "attestation": attestation})
        _retain_handoff_original(self.root, pin + ".original", raw, 65536)
        _retain_handoff_original(self.root, formation + ".formation", pin.encode("ascii"), 64)
        return pin

    def _read(self, name, limit):
        from .stokowski_cloudflare.native_composition import _handoff_directory, _retained_handoff_bytes

        try:
            with _handoff_directory(self.root) as fd:
                return _retained_handoff_bytes(fd, name, limit)
        except FileNotFoundError:
            return None

    def read_original(self, pin):
        from .handoff_store import decode, wire
        from .stokowski_normal_delivery_transport import parse_continuation

        pin = pinned_sha(pin)
        raw = self._read(pin + ".original", 65536)
        if raw is None:
            return None
        row = decode(raw, limit=65536)
        require(type(row) is dict and set(row) == {"schema", "capture", "continuation", "attestation"}
                and row["schema"] == "uif.foo-publication-journal/1" and raw == wire(row),
                "foo_publication_journal_original")
        proof = parse_continuation(row["continuation"])
        capture = validate_publication_completion(row["capture"], proof)
        require(digest(capture) == pin and row["attestation"] == {"completion": {
            "fence": asdict(proof.claim.lease.fence), "accepted": True, "receipt_sha256": pin}},
            "foo_publication_journal_attestation")
        return capture, proof

    def read_formation(self, project, issue_id, scope_sha256):
        name = self._formation(project, issue_id, scope_sha256)
        raw = self._read(name + ".formation", 64)
        if raw is None:
            return None, None, None
        pin = pinned_sha(raw.decode("ascii"))
        original = self.read_original(pin)
        require(original is not None and self._formation(original[0]["project"],
            original[0]["issue_id"], original[0]["scope_sha256"]) == name,
            "foo_publication_journal_formation_changed")
        return pin, *original

    def completed(self, project, issue_id, scope_sha256):
        pin, _, _ = self.read_formation(project, issue_id, scope_sha256)
        return pin is not None
