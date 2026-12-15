"""Owner callbacks for an exact fresh writable Native Author operation.

These callbacks do not commission a path, accept ad hoc caller inputs, install
a launcher, widen the roster, or authorize Review. Production composition
must inject already-enrolled immutable decision, workspace and completion
readers. Unknown effects stay on their original lease.
"""

import asyncio
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

from .stokowski_diagnostics import record_diagnostic, terminal_refusal
from .effect_authority import Completion, ReleaseReceipt, pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .native_model_adapter import Unavailable
from .stokowski_author_admission_record import author_admission_record
from .provider_pool import ProviderRoute
from .shared_issue_coordinator import _fence
from .stokowski_cloudflare.native_composition import (
    _bound_writable_author, _retain_handoff_original, workspace_recovery_digest,
)
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_native_author_receipt import _directory_identity, restore_native_author_receipt
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission, _placement
from .stokowski_author_terminal_proof import _read_original, observe_author_candidate, read_author_terminal_proof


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
    observe_no_start_baseline: object


def no_start_lookup(record, attempt):
    """Select a reader, never certify an outcome or construct a terminal."""
    if (record.get("provider_receipt") is not None
            or getattr(attempt, "native_provider_receipt", None) is not None):
        return False
    intent = record.get("provider_intent")
    live = getattr(attempt, "native_author_no_start", None)
    hint = record.get("scoped_author_no_start")
    if intent is None and record.get("provider_outcome") is None:
        return (record.get("original_status") == "failed" and live in (None, "no-route")
                and hint in (None, "no-route"))
    return (type(intent) is dict and intent.get("role") == "author"
            and record.get("provider_outcome") == "not-invoked"
            and live in (None, "confirmed-not-invoked")
            and hint in (None, "confirmed-not-invoked"))


def author_no_start_record(admission, fence, baseline, reason):
    require(reason in ("no-route", "confirmed-not-invoked"), "writable_author_unproven_no_start")
    return {"schema": "uif.native-author-only-no-start/1",
            "attempt_id": admission.assignment.attempts[0], "fence": asdict(fence),
            "workspace": str(admission.workspace), "candidate_sha256": baseline,
            "no_start": reason, "successor": None}


