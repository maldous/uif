"""Owner callbacks for an exact fresh writable Native Author operation.

These callbacks do not commission a path, accept ad hoc caller inputs, install
a launcher, widen the roster, or authorize Review. Production composition
must inject already-enrolled immutable decision, workspace and completion
readers. Unknown effects stay on their original lease.
"""

import asyncio
import hashlib
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

from .effect_authority import Completion, ReleaseReceipt, pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .native_model_adapter import Unavailable
from .provider_pool import ProviderRoute
from .shared_issue_coordinator import _fence
from .stokowski_cloudflare.native_composition import (
    _retain_handoff_original, _require_unstarted_recipient_journals, _handoff_directory, workspace_recovery_digest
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
class AuthorAncestorMarker:
    generation: int
    request_id: str
    sha256: str
    baseline_sha256: str

    def __post_init__(self):
        require(type(self.generation) is int and self.generation>0,"writable_author_ancestor_marker")
        for value in (self.request_id,self.sha256,self.baseline_sha256):pinned_sha(value)


@dataclass(frozen=True)
class ReclaimedAuthorAdmissionSource:
    """Separately commissioned successor decision and predecessor originals."""
    read_admission: object
    read_retained_admission: object
    read_predecessor: object
    read_ancestors: object | None = None

    def __post_init__(self):
        require(all(callable(p) for p in (self.read_admission, self.read_retained_admission,
                                         self.read_predecessor)), "writable_author_successor_readers")
        require(self.read_ancestors is None or callable(self.read_ancestors),
                "writable_author_successor_ancestors")

    def __call__(self, project, issue_id, scope_sha256):
        return self.read_admission(project, issue_id, scope_sha256)


@dataclass(frozen=True)
class WritableAuthorRuntime:
    bind_author_dispatch: object
    settle_author_dispatch: object
    resolve_author_admission: object
    observe_no_start_baseline: object
    read_dispatch_admission: object | None = None
    observe_author_workspace: object | None = None


def bind_writable_author_runtime(*, composition, native_uid, read_admission, observe_workspace,
                                 resolve_terminal_route, read_control_completion,
                                 read_retained_decision=None, read_reclaimed_admission=None):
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
    if read_reclaimed_admission is not None and type(read_reclaimed_admission) is not ReclaimedAuthorAdmissionSource:
        raise ValueError("Expected the enrolled reclaimed Author decision reader")
    remote = composition.remote
    # A cold start rehydrates only the matching independently enrolled
    # decision and the protected admission journal. Never use fresh admission.
    retained = {}
    retained_lock = Lock()

    def retained_decision(admission):
        reader = (read_reclaimed_admission.read_retained_admission
                  if admission.assignment.previous is not None and read_reclaimed_admission is not None
                  else read_retained_decision)
        require(callable(reader), "writable_author_retained_decision")
        return reader(admission.project, admission.assignment.scope.key.issue_id,
                      admission.assignment.scope_sha256)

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
        try:
            require(retained_decision(admission) == admission,
                    "writable_author_retained_decision")
            _placement(admission, admission.workspace.parent, native_uid, observe_workspace(admission))
            return admission
        except (Hold, OSError, TypeError, ValueError, KeyError, RuntimeError, Unavailable):
            return None

    def observe_author_workspace(claim, original_assignment=None):
        from .stokowski_cloudflare.remote_authority import NativeAssignment
        try:
            require(type(claim) is NativeClaim and claim.project == "UIF"
                    and remote.verify_claim(remote.identity, claim) is True
                    and claim.lease.expires_at > remote.clock().timestamp(),
                    "writable_author_workspace_claim")
            if original_assignment is None:
                admission = resolve_author_admission(claim)
            else:
                require(type(original_assignment) is NativeAssignment,
                        "writable_author_workspace_assignment")
                reader = (read_reclaimed_admission.read_retained_admission
                          if original_assignment.previous is not None and read_reclaimed_admission is not None
                          else read_retained_decision)
                require(callable(reader), "writable_author_retained_decision")
                admission = reader("UIF", original_assignment.scope.key.issue_id,
                                   original_assignment.scope_sha256)
                require(type(admission) is WritableNativeAuthorAdmission
                        and admission.assignment == original_assignment,
                        "writable_author_retained_decision")
            require(type(admission) is WritableNativeAuthorAdmission, "writable_author_retained_decision")
            assignment, fence = admission.assignment, claim.lease.fence
            require(fence.scope == assignment.scope and fence.source == assignment.source
                    and fence.coordinator_epoch == assignment.expected_coordinator_epoch
                    and fence.owner_session == remote.identity.session_id
                    and fence.generation == (1 if assignment.previous is None
                                             else assignment.previous.fence.generation + 1),
                    "writable_author_workspace_claim")
            receipt = observe_workspace(admission)
            _placement(admission, admission.workspace.parent, native_uid, receipt)
            require(retained_decision(admission) == admission, "writable_author_retained_decision")
            return admission, receipt
        except (Hold, OSError, TypeError, ValueError, KeyError, RuntimeError, Unavailable):
            return None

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

    def admission_record(admission, fence, baseline):
        return {"schema": "uif.author-only-admission/1", "admission_sha256": digest({
            "project": admission.project, "identifier": admission.issue_identifier,
            "assignment": asdict(admission.assignment), "workspace": str(admission.workspace),
            "directory": list(admission.workspace_directory), "paths": list(admission.approved_paths),
            "placement_sha256": admission.placement_sha256,
        }), "fence": asdict(fence), "baseline_sha256": baseline}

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
        require(saved == admission_record(admission, fence, pinned_sha(saved["baseline_sha256"]))
                and fence.scope == grant.scope and fence.source == grant.source
                and fence.coordinator_epoch == grant.expected_coordinator_epoch
                and (fence.authority_id, fence.deployment_sha256, fence.policy_sha256, fence.owner_session) ==
                (remote.identity.authority_id, remote.identity.deployment_sha256,
                 remote.identity.policy_sha256, remote.identity.session_id)
                and (claim is None or claim.lease.fence == fence),
                "writable_author_retained_fence")
        return fence, saved["baseline_sha256"]

    def reclaimed_predecessor(admission):
        require(read_reclaimed_admission is not None and admission.assignment.previous is not None,
                "writable_author_successor_readers")
        prior = read_reclaimed_admission.read_predecessor(admission.project,
            admission.assignment.scope.key.issue_id, admission.assignment.scope_sha256)
        require(type(prior) is WritableNativeAuthorAdmission,
                "writable_author_predecessor_original")
        fence, baseline = retained_fence(prior, None)
        require(fence == admission.assignment.previous.fence
                and prior.workspace == admission.workspace
                and prior.workspace_directory == admission.workspace_directory
                and prior.approved_paths == admission.approved_paths,
                "writable_author_predecessor_original")
        return prior, baseline

    def reclaimed_ancestor_markers(admission):
        prior, baseline = reclaimed_predecessor(admission)
        reader = read_reclaimed_admission.read_ancestors
        if reader is not None:
            proofs=reader(admission.project,admission.assignment.scope.key.issue_id,admission.assignment.scope_sha256)
            require(type(proofs) is tuple and proofs,"writable_author_predecessor_chain")
            markers=set();last=None
            for index,proof in enumerate(proofs,1):
                require(type(proof) is AuthorAncestorMarker and proof.generation==index
                        and proof.baseline_sha256==baseline,"writable_author_predecessor_chain")
                marker=proof.request_id+'.author-only-admission'
                raw=_read_original(admission.workspace,admission.workspace_directory,marker)
                value=decode(raw,limit=256*1024);fence=_fence(value['fence'])
                require(hashlib.sha256(raw).hexdigest()==proof.sha256 and wire(value)==raw
                        and set(value)=={'schema','admission_sha256','fence','baseline_sha256'}
                        and value['schema']=='uif.author-only-admission/1'
                        and value['baseline_sha256']==baseline and fence.generation==index
                        and fence.scope==admission.assignment.scope and fence.source==admission.assignment.source,
                        "writable_author_predecessor_chain")
                require((fence.owner_session,fence.authority_id,fence.deployment_sha256,fence.policy_sha256)
                        ==(remote.identity.session_id,remote.identity.authority_id,
                           remote.identity.deployment_sha256,remote.identity.policy_sha256)
                        and marker not in markers,"writable_author_predecessor_chain")
                pinned_sha(value['admission_sha256']);markers.add(marker);last=(proof,value,fence)
            require(last[0].request_id==key_for(prior)
                    and last[1]==admission_record(prior,last[2],baseline)
                    and last[2]==admission.assignment.previous.fence,"writable_author_predecessor_chain")
            from .stokowski_pre_send_frame_retirement import retirement_journal_names
            markers |= retirement_journal_names(admission.workspace,admission.workspace_directory,proofs,
                remote,remote.status()['installation_sha256'])
            return prior,baseline,markers
        ancestors = (prior,) if reader is None else reader(admission.project,
            admission.assignment.scope.key.issue_id, admission.assignment.scope_sha256)
        require(type(ancestors) is tuple and ancestors and ancestors[-1] == prior,
                "writable_author_predecessor_chain")
        markers=set();previous_fence=None
        for ancestor in ancestors:
            require(type(ancestor) is WritableNativeAuthorAdmission
                    and (ancestor.workspace,ancestor.workspace_directory,ancestor.approved_paths)
                        ==(admission.workspace,admission.workspace_directory,admission.approved_paths),
                    "writable_author_predecessor_chain")
            fence, observed_baseline = retained_fence(ancestor,None)
            require(observed_baseline == baseline and
                    ((previous_fence is None and ancestor.assignment.previous is None)
                     or (previous_fence is not None and ancestor.assignment.previous is not None
                         and ancestor.assignment.previous.fence == previous_fence
                         and fence.generation == previous_fence.generation+1)),
                    "writable_author_predecessor_chain")
            marker=key_for(ancestor)+".author-only-admission"
            require(marker not in markers,"writable_author_predecessor_chain")
            markers.add(marker);previous_fence=fence
        require(previous_fence == admission.assignment.previous.fence,
                "writable_author_predecessor_chain")
        return prior,baseline,markers

    def require_ancestor_journals(admission,allowed):
        for name in ("uif-original-effects", "uif-owner-handoffs"):
            directory=admission.workspace/".git"/name
            if not directory.exists():continue
            with _handoff_directory(directory) as fd, os.scandir(fd) as entries:
                require(all(name == "uif-original-effects" and item.name in allowed for item in entries),
                        "writable_author_existing_provider_original")

    def no_pending_framework_frame(admission):
        if not (admission.workspace/'.stokowski/settlement.json').exists():return True
        if admission.assignment.previous is None:return False
        from .stokowski_pre_send_frame_retirement import validated_retired_frame
        import stokowski.publication as publication
        return validated_retired_frame(publication,admission.workspace,admission.workspace_directory,
            admission.assignment.previous.fence,remote,remote.status()['installation_sha256'])

    def live_unentered_original(admission):
        """Read the retained claim; no acquisition or original replay."""
        require(os.geteuid() == native_uid and type(admission) is WritableNativeAuthorAdmission
                and retained_decision(admission) == admission,
                "writable_author_retained_decision")
        _placement(admission, admission.workspace.parent, native_uid, observe_workspace(admission))
        claim = current(admission)
        fence, baseline = retained_fence(admission, claim)
        require(claim.lease.fence == fence, "writable_author_retained_fence")
        # Provider intent is durable before a possible model send.
        require(no_pending_framework_frame(admission),
                "writable_author_existing_provider_original")
        marker = key_for(admission) + ".author-only-admission"
        if admission.assignment.previous is None:
            _require_unstarted_recipient_journals(admission.workspace, marker)
        else:
            prior, old_baseline, allowed = reclaimed_ancestor_markers(admission)
            require(old_baseline == baseline, "writable_author_predecessor_original")
            require_ancestor_journals(admission,allowed|{marker})
        require(workspace_recovery_digest(admission.workspace, exclude_native_settlement=True) == baseline,
                "writable_author_unentered_workspace_changed")
        require(retained_decision(admission) == admission,
                "writable_author_retained_decision")
        return claim

    def read_dispatch_admission(project, issue_id, scope_sha256):
        admission = read_admission(project, issue_id, scope_sha256)
        if admission is not None:
            return admission
        try:
            require(project == "UIF" and callable(read_retained_decision),
                    "writable_author_retained_decision")
            if read_reclaimed_admission is not None:
                successor = read_reclaimed_admission(project, issue_id, scope_sha256)
                if successor is not None:
                    require(type(successor) is WritableNativeAuthorAdmission
                            and successor.assignment.previous is not None
                            and (successor.project, successor.assignment.scope.key.issue_id,
                                 successor.assignment.scope_sha256) == (project, issue_id, scope_sha256),
                            "writable_author_reclaimed_decision")
                    if read(successor, ".author-only-admission") is None:
                        try:
                            remote.original_lease(successor.assignment, allow_acquire=False)
                        except Hold as error:
                            require(str(error) == "authority_original_reclaim_unverified",
                                    "writable_author_reclaimed_original_unknown")
                        else:
                            raise Hold("writable_author_reclaimed_admission_original_missing")
                    else:
                        live_unentered_original(successor)
                    return successor
            admission = read_retained_decision(project, issue_id, scope_sha256)
            require(type(admission) is WritableNativeAuthorAdmission
                    and (admission.project, admission.assignment.scope.key.issue_id,
                         admission.assignment.scope_sha256) == (project, issue_id, scope_sha256),
                    "writable_author_retained_decision")
            live_unentered_original(admission)
            return admission
        except (Hold, OSError, TypeError, ValueError, KeyError, RuntimeError, Unavailable):
            return None

    @contextmanager
    def bind_author_dispatch(owner, issue, admission):
        exact_admission(owner, issue, admission)
        grant = admission.assignment
        task = getattr(owner, "_tasks", {}).get(issue.id)
        require(
            owner.pool is not None and not owner.pool.is_paused(owner.project_name)
            and issue.id not in owner.running and issue.id not in owner.retry_attempts
            and issue.id not in owner.claimed
            and (task is None or task.done()) and composition._running.get() is None,
            "writable_author_existing_native_original",
        )
        predecessor = None
        previous = read(admission, ".author-only-admission")
        if previous is not None:
            claim = live_unentered_original(admission)
            observed = remote.read_claim("UIF", issue.id, False)
            require(type(observed) is NativeClaim and remote.verify_claim(remote.identity, observed) is True
                    and observed.attempt_id == claim.attempt_id and observed.lease.fence == claim.lease.fence
                    and observed.lease.expires_at > remote.clock().timestamp(), "writable_author_claim_changed")
            claim = observed
        else:
            predecessor = None
            require(no_pending_framework_frame(admission),"writable_author_existing_provider_original")
            if grant.previous is not None:
                predecessor, baseline, allowed = reclaimed_ancestor_markers(admission)
                require_ancestor_journals(admission,allowed)
                require(workspace_recovery_digest(admission.workspace, exclude_native_settlement=True) == baseline,
                        "writable_author_unentered_workspace_changed")
            with retained_lock:
                prior = retained.get(issue.id)
                require(prior is None or (predecessor is not None and prior[1] == predecessor
                        and prior[0].lease.fence == grant.previous.fence),
                        "writable_author_existing_native_original")
            require(read_dispatch_admission("UIF", issue.id, grant.scope_sha256) == admission,
                    "writable_author_admission_changed")
            _placement(admission, admission.workspace.parent, native_uid, observe_workspace(admission))
            if grant.previous is None:
                require(remote.read_claim("UIF", issue.id, False) is None, "writable_author_already_claimed")
            acquired = remote.acquire(grant, grant.attempts[0], project="UIF")
            claim = current(admission)
            require(claim.lease.fence == acquired.lease.fence, "writable_author_claim_changed")
            _placement(admission, admission.workspace.parent, native_uid, observe_workspace(admission))
            baseline = workspace_recovery_digest(admission.workspace, exclude_native_settlement=True)
            retain(admission, ".author-only-admission", admission_record(admission, claim.lease.fence, baseline))
        with retained_lock:
            prior = retained.get(issue.id)
            require(prior is None or (prior[0].attempt_id == claim.attempt_id
                    and prior[0].lease.fence == claim.lease.fence and prior[1] == admission)
                    or (grant.previous is not None and predecessor is not None
                        and prior[1] == predecessor and prior[0].lease.fence == grant.previous.fence),
                    "writable_author_existing_native_original")
            retained[issue.id] = (claim, admission)
        composition._seen_fences[issue.id] = claim.lease.fence
        composition._private_postimages[issue.id] = workspace_recovery_digest(admission.workspace)
        token = composition._running.set((grant, claim))
        try:
            yield
        finally:
            composition._running.reset(token)

    async def settle_author_dispatch(owner, issue, attempt, admission):
        """Reconcile only this exact Author original; never replay a provider."""
        try:
            restoring = admission is None
            record = attempt.settlement_record
            if restoring:
                admission = await asyncio.to_thread(restore_admission, owner, issue, record)
            exact_admission(owner, issue, admission)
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
                require(not restoring and claim is not None, "writable_author_terminal_not_retained")
                no_start = getattr(attempt, "native_author_no_start", None)
                if no_start in ("no-route", "confirmed-not-invoked"):
                    require(attempt.status == "failed" and not record.get("provider_receipt")
                            and not getattr(attempt, "native_provider_receipt", None)
                            and (not record.get("provider_intent") if no_start == "no-route" else
                                 record.get("provider_outcome") == "not-invoked"
                                 and type(record.get("provider_intent")) is dict
                                 and record["provider_intent"].get("role") == "author"),
                            "writable_author_unproven_no_start")
                    candidate = await asyncio.to_thread(
                        workspace_recovery_digest, admission.workspace, exclude_native_settlement=True)
                    require(candidate == baseline, "writable_author_no_start_workspace_changed")
                    original = {
                        "schema": "uif.native-author-only-no-start/1", "attempt_id": grant.attempts[0],
                        "fence": asdict(fence), "workspace": str(admission.workspace),
                        "candidate_sha256": candidate, "no_start": no_start, "successor": None,
                    }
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
                approved = await read_control_completion(claim, original_sha)
                if approved is None:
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
            return True
        except (Hold, OSError, TypeError, ValueError, KeyError, RuntimeError, Unavailable):
            # No normal retry, report, UI transition, or mark-Done on this path.
            return False

    def observe_no_start_baseline(admission, claim):
        return retained_fence(admission, claim)[1]

    return WritableAuthorRuntime(bind_author_dispatch, settle_author_dispatch, resolve_author_admission,
                                 observe_no_start_baseline, read_dispatch_admission, observe_author_workspace)
