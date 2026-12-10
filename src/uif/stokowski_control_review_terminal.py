"""Let enrolled Control attest an independently verified normal Review result."""
from dataclasses import asdict
import os
from pathlib import Path

from .effect_authority import AuthorityIdentity, pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_control_normal_delivery import NormalDeliveryContinuation


def bind_normal_review_attestation(*, read_continuation, read_terminal, transport, journal_root,
                                   control_identity, installation_sha256, control_uid=983):
    """Both readers are fixed owner ports. The initiator supplies only a locator and digest."""
    from .stokowski_normal_review_terminal import (
        normal_review_terminal_sha256, validate_normal_review_terminal,
    )
    installation = pinned_sha(installation_sha256)
    require(type(control_identity) is AuthorityIdentity and callable(read_continuation)
            and callable(read_terminal) and callable(getattr(transport, "request", None))
            and type(control_uid) is int and control_uid > 0, "normal_review_control_binding")
    root = Path(journal_root)

    def attest(hint, expected_terminal_sha256):
        require(os.geteuid() == control_uid and type(hint) is OrdinaryAdmissionCandidate
                and hint.project == "UIF", "normal_review_control_owner")
        expected = pinned_sha(expected_terminal_sha256)
        proof = read_continuation(hint)
        require(type(proof) is NormalDeliveryContinuation and proof.control_identity == control_identity
                and proof.installation_sha256 == installation
                and proof.assignment.scope.key.issue_id == hint.issue_id
                and proof.assignment.scope_sha256 == hint.scope_sha256
                and proof.claim.project == hint.project, "normal_review_control_original")
        stages = dict(proof.stage_attempts)
        review, publish = stages["independent-review"], stages["publish"]
        require(proof.claim.attempt_id in (review, publish), "normal_review_control_stage")
        fence = asdict(proof.claim.lease.fence)
        operation = digest({"schema": "uif.normal-review-to-publish/1", "fence": fence,
                            "continuation": proof.control_request_id, "review": review, "publish": publish})
        body = {"request_id": operation, "fence": fence, "previous": review, "successor": publish,
                "terminal_receipt_sha256": expected}
        record = wire({"installation": installation, "control": asdict(control_identity),
                       "candidate_sha256": proof.candidate_sha256, "body": body})
        name = operation + ".review-terminal"
        directory = root / "review-terminals"
        # The issuer has sole write access to this private journal. An existing
        # reservation can only observe the one registered authority result.
        new_original = not (directory / name).exists()
        if new_original:
            require(proof.claim.attempt_id == review, "normal_review_control_original_missing")
            captured = read_terminal(hint, proof)
            validate_normal_review_terminal(captured, proof)
            require(normal_review_terminal_sha256(captured) == expected, "normal_review_capture_changed")
        reservation = _retain_handoff_original(directory, name, record, 16384)
        result = {"terminal_receipt_sha256": expected}
        if reservation.created:
            require(new_original, "normal_review_reservation_disappeared")
            reply = transport.request("/v1/attempt/attest", body)
        else:
            reply = transport.request("/v1/transition/original", {
                "installation_sha256": installation, "session_id": control_identity.session_id,
                "request_id": operation,
            }, allow_absent=True)
        require(reply == result, "normal_review_attestation_unconfirmed")
        return reply

    return attest