def bind_writable_author_runtime(*, composition, native_uid, read_admission, observe_workspace,
                                 resolve_terminal_route, read_control_completion,
                                 read_retained_decision=None):
    """Reuse Native's atomic claim and protected settlement protocols.

    read_admission re-observes the mounted Control pre-claim decision and
    authority. observe_workspace reads the exact retained Native placement.
    resolve_terminal_route derives the enrolled route, not untrusted output.
    read_control_completion is an independently enrolled exact-original reader;
    the ordinary and Assess-only Control attestations cannot satisfy it.
    read_retained_decision reads the same protected decision after admission,
    never the fresh grant check or a replacement request.
    """
    if (
        type(native_uid) is not int or native_uid <= 0
        or not all(callable(port) for port in (
            read_admission, observe_workspace, resolve_terminal_route, read_control_completion,
        ))
    ):
        raise ValueError("Expected enrolled Writable Native Author inputs")

    if read_retained_decision is not None and not callable(read_retained_decision):
        raise ValueError("Expected enrolled retained Author decision reader")
    remote = composition.remote
    # A cold start rehydrates only the matching independently enrolled
    # decision and the protected admission journal. Never use fresh admission.
    retained = {}
    # This is the live callback's identity, not a persisted substitute for proof.
    # On cold recovery only the independently retained terminal can be read.
    pending_no_start = {}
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

    def key_for(admission):
        return admission.assignment.claim(remote.identity).request_id

    def evidence_for(admission):
        return admission.workspace / ".git/uif-original-effects"

    def retain(admission, suffix, value):
        return _retain_handoff_original(
            evidence_for(admission), key_for(admission) + suffix, wire(value), 256 * 1024)

    def read(admission, suffix):
        try:
            raw = _read_original(admission.workspace, admission.workspace_directory, key_for(admission) + suffix)
        except FileNotFoundError:
            return None
        value = decode(raw, limit=256 * 1024)
        require(wire(value) == raw, "writable_author_original_wire")
        return value

    def restore_admission(owner, issue, record):
        marker = record["scoped_author_original"]
        require(callable(read_retained_decision) and type(marker) is dict
                and marker.keys() == {"attempt_id", "scope_sha256", "workspace_sha256"}
                and record.get("scope_sha256") == marker["scope_sha256"],
                "writable_author_retained_scope")
        admission = read_retained_decision("UIF", issue.id, pinned_sha(marker["scope_sha256"]))
        exact_admission(owner, issue, admission)
        require(admission.assignment.attempts == (marker["attempt_id"],)
                and admission.assignment.scope_sha256 == marker["scope_sha256"]
                and admission.placement_sha256 == marker["workspace_sha256"],
                "writable_author_retained_decision")
        return admission

    def retained_fence(admission, claim):
        saved = read(admission, ".author-only-admission")
        require(type(saved) is dict and type(saved.get("fence")) is dict,
                "writable_author_retained_admission")
        fence = _fence(saved["fence"])
        grant = admission.assignment
        require(saved == author_admission_record(admission, fence, pinned_sha(saved["baseline_sha256"]))
                and fence.scope == grant.scope and fence.source == grant.source
                and fence.coordinator_epoch == grant.expected_coordinator_epoch
                and (fence.authority_id, fence.deployment_sha256, fence.policy_sha256, fence.owner_session) ==
                (remote.identity.authority_id, remote.identity.deployment_sha256,
                 remote.identity.policy_sha256, remote.identity.session_id)
                and (claim is None or claim.lease.fence == fence),
                "writable_author_retained_fence")
        return fence, saved["baseline_sha256"]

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
        require(read(admission, ".author-only-admission") is None, "writable_author_retained_admission_exists")
        require(remote.read_claim("UIF", issue.id, False) is None, "writable_author_already_claimed")
        acquired = remote.acquire(grant, grant.attempts[0], project="UIF")
        claim = current(admission)
        require(claim.lease.fence == acquired.lease.fence, "writable_author_claim_changed")
        _placement(admission, admission.workspace.parent, native_uid, observe_workspace(admission))
        baseline = workspace_recovery_digest(admission.workspace, exclude_native_settlement=True)
        retain(admission, ".author-only-admission", author_admission_record(admission, claim.lease.fence, baseline))
        with retained_lock:
            require(issue.id not in retained, "writable_author_existing_native_original")
            retained[issue.id] = (claim, admission)
        composition._seen_fences[issue.id] = claim.lease.fence
        composition._private_postimages[issue.id] = workspace_recovery_digest(admission.workspace)
        def verify_scoped():
            # Fresh admission requires an *unclaimed* grant. On worker entry
            # authenticate the inherited original against the protected leaf
            # and its retained workspace journal instead of issuing it again.
            exact_admission(owner, issue, admission)
            require(callable(read_retained_decision)
                    and resolve_author_admission(claim) == admission
                    and read_retained_decision("UIF", issue.id, grant.scope_sha256) == admission
                    and _directory_identity(admission.workspace) == admission.workspace_directory,
                    "writable_author_retained_decision_changed")
            return retained_fence(admission, claim) == (claim.lease.fence, baseline)

        async def verify_bootstrap(worker, path):
            # Revalidate the existing checkout before delegating to Core.
            # Never pass a writable claim to the ordinary no-write verifier.
            task = asyncio.current_task()
            attempt = owner.running.get(issue.id)

            def same_worker():
                return (worker is owner and path == admission.workspace
                        and composition._running.get() is pair and attempt is not None
                        and owner.running.get(issue.id) is attempt
                        and owner._tasks.get(issue.id) is task and task is not None
                        and not task.cancelling() and issue.id in owner.claimed
                        and issue.id in owner._slot_held
                        and owner._issue_state_runs.get(issue.id, 1) == 1
                        and attempt.state_name == "investigate" and attempt.attempt in (None, 0)
                        and owner.pool is not None and not owner.pool.is_paused(owner.project_name))

            require(same_worker(), "writable_author_bootstrap_owner")
            observed = await asyncio.to_thread(workspace_recovery_digest, path,
                                               exclude_native_settlement=True)
            require(observed == baseline and same_worker(), "writable_author_bootstrap_checkout")
            live = await asyncio.to_thread(composition.current, issue.id)
            require(live.lease.fence == claim.lease.fence and live.attempt_id == claim.attempt_id
                    and same_worker(), "writable_author_bootstrap_claim")

        pair = (grant, claim)
        token = composition._running.set(pair)
        scoped = _bound_writable_author.set((composition, pair, verify_scoped, verify_bootstrap))
        try:
            yield
        finally:
            _bound_writable_author.reset(scoped)
            composition._running.reset(token)

    async def settle_author_dispatch(owner, issue, attempt, admission):
        """Reconcile only this exact Author original; never replay a provider."""
        started = time.monotonic()
        try:
            restoring = admission is None
            record = getattr(attempt, "settlement_record", None)
            if record is None:
                record_diagnostic("author", "terminal", "hold", "author_terminal_record_missing", started)
                return False  # Never infer a provider outcome from missing evidence.
            delivery = record.get("scoped_author_delivery") is True
            live = getattr(attempt, "native_author_no_start", None)
            if delivery:
                require(no_start_lookup(record, attempt), "writable_author_unproven_no_start")
            if restoring:
                admission = await asyncio.to_thread(restore_admission, owner, issue, record)
            exact_admission(owner, issue, admission)
            pending = pending_no_start.get(issue.id)
            if (delivery and not restoring and attempt.status == "failed"
                    and live in ("no-route", "confirmed-not-invoked")
                    and owner.running.get(issue.id) is attempt):
                pending = pending_no_start[issue.id] = (attempt, record, admission, live)
                # Core revisits only settling attempts. Preserve the positive
                # observation across a transient pre-terminal read refusal.
                attempt.status = "settling"
            retrying_original = (delivery and pending is not None and pending[0] is attempt
                                 and pending[1] is record and pending[2] == admission and pending[3] == live
                                 and attempt.status == "settling")
            grant = admission.assignment
            require(owner.running.get(issue.id) is attempt and attempt.state_name == "investigate"
                    and (not getattr(attempt, "workspace_path", None)
                         or Path(attempt.workspace_path) == admission.workspace)
                    and _directory_identity(admission.workspace) == admission.workspace_directory,
                    "writable_author_terminal_owner")
            release_intent = await asyncio.to_thread(read, admission, ".author-only-release-intent")
            # Historical release readback is independent of live claim state.
            # An expired or already released claim must not block observation.
            claim = (await asyncio.to_thread(current, admission) if release_intent is None else None)
            fence, baseline = await asyncio.to_thread(retained_fence, admission, claim)
            if claim is not None:
                with retained_lock:
                    previous = retained.get(issue.id)
                    require(previous is None or (previous[0].lease.fence == fence and previous[1] == admission),
                            "writable_author_retained_fence")
                    retained[issue.id] = (claim, admission)
            original = await asyncio.to_thread(read, admission, ".author-only-terminal")
            if original is None:
                require(claim is not None and (retrying_original or (not delivery and not restoring)),
                        "writable_author_terminal_not_retained")
                no_start = getattr(attempt, "native_author_no_start", None)
                if no_start in ("no-route", "confirmed-not-invoked"):
                    require((attempt.status == "failed" or retrying_original) and not record.get("provider_receipt")
                            and not getattr(attempt, "native_provider_receipt", None)
                            and (not record.get("provider_intent") if no_start == "no-route" else
                                 record.get("provider_outcome") == "not-invoked"
                                 and type(record.get("provider_intent")) is dict
                                 and record["provider_intent"].get("role") == "author"),
                            "writable_author_unproven_no_start")
                    candidate = await asyncio.to_thread(
                        workspace_recovery_digest, admission.workspace, exclude_native_settlement=True)
                    require(candidate == baseline, "writable_author_no_start_workspace_changed")
                    original = author_no_start_record(admission, fence, candidate, no_start)
                else:
                    require(attempt.status in {"succeeded", "settling"}, "writable_author_terminal_owner")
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
                        "schema": "uif.native-author-only-terminal/1", "attempt_id": grant.attempts[0],
                        "fence": asdict(fence), "provider_receipt": provider,
                        "workspace": str(admission.workspace), "candidate_sha256": candidate, "successor": None,
                    }
                await asyncio.to_thread(retain, admission, ".author-only-terminal", original)
            if delivery:
                # Bind a cold lookup to the actual authenticated terminal, not
                # to missing provider data or to an untrusted routing hint.
                require(type(original) is dict and original.get("schema") == "uif.native-author-only-no-start/1"
                        and original.get("no_start") in ("no-route", "confirmed-not-invoked")
                        and (original["no_start"] == "no-route") == (record.get("provider_intent") is None),
                        "author_terminal_no_start_binding")
                if retrying_original:
                    pending_no_start.pop(issue.id, None)
            attempt.status = "settling"
            require(type(original) is dict and original.get("fence") == asdict(fence)
                    and original.get("attempt_id") == grant.attempts[0]
                    and original.get("workspace") == str(admission.workspace)
                    and original.get("successor", False) is None, "writable_author_original_binding")
            candidate = pinned_sha(original["candidate_sha256"])
            original_sha = digest(original)
            key = key_for(admission)
            expected = digest({"schema": "uif.author-only-completion/1",
                "fence": asdict(fence), "attempt_id": grant.attempts[0],
                "claim_request_id": key, "grant_sha256": grant.expected_grant_sha256,
                "original_sha256": original_sha, "candidate_sha256": candidate, "successor": None})
            completion = Completion(fence, True, expected)
            release = remote.historical_release_request(completion)
            if release_intent is not None:
                realm = pinned_sha(release_intent["installation_sha256"])
                require(release_intent == {"installation_sha256": realm, "request": asdict(release)},
                        "writable_author_release_intent")
                # An uncertain send is never repeated. Query the exact original.
                released = await asyncio.to_thread(remote.observe_release_in_realm, release, realm)
            else:
                require(claim is not None, "writable_author_missing_claim")
                def read_current(_):
                    latest = current(admission)
                    return latest if latest.lease.fence == fence else None

                proof = await asyncio.to_thread(read_author_terminal_proof,
                    admission, claim, key, original_sha, resolve_terminal_route=resolve_terminal_route,
                    read_current_claim=read_current, no_start_baseline=baseline)
                require(proof == candidate, "writable_author_terminal_readback")
                record_diagnostic("author", "terminal", "authenticated", "author_terminal_verified",
                                  started, operation=original_sha)
                approved = await read_control_completion(claim, original_sha)
                if approved is None:
                    record_diagnostic("author", "terminal", "hold", "author_control_completion_pending",
                                      started, operation=original_sha)
                    return False
                require(type(approved) is AuthorControlCompletion
                        and approved.successor is None and approved.retained_original_sha256 == original_sha
                        and approved.completion == completion, "writable_author_completion_binding")
                fresh = await asyncio.to_thread(current, admission)
                require(fresh.lease.fence == fence and owner.running.get(issue.id) is attempt
                        and _directory_identity(admission.workspace) == admission.workspace_directory,
                        "writable_author_terminal_owner_changed")
                observed = await asyncio.to_thread(remote.transport.request, "/v1/completion/read",
                                                   {"current": asdict(fresh.lease)}, allow_absent=True)
                require(observed == asdict(completion), "writable_author_shared_completion")
                proof = await asyncio.to_thread(read_author_terminal_proof,
                    admission, fresh, key, original_sha, resolve_terminal_route=resolve_terminal_route,
                    read_current_claim=read_current, no_start_baseline=baseline)
                require(proof == candidate, "writable_author_proof_changed_before_release")
                status = await asyncio.to_thread(remote.status)
                realm = pinned_sha(status["installation_sha256"])
                require(status["commissioned_sha256"] == realm, "writable_author_release_realm")
                intent = await asyncio.to_thread(retain, admission, ".author-only-release-intent",
                    {"installation_sha256": realm, "request": asdict(release)})
                if intent.created:
                    released = await asyncio.to_thread(remote.submit_journaled_historical_release, release, realm)
                else:
                    released = await asyncio.to_thread(remote.observe_release_in_realm, release, realm)
            require(type(released) is ReleaseReceipt and released.completion == completion,
                    "writable_author_release_receipt")
            await asyncio.to_thread(retain, admission, ".author-only-release", asdict(released))
            require(owner.running.get(issue.id) is attempt, "writable_author_terminal_owner_changed")
            phase = record.get("phase")
            record.update(phase="complete", scoped_author_release_sha256=digest(asdict(released)))
            try:
                owner._save_settlement(issue, record)
            except Exception:
                record["phase"] = phase
                record.pop("scoped_author_release_sha256", None)
                raise
            with retained_lock:
                captured = retained.get(issue.id)
                if captured is not None and captured[0].lease.fence == fence and captured[1] == admission:
                    del retained[issue.id]
            attempt.status = "controller-settled"
            owner._finish_worker_bookkeeping(issue, attempt)
            owner.claimed.discard(issue.id)
            record_diagnostic("author", "terminal", "authenticated", "author_release_verified",
                              started, operation=record["scoped_author_release_sha256"])
            return True
        except (Hold, OSError, TypeError, ValueError, KeyError, RuntimeError, Unavailable) as error:
            terminal_refusal(error, started)
            # No normal retry, report, UI transition, or mark-Done on this path.
            return False

    def observe_no_start_baseline(admission, claim):
        return retained_fence(admission, claim)[1]

    return WritableAuthorRuntime(bind_author_dispatch, settle_author_dispatch, resolve_author_admission,
                                 observe_no_start_baseline)
