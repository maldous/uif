"""Control-owner custody seam for a single admitted Morgan hosted start."""

from dataclasses import asdict, dataclass
from hashlib import sha256
from time import time
from typing import Literal

from .effect_authority import Operation, TerminalEffect, pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .quota_handoff import token
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retain_handoff_original, _retained_handoff_bytes,
)

_LIMIT = 4096


@dataclass(frozen=True)
class MorganStartOriginal:
    dispatch_id: str
    installation_sha256: str
    grant_request_id: str
    grant_sha256: str
    morgan_session_id: str
    target_task_id: str

    def __post_init__(self):
        for value in (self.dispatch_id, self.installation_sha256, self.grant_sha256):
            pinned_sha(value)
        for value in (self.grant_request_id, self.morgan_session_id, self.target_task_id):
            token(value)

    @property
    def start_id(self):
        return digest({"kind": "morgan-hosted-start", "original": asdict(self)})


@dataclass(frozen=True)
class MorganHostedAcknowledgement:
    """Platform-backed evidence reported by an authenticated hosted port."""

    original: MorganStartOriginal
    start_id: str
    platform_run_id: str
    state: Literal["accepted", "queued", "completed"]


def _verified_acknowledgement(receipt, original, directory):
    require(type(receipt) is MorganHostedAcknowledgement
            and type(receipt.original) is MorganStartOriginal
            and receipt.original == original
            and type(receipt.start_id) is str and receipt.start_id == original.start_id
            and type(receipt.state) is str
            and receipt.state in ("accepted", "queued", "completed"),
            "morgan_hosted_receipt_unverified")
    try:
        require(type(receipt.platform_run_id) is str, "morgan_hosted_receipt_unverified")
        token(receipt.platform_run_id)
        # Pin the first authenticated run identity while allowing its state to advance.
        _retain_handoff_original(directory, original.dispatch_id + ".morgan-hosted-run",
                                 wire({"start_id": original.start_id, "platform_run_id": receipt.platform_run_id}),
                                 _LIMIT)
    except (OSError, ValueError):
        raise Hold("morgan_hosted_receipt_unverified") from None
    return receipt


def reconcile_hosted_start(dispatch_id, *, original_directory, observe_original,
                           admitted_original=None, submit_original=None):
    """Use an existing protected owner's journal and verified hosted ports.

    Only the admission owner may supply admitted_original, from the verified
    grant acknowledgment and exact original target. No callback is invoked to
    issue a grant. The owner must mount one existing private operation namespace
    for all contenders for this dispatch. A replacement supplies only its
    retained dispatch ID and an observe port.

    The lifetime of the start permission is one call by the durable writer.
    Ports take the retained original, including its stable start_id. They
    return a MorganHostedAcknowledgement with a platform-issued run ID, or
    None if unresolved. The ports authenticate the platform evidence. This
    seam verifies the acknowledgment's exact binding and preserves its state.
    The observe port must not wake, resubmit, or infer permission from absence.
    """
    pinned_sha(dispatch_id)
    require(callable(observe_original), "morgan_hosted_observer_unavailable")
    if admitted_original is not None:
        require(type(admitted_original) is MorganStartOriginal
                and admitted_original.dispatch_id == dispatch_id,
                "morgan_hosted_original_binding")
    name = dispatch_id + ".morgan-hosted-start"
    created = False
    with _handoff_directory(original_directory) as fd:
        try:
            raw = _retained_handoff_bytes(fd, name, _LIMIT)
        except FileNotFoundError:
            require(admitted_original is not None and callable(submit_original),
                    "morgan_hosted_original_unavailable")
            try:
                _publish_private_original(fd, name, wire(asdict(admitted_original)),
                                          prefix=".morgan-hosted-start-")
                created = True
            except FileExistsError:
                pass
            raw = _retained_handoff_bytes(fd, name, _LIMIT)

    try:
        original = MorganStartOriginal(**decode(raw, limit=_LIMIT))
        require(original.dispatch_id == dispatch_id and raw == wire(asdict(original))
                and (admitted_original is None or original == admitted_original),
                "morgan_hosted_original_binding")
    except (TypeError, ValueError):
        raise Hold("morgan_hosted_original_binding") from None

    if created:
        try:
            receipt = submit_original(original)
        except OSError:
            receipt = None
        if receipt is not None:
            return _verified_acknowledgement(receipt, original, original_directory)

    try:
        receipt = observe_original(original)
    except OSError:
        raise Hold("morgan_hosted_start_unknown") from None
    require(receipt is not None, "morgan_hosted_start_unknown")
    return _verified_acknowledgement(receipt, original, original_directory)


@dataclass(frozen=True)
class MorganWorkResult:
    """Authenticated owner readback for one hosted work product."""

    start_id: str
    platform_run_id: str
    attempt_id: str
    terminal: TerminalEffect
    text: str


def observe_hosted_work_result(original, *, original_directory, operation, attempt_id,
                               observe_original, read_current_claim, read_verified_result, clock=time):
    """Read an already admitted original for independent native settlement.

    Control supplies its exact-history observer and an authenticated work-result
    reader. The latter must verify the retained output against its terminal
    receipt, including the hosted start, platform run and attempt. Native
    supplies a current, unexpired claim reader scoped to the exact Linear issue.
    This observer has no submit, claim, settlement or release capability.
    """
    require(type(original) is MorganStartOriginal and type(operation) is Operation,
            "morgan_work_original_binding")
    token(attempt_id)
    issue_id = operation.fence.scope.key.issue_id

    def check_claim():
        claim = read_current_claim(issue_id)
        require(type(claim) is NativeClaim and claim.attempt_id == attempt_id
                and claim.lease.fence == operation.fence and clock() < claim.lease.expires_at,
                "morgan_work_claim_changed")

    check_claim()
    receipt = reconcile_hosted_start(original.dispatch_id, original_directory=original_directory,
                                    observe_original=observe_original)
    require(receipt.original == original and receipt.state == "completed", "morgan_work_turn_incomplete")
    result = read_verified_result(receipt, operation, attempt_id)
    require(type(result) is MorganWorkResult and result.start_id == receipt.start_id
            and result.platform_run_id == receipt.platform_run_id and result.attempt_id == attempt_id
            and type(result.terminal) is TerminalEffect and result.terminal.operation == operation
            and result.terminal.status == "verified" and type(result.text) is str and result.text.strip(),
            "morgan_work_result_unverified")
    check_claim()
    _retain_handoff_original(original_directory, original.dispatch_id + ".morgan-work-result",
                             wire({"start_id": receipt.start_id, "platform_run_id": receipt.platform_run_id,
                                   "attempt_id": attempt_id, "terminal": asdict(result.terminal),
                                   "text_sha256": sha256(result.text.encode()).hexdigest()}), _LIMIT)
    return result
