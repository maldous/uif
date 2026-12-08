"""Owner callbacks for an exact fresh writable Native Author operation.

These callbacks do not commission a path, accept ad hoc caller inputs, install
a launcher, widen the roster, or authorize Review. Production composition
must inject already-enrolled immutable decision, workspace and completion
readers. Unknown effects stay on their original lease.
"""

import asyncio
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

from .effect_authority import Completion, ReleaseReceipt, pinned_sha
from .handoff_store import Hold, digest, require, wire
from .native_model_adapter import Unavailable
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.native_composition import _preserve, workspace_recovery_digest
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_native_author_receipt import _directory_identity, restore_native_author_receipt
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission, _placement
from .stokowski_author_terminal_proof import observe_author_candidate


@dataclass(frozen=True)
class AuthorControlCompletion:
    """Existing Control verdict for an exact retained author-only terminal."""

    completion: Completion
    retained_original_sha256: str
    successor: None = None


@dataclass(frozen=True)
class WritableAuthorRuntime:
    bind_author_dispatch: object
    settle_author_dispatch: object
    resolve_author_admission: object


def bind_writable_author_runtime(*, composition, native_uid, read_admission, observe_workspace,
                                 resolve_terminal_route, read_control_completion):
    """Reuse Native's atomic claim and protected settlement protocols.

    read_admission re-observes the mounted Control pre-claim decision and
    authority. observe_workspace reads the exact retained Native placement.
    resolve_terminal_route derives the enrolled route, not untrusted output.
    read_control_completion is an independently enrolled exact-original reader;
    the ordinary and Assess-only Control attestations cannot satisfy it.
    """
    if (
        type(native_uid) is not int or native_uid <= 0
        or not all(callable(port) for port in (
            read_admission, observe_workspace, resolve_terminal_route, read_control_completion,
        ))
    ):
        raise ValueError("Expected enrolled Writable Native Author inputs")

    remote = composition.remote
    # Exactly one entry per live scoped Author, retained until authoritative
    # release. A cold start has no such custody: its protected original is
    # held for Native reconciliation, never looked up via ordinary admission.
    retained = {}
    retained_lock = Lock()

    def resolve_author_admission(claim):
        if type(claim) is not NativeClaim or claim.project != "UIF":
            return None
        with retained_lock:
            captured = retained.get(claim.lease.fence.scope.key.issue_id)
            if captured is None:
                return None
            original, admission = captured
            if (claim.project, claim.attempt_id, claim.lease.fence) != (
                    original.project, original.attempt_id, original.lease.fence):
                return None
            return admission

    def exact_admission(owner, issue, admission):
        require(
            type(admission) is WritableNativeAuthorAdmission and admission.project == owner.project_name == "UIF"
            and issue.id == admission.assignment.scope.key.issue_id
            and issue.identifier == admission.issue_identifier
            and owner.cfg.workspace.resolved_root().resolve(strict=True) == admission.workspace.parent,
            "writable_author_native_context",
        )

    def current(admission):
        grant = admission.assignment
        claim = remote.read_claim(admission.project, grant.attempts[0], True)
        require(
            type(claim) is NativeClaim and remote.verify_claim(remote.identity, claim) is True
            and claim.project == admission.project and claim.attempt_id == grant.attempts[0]
            and claim.lease.fence.scope == grant.scope and claim.lease.fence.source == grant.source
            and claim.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch
            and claim.lease.expires_at > remote.clock().timestamp(),
            "writable_author_claim_changed",
        )
        return claim

    @contextmanager
    def bind_author_dispatch(owner, issue, admission):
        exact_admission(owner, issue, admission)
        grant = admission.assignment
        require(
            owner.pool is not None and not owner.pool.is_paused(owner.project_name)
            and issue.id not in owner.running and issue.id not in owner.retry_attempts
            and issue.id not in owner.claimed
            and composition._running.get() is None,
            "writable_author_existing_native_original",
        )
        with retained_lock:
            require(issue.id not in retained, "writable_author_existing_native_original")
        require(read_admission("UIF", issue.id, grant.scope_sha256) == admission,
                "writable_author_admission_changed")
        _placement(admission, admission.workspace.parent, native_uid, observe_workspace(admission))
        require(remote.read_claim("UIF", issue.id, False) is None, "writable_author_already_claimed")
        acquired = remote.acquire(grant, grant.attempts[0], project="UIF")
        claim = current(admission)
        require(claim.lease.fence == acquired.lease.fence, "writable_author_claim_changed")
        _placement(admission, admission.workspace.parent, native_uid, observe_workspace(admission))
        with retained_lock:
            require(issue.id not in retained, "writable_author_existing_native_original")
            retained[issue.id] = (claim, admission)
        composition._seen_fences[issue.id] = claim.lease.fence
        composition._private_postimages[issue.id] = workspace_recovery_digest(admission.workspace)
        token = composition._running.set((grant, claim))
        try:
            yield
        finally:
            composition._running.reset(token)

    async def settle_author_dispatch(owner, issue, attempt, admission):
        """Retain a verified terminal; hold until independently accepted, then release once."""
        try:
            exact_admission(owner, issue, admission)
            grant = admission.assignment
            require(owner.running.get(issue.id) is attempt and attempt.state_name == "investigate"
                    and attempt.status in {"succeeded", "settling"}
                    and Path(attempt.workspace_path) == admission.workspace
                    and _directory_identity(admission.workspace) == admission.workspace_directory,
                    "writable_author_terminal_owner")
            claim = await asyncio.to_thread(current, admission)
            record = attempt.settlement_record
            provider = record["provider_receipt"]
            require(type(provider) is dict and provider == attempt.native_provider_receipt
                    and type(provider["author_workspace_receipt"]) is str,
                    "writable_author_terminal_receipt")
            route = resolve_terminal_route(admission, provider)
            require(type(route) is ProviderRoute and route.roles == frozenset({"author"})
                    and route.repository == grant.source.repository
                    and route.project_id == grant.scope.key.project_id
                    and route.workspace_id == grant.scope.key.workspace_id
                    and (provider.get("route_id"), provider.get("client"), provider.get("model"),
                         provider.get("role")) == (route.route_id, route.client, route.model, "author"),
                    "writable_author_terminal_route")
            receipt = restore_native_author_receipt(provider["author_workspace_receipt"].encode("ascii"),
                route=route, operation=provider["invocation"], session_id=provider["session_id"])
            require(
                (receipt.issue_id, receipt.identifier, receipt.scope_sha256, receipt.stage, receipt.role,
                 receipt.run, receipt.attempt, receipt.base_commit, receipt.workspace_directory)
                == (issue.id, issue.identifier, grant.scope_sha256, "investigate", "author",
                    owner._issue_state_runs.get(issue.id, 1), attempt.attempt or 0, grant.source.head,
                    admission.workspace_directory)
                and tuple(state.path for state in receipt.preimage) == admission.approved_paths,
                "writable_author_terminal_scope",
            )
            candidate = await asyncio.to_thread(observe_author_candidate,
                admission.workspace, receipt, expected_tree=grant.source.tree)
            original = {
                "schema": "uif.native-author-only-terminal/1", "attempt_id": claim.attempt_id,
                "fence": asdict(claim.lease.fence), "provider_receipt": provider,
                "workspace": str(admission.workspace), "candidate_sha256": candidate, "successor": None,
            }
            original_sha = digest(original)
            key = grant.claim(remote.identity).request_id
            evidence = admission.workspace / ".git/uif-original-effects"
            await asyncio.to_thread(_preserve, evidence, key + ".author-only-terminal", wire(original))
            # Preserve the owner and slot if no independently observed receipt.
            attempt.status = "settling"
            accepted_sha = digest({"schema": "uif.author-only-completion/1",
                "fence": original["fence"], "attempt_id": claim.attempt_id,
                "claim_request_id": key, "grant_sha256": grant.expected_grant_sha256,
                "original_sha256": original_sha, "candidate_sha256": candidate, "successor": None})
            approved = await read_control_completion(claim, original_sha)
            if approved is None:
                return False
            require(type(approved) is AuthorControlCompletion and type(approved.completion) is Completion
                    and approved.successor is None and approved.retained_original_sha256 == original_sha
                    and approved.completion.fence == claim.lease.fence and approved.completion.accepted is True
                    and approved.completion.receipt_sha256 == accepted_sha,
                    "writable_author_completion_binding")
            pinned_sha(approved.completion.receipt_sha256)
            fresh = await asyncio.to_thread(current, admission)
            require(fresh.lease.fence == claim.lease.fence and owner.running.get(issue.id) is attempt
                    and _directory_identity(admission.workspace) == admission.workspace_directory,
                    "writable_author_terminal_owner_changed")
            expected = {"fence": asdict(fresh.lease.fence), "accepted": True,
                        "receipt_sha256": approved.completion.receipt_sha256}
            observed = await asyncio.to_thread(remote.transport.request, "/v1/completion/read",
                                               {"current": asdict(fresh.lease)}, allow_absent=True)
            require(observed == expected, "writable_author_shared_completion")
            require(await asyncio.to_thread(observe_author_candidate,
                admission.workspace, receipt, expected_tree=grant.source.tree) == candidate,
                "writable_author_candidate_changed_before_release")
            released = await asyncio.to_thread(remote.release, approved.completion)
            require(type(released) is ReleaseReceipt and released.completion == approved.completion,
                    "writable_author_release_receipt")
            await asyncio.to_thread(_preserve, evidence, key + ".author-only-release", wire(asdict(released)))
            with retained_lock:
                captured = retained.get(issue.id)
                if (captured is not None and captured[0].lease.fence == fresh.lease.fence
                        and captured[1] == admission):
                    del retained[issue.id]
            attempt.status = "controller-settled"
            owner._finish_worker_bookkeeping(issue, attempt)
            owner.claimed.discard(issue.id)
            return True
        except (Hold, OSError, TypeError, ValueError, KeyError, RuntimeError, Unavailable):
            # No normal retry, report, UI transition, or mark-Done on this path.
            return False

    return WritableAuthorRuntime(bind_author_dispatch, settle_author_dispatch, resolve_author_admission)
