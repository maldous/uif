"""Independent Control consumer for an exact, already-retained Author terminal."""
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from time import time

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import digest, require, wire
from ..quota_handoff import token
from .native_composition import _retain_handoff_original
from .shared_admission import NativeClaim


@dataclass(frozen=True)
class ObservedAuthorTerminal:
    """Accepted only from the mounted exact Native terminal and custody reader."""
    claim: NativeClaim
    claim_request_id: str
    grant_sha256: str
    original_sha256: str
    candidate_sha256: str


def author_terminal_packet(evidence, attempt_id, original_sha256, *, now):
    require(type(evidence) is ObservedAuthorTerminal and type(evidence.claim) is NativeClaim,
            "author_control_original_type")
    claim = evidence.claim
    fence = claim.lease.fence
    require(claim.project == "UIF" and claim.attempt_id == token(attempt_id)
            and evidence.original_sha256 == pinned_sha(original_sha256)
            and claim.lease.expires_at > now
            and fence.scope.repository_id == "1447590493"
            and fence.scope.key.project_id == "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
            and (fence.source.repository, fence.source.branch) == ("maldous/uif", "develop"),
            "author_control_original_scope")
    signed = {"fence": asdict(fence), "attempt_id": attempt_id,
              "claim_request_id": token(evidence.claim_request_id),
              "grant_sha256": pinned_sha(evidence.grant_sha256),
              "original_sha256": evidence.original_sha256,
              "candidate_sha256": pinned_sha(evidence.candidate_sha256)}
    receipt = digest({"schema": "uif.author-only-completion/1", **signed, "successor": None})
    request = {"schema": "uif.author-only-attestation/1", **signed, "receipt_sha256": receipt}
    return {
        "schema": "uif.foo-author-terminal-binding/1", "lease": asdict(claim.lease),
        "completion": {"fence": signed["fence"], "accepted": True, "receipt_sha256": receipt},
        "attestation": dict(request, request_id=digest(request)),
    }


def bind_author_only_control(*, journal, identity, installation_sha256, transport,
                             observe_terminal, register_independent_pin, clock=time):
    """Never auto-approve, advance the issue, or replay an uncertain send."""
    require(isinstance(journal, Path) and journal.is_absolute() and ".." not in journal.parts
            and type(identity) is AuthorityIdentity and os.getuid() == os.geteuid() == 983
            and callable(getattr(transport, "request", None))
            and callable(observe_terminal) and callable(register_independent_pin) and callable(clock),
            "author_control_binding")
    pinned_sha(installation_sha256)

    def process(attempt_id, original_sha256):
        token(attempt_id)
        pinned_sha(original_sha256)
        first = observe_terminal(attempt_id, original_sha256)
        if first is None:
            return None
        packet = author_terminal_packet(first, attempt_id, original_sha256, now=clock())
        status = transport.request("/v1/status")
        require(type(status) is dict and status.get("role") == "control" and status.get("stopped") is False
                and status.get("installation_sha256") == status.get("commissioned_sha256") == installation_sha256
                and status.get("coordinator_epoch") == first.claim.lease.fence.coordinator_epoch
                and all(status.get(k) == v for k, v in asdict(identity).items())
                and identity.session_id != first.claim.lease.fence.owner_session,
                "author_control_identity")
        request = packet["attestation"]
        expected = {"completion": packet["completion"]}
        original = {"installation_sha256": installation_sha256, "session_id": identity.session_id,
                    "request_id": request["request_id"]}
        require(register_independent_pin(packet) == {"attestation_sha256": digest(request)},
                "author_control_pin_unverified")
        observed = transport.request("/v1/transition/original", original, allow_absent=True)
        if observed is not None:
            require(observed == expected, "author_control_receipt_changed")
            return observed
        again = observe_terminal(attempt_id, original_sha256)
        require(again == first and author_terminal_packet(again, attempt_id, original_sha256, now=clock()) == packet,
                "author_control_original_changed")
        reservation = _retain_handoff_original(
            journal, request["request_id"] + ".author-only-attest", wire(request), 8192)
        if not reservation.created:
            return None
        require(transport.request("/v1/completion/author-only/attest", request) == expected,
                "author_control_attestation_unverified")
        observed = transport.request("/v1/transition/original", original, allow_absent=True)
        require(observed == expected, "author_control_attestation_unobserved")
        return observed

    return process
