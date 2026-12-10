"""Resolve a genuine independent Review before reserving its normal Publish attempt."""
import asyncio
from contextlib import contextmanager
from functools import wraps
import logging

from .effect_authority import pinned_sha
from .handoff_store import Hold, require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_normal_review_terminal import (
    continuation_fingerprint, normal_review_terminal_sha256, validate_normal_review_terminal,
)

log = logging.getLogger(__name__)


def install_review_publish_gate(composition, *, read_terminal, attest_terminal, issue_scopes):
    """Install on the selected Native instance. Both evidence ports belong to enrolled owners."""
    require(callable(read_terminal) and callable(attest_terminal)
            and callable(getattr(composition, "bind_dispatch", None))
            and not getattr(composition.bind_dispatch, "_uif_review_publish_gate", False),
            "normal_review_publish_gate_binding")
    scopes = {issue_id: pinned_sha(scope) for issue_id, scope in issue_scopes.items()}
    require(scopes and all(type(issue_id) is str and issue_id for issue_id in scopes),
            "normal_review_publish_gate_scopes")
    original = composition.bind_dispatch
    pending = {}
    confirmed = {}

    def active_owner(owner):
        registered, loop = composition.ordinary_native_broker()._owner("UIF")
        return (registered is owner and loop is asyncio.get_running_loop()
                and owner.pool is not None and not owner.pool.is_paused("UIF"))

    def current(owner, hint):
        require(active_owner(owner), "normal_review_publish_owner_inactive")
        proof = composition.normal_delivery_proof(hint.issue_id)
        require(type(proof) is NormalDeliveryContinuation and proof.claim.project == hint.project
                and proof.assignment.scope.key.issue_id == hint.issue_id
                and proof.assignment.scope_sha256 == hint.scope_sha256,
                "normal_review_publish_original_changed")
        remote = composition.remote
        claim = remote.read_claim(hint.project, hint.issue_id, False)
        require(claim is not None and claim.project == hint.project
                and claim.lease.fence == proof.claim.lease.fence
                and remote.verify_claim(remote.identity, claim) is True
                and claim.lease.expires_at > remote.clock().timestamp(),
                "normal_review_publish_claim_changed")
        return proof, claim.attempt_id

    async def confirm(owner, hint, key):
        try:
            capture = await read_terminal(hint)
            proof, attempt = current(owner, hint)
            require(continuation_fingerprint(proof) == key
                    and attempt == dict(proof.stage_attempts)["independent-review"],
                    "normal_review_publish_review_changed")
            validate_normal_review_terminal(capture, proof)
            terminal = normal_review_terminal_sha256(capture)
            # Control calls back into this same Native event loop to authenticate
            # the registered evidence independently before writing the stage edge.
            receipt = await asyncio.to_thread(attest_terminal, hint, terminal)
            proof, attempt = current(owner, hint)
            require(continuation_fingerprint(proof) == key
                    and attempt in (dict(proof.stage_attempts)["independent-review"],
                                    dict(proof.stage_attempts)["publish"])
                    and receipt == {"terminal_receipt_sha256": terminal},
                    "normal_review_publish_unconfirmed")
            confirmed[hint.issue_id] = key
            wake = getattr(owner, "_uif_request_refill", None)
            if callable(wake):
                wake()
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
            log.info("UIF review confirmation pending for issue %s (%s)",
                     hint.issue_id, type(error).__name__)
        finally:
            pending.pop(hint.issue_id, None)

    @wraps(original)
    @contextmanager
    def bind(owner, issue, scope_sha, record, *, stage=None):
        if stage == "publish" and owner.project_name == "UIF" and issue.id in scopes:
            require(scope_sha == scopes[issue.id], "normal_review_publish_scope_changed")
            hint = OrdinaryAdmissionCandidate(owner.project_name, issue.id, scope_sha)
            proof, attempt = current(owner, hint)
            stages = dict(proof.stage_attempts)
            require(record.get("attempt") == stages["publish"]
                    and attempt in (stages["independent-review"], stages["publish"]),
                    "normal_review_publish_stage_changed")
            key = continuation_fingerprint(proof)
            if attempt != stages["publish"] and confirmed.get(issue.id) != key:
                if issue.id not in pending:
                    pending[issue.id] = asyncio.get_running_loop().create_task(confirm(owner, hint, key))
                # No stage transition original has been reserved by this pass.
                raise Hold("normal_review_publish_awaiting_control")
        with original(owner, issue, scope_sha, record, stage=stage) as result:
            yield result

    bind._uif_review_publish_gate = True
    composition.bind_dispatch = bind
    return bind
