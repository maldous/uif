"""Detached read-only qualification for the restarted Native Publish owner.

This does not rehydrate the live map, mount a socket, or mint authority. The
enrolled owner provides pure readers for the retained settlement, current
verified delivery and live process identity. Absent restore remains a hold.
"""
from dataclasses import dataclass
from hashlib import sha256
import re

from uif.effect_authority import pinned_sha
from .stokowski_foo_quiesce_owner import Quiesce
from uif.handoff_store import decode, require
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_control_normal_delivery import NormalDeliveryContinuation
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_normal_terminal_completion import continuation_fingerprint


@dataclass(frozen=True)
class ExpectedRestart:
    issue_id: str
    scope_sha256: str
    run: int
    previous: ControlProcessIdentity
    selected: ControlProcessIdentity
    checkpoint_sha256: str
    continuation_sha256: str
    publish_attempt_id: str

    def __post_init__(self):
        require(type(self.issue_id) is str and 0 < len(self.issue_id) < 129
                and type(self.run) is int and self.run > 0
                and type(self.previous) is type(self.selected) is ControlProcessIdentity
                and self.previous.invocation != self.selected.invocation
                and type(self.publish_attempt_id) is str
                and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", self.publish_attempt_id),
                "restarted_publish_expected")
        for value in (self.scope_sha256, self.checkpoint_sha256, self.continuation_sha256):
            pinned_sha(value)


def bind_restarted_publish_readback(*, observe_native, read_settlement, read_current_delivery, now):
    require(all(callable(p) for p in (observe_native, read_settlement, read_current_delivery, now)),
            "restarted_publish_readback_binding")

    def observe(expected):
        require(type(expected) in (ExpectedRestart, Quiesce) and observe_native() == expected.selected,
                "restarted_publish_selected_invocation")
        original = read_settlement(expected.issue_id)
        require(type(original) is bytes and len(original) <= 65536
                and sha256(original).hexdigest() == expected.checkpoint_sha256,
                "restarted_publish_checkpoint_changed")
        record = decode(original, limit=65536)
        require(type(record) is dict and
                (record.get("issue_id"), record.get("scope_sha256"), record.get("run"), record.get("state"))
                == (expected.issue_id, expected.scope_sha256, expected.run, "publish")
                and record.get("phase") in ("report-unknown", "transition"),
                "restarted_publish_checkpoint_binding")
        result = read_current_delivery(expected.issue_id)
        require(type(result) is tuple and len(result) == 2,
                "restarted_publish_continuation_absent")
        proof, current = result
        require(type(proof) is NormalDeliveryContinuation and type(current) is NativeClaim
                and continuation_fingerprint(proof) == expected.continuation_sha256,
                "restarted_publish_exact_continuation")
        binding = proof.candidate.binding
        require((binding.issue_id, binding.scope_sha256, binding.run) ==
                (expected.issue_id, expected.scope_sha256, expected.run)
                and current.project == proof.claim.project == "UIF"
                and current.lease.fence == proof.claim.lease.fence
                and current.attempt_id == dict(proof.stage_attempts).get("publish") == expected.publish_attempt_id
                and current.lease.expires_at > now()
                and record.get("normal_delivery_control_request_id") == proof.control_request_id
                and record.get("normal_delivery_receipt_sha256") == proof.receipt_sha256
                and record.get("normal_delivery_authority_attempt_id") == current.attempt_id,
                "restarted_publish_exact_original")
        require(read_settlement(expected.issue_id) == original
                and read_current_delivery(expected.issue_id) == result
                and observe_native() == expected.selected and current.lease.expires_at > now(),
                "restarted_publish_changed")
        return current

    return observe
