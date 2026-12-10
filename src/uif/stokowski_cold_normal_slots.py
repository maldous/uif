"""Restore a real pool slot before a cold retained normal settlement executes.

Core owns every task and checkpoint. This hook only verifies a completed
provider result's existing normal continuation and acquires the ordinary pool's
one slot at the settlement entry boundary. It neither dispatches a model nor
creates, renews, substitutes or releases an authority claim.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from functools import wraps
from pathlib import Path
import stat

from .handoff_store import Hold, digest
from .native_model_adapter import Unavailable
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission
from .stokowski_writable_author_heartbeat import _joined_read

_ISSUES = frozenset({"df3dabba-f7c0-4029-9a2f-03389013a716", "3d53f929-d54c-47ec-8266-88b10d26ea81"})
_ROLES = {"independent-review": "review", "publish": "publish"}


def _require(value, reason):
    if not value:
        raise Unavailable(reason)


class ColdNormalDeliverySlots:
    def __init__(self, composition, publication):
        self.composition, self.publication = composition, publication

    @staticmethod
    def interested(owner, issue, attempt):
        record = getattr(attempt, "settlement_record", None)
        return (owner.project_name == "UIF" and issue.id in _ISSUES and type(record) is dict
                and record.get("kind") == "worker" and record.get("state") in _ROLES
                and record.get("phase") in {"report-unknown", "transition", "complete"}
                and (record.get("phase") != "complete" or "native_terminal_original" in record)
                and not record.get("terminal_retired") and not record.get("gate_retired")
                and "normal_delivery_control_request_id" in record)

    def local(self, owner, issue, attempt):
        from stokowski.pool import ConcurrencyPool
        task, record = asyncio.current_task(), attempt.settlement_record
        registered, loop = self.composition.ordinary_native_broker()._owner("UIF")
        _require(registered is owner and loop is asyncio.get_running_loop()
                 and type(owner.pool) is ConcurrencyPool and not owner.pool.is_paused("UIF")
                 and task is not None and not task.cancelling()
                 and owner.running.get(issue.id) is attempt and owner._tasks.get(issue.id) is task
                 and issue.id in owner.claimed and issue.id not in owner.completed
                 and issue.id not in owner._pending_gates and attempt.status == "settling"
                 and record.get("issue_id") == issue.id and record.get("identifier") == issue.identifier
                 and record.get("state") == attempt.state_name
                 and owner._issue_current_state.get(issue.id) == attempt.state_name
                 and owner._issue_state_runs.get(issue.id) == record.get("run")
                 and self.publication.scope(issue) == record.get("scope_sha256"),
                 "Cold normal settlement is paused, superseded or outside the registered owner")

    def snapshot(self, owner, issue, attempt):
        # This executes in one copied Native context. It is observation-only:
        # do not call current(), whose supported live path may renew a lease.
        proof = self.composition.normal_delivery_proof(issue.id)
        _require(type(proof) is NormalDeliveryContinuation, "Cold normal continuation is unavailable")
        record, grant = attempt.settlement_record, proof.assignment
        stage_attempt = dict(proof.stage_attempts).get(record.get("state"))
        _require(len(grant.attempts) == 3 and grant.expected_grant_sha256 is None
                 and grant.scope.key.issue_id == issue.id
                 and grant.scope_sha256 == record.get("scope_sha256")
                 and proof.candidate.binding.run == record.get("run")
                 and record.get("normal_delivery_control_request_id") == proof.control_request_id
                 and record.get("normal_delivery_receipt_sha256") == proof.receipt_sha256
                 and record.get("normal_delivery_authority_attempt_id") == stage_attempt
                 and stage_attempt is not None,
                 "Cold normal continuation differs from the retained run")
        claim = self.composition.remote.read_claim("UIF", stage_attempt, True)
        _require(type(claim) is NativeClaim
                 and self.composition.remote.verify_claim(self.composition.remote.identity, claim) is True
                 and claim.project == "UIF" and claim.attempt_id == stage_attempt
                 and claim.lease.fence == proof.claim.lease.fence
                 and claim.lease.fence.scope == grant.scope and claim.lease.fence.source == grant.source
                 and claim.lease.expires_at > self.composition.remote.clock().timestamp(),
                 "Cold normal claim is expired, unavailable or changed")
        receipt, intent = record.get("provider_receipt"), record.get("provider_intent")
        _require(type(receipt) is dict and type(intent) is dict
                 and receipt.get("role") == _ROLES[record["state"]]
                 and receipt.get("session_id") == record.get("session_id")
                 and type(receipt.get("session_id")) is str and bool(receipt["session_id"])
                 and all(type(receipt.get(key)) is str and bool(receipt[key])
                         and receipt[key] == intent.get(key)
                         for key in ("route_id", "client", "model", "invocation", "role"))
                 and type(receipt.get("selected_route")) is dict
                 and receipt["selected_route"] == intent.get("selected_route"),
                 "Cold normal settlement lacks its completed provider original")
        route = receipt["selected_route"]
        _require((route.get("workspace_id"), route.get("project_id"), route.get("repository"), route.get("roles"))
                 == (grant.scope.key.workspace_id, grant.scope.key.project_id, grant.source.repository,
                     [_ROLES[record["state"]]]), "Cold normal provider route changed")
        entry = self.composition._normal_deliveries.get(issue.id)
        _require(type(entry) is tuple and len(entry) == 3 and entry[0] == proof
                 and type(entry[2]) is WritableNativeAuthorAdmission,
                 "Cold normal original placement is not enrolled")
        base, admission = entry[1], entry[2]
        workspace = owner._settlement_path(issue)
        info = workspace.lstat()
        _require(workspace == proof.workspace == admission.workspace
                 and workspace.resolve(strict=True) == workspace
                 and workspace.parent == owner.cfg.workspace.resolved_root().resolve(strict=True)
                 and stat.S_ISDIR(info.st_mode) and info.st_uid == 1000
                 and stat.S_IMODE(info.st_mode) == 0o700
                 and (info.st_dev, info.st_ino) == proof.workspace_directory == admission.workspace_directory,
                 "Cold normal workspace identity changed")
        saved = self.publication.read(workspace, self.publication.RECORD)
        _require(saved.get("binding") == asdict(proof.candidate.binding)
                 and self.publication.read(workspace, Path(".stokowski/settlement.json")) == record,
                 "Cold normal candidate or checkpoint changed")
        from .stokowski_cloudflare.native_composition import (
            _clean_git_environment, _verify_fresh_tree, _verify_source_checkout,
        )
        environment = _clean_git_environment()
        _verify_source_checkout(workspace, grant.source, base["git_config_sha256"],
            (proof.candidate.binding.candidate, proof.candidate.candidate_tree, proof.candidate.binding.branch),
            git_env=environment)
        _verify_fresh_tree(workspace, proof.candidate.binding.candidate, git_env=environment)
        _require(self.composition.normal_delivery_proof(issue.id) == proof,
                 "Cold normal continuation changed during verification")
        return proof, claim, digest(record)

    async def resume(self, previous, owner, issue, attempt):
        if not self.interested(owner, issue, attempt):
            return await previous(issue, attempt)
        try:
            self.local(owner, issue, attempt)
            if issue.id not in owner._slot_held:
                # Reuse the existing enrolled Control read/restore scheduler.
                # A missing map never creates a new continuation or authority.
                proof = await _joined_read(lambda: self.composition.normal_delivery_proof(issue.id))
                if proof is None:
                    self.composition.request_normal_delivery_restore(owner, issue,
                                                                     attempt.settlement_record["scope_sha256"])
                    raise Unavailable("Cold normal continuation read is pending")
                proof, claim, checkpoint = await _joined_read(lambda: self.snapshot(owner, issue, attempt))
                self.local(owner, issue, attempt)
                _require(digest(attempt.settlement_record) == checkpoint
                         and claim.lease.expires_at > self.composition.remote.clock().timestamp(),
                         "Cold normal input changed before pool acquisition")
                before = owner.pool.total_running(), owner.pool.project_running("UIF")
                _require(owner._claim_slot(issue.id), "Cold normal settlement waits for a real pool slot")
                _require(issue.id in owner._slot_held
                         and (owner.pool.total_running(), owner.pool.project_running("UIF"))
                            == (before[0] + 1, before[1] + 1), "Cold normal pool acquisition was not exact")
        except asyncio.CancelledError:
            raise
        except (Hold, Unavailable, OSError, ValueError, KeyError, TypeError, RuntimeError):
            # Do not clean or rewrite a retained result, create another task,
            # release an unknown effect, renew expiry or override a pause.
            attempt.error = "Cold normal settlement pending; original and pool admission preserved"
            return False
        return await previous(issue, attempt)

    def mount_owner(self, owner):
        mounted = getattr(owner, "_uif_cold_normal_slots", None)
        if mounted is not None:
            _require(mounted[0] is self and owner._resume_settlement is mounted[1],
                     "Cold normal owner hook changed")
            return
        previous = owner._resume_settlement
        async def resume(issue, attempt):
            return await self.resume(previous, owner, issue, attempt)
        owner._resume_settlement = resume
        owner._uif_cold_normal_slots = (self, resume)


def install_cold_normal_delivery_slots(orchestration, composition, publication):
    """Mount the instance entry guard at its first real poll, after all binders.

    An instance guard encloses the final terminal adapter too. Core still creates
    and registers its own settlement task; this guard acquires the real slot
    before the existing settlement body can execute. Paused cold rows remain
    intact and the normal reconciler reconsiders them after legitimate reopen.
    """
    from .stokowski_cloudflare.native_composition import NativeComposition
    _require(type(composition) is NativeComposition and callable(publication.scope)
             and callable(publication.read), "Expected the selected Native cold delivery owner")
    owner_type = orchestration.Orchestrator
    installed = getattr(owner_type._tick, "_uif_cold_normal_slots", None)
    if installed is not None:
        _require(installed.composition is composition and installed.publication is publication,
                 "Cold normal slot hook is already bound")
        return installed
    mounted = ColdNormalDeliverySlots(composition, publication)
    previous = owner_type._tick
    @wraps(previous)
    async def tick(owner, *args, **kwargs):
        if owner.project_name == "UIF":
            mounted.mount_owner(owner)
        return await previous(owner, *args, **kwargs)
    tick._uif_cold_normal_slots = mounted
    owner_type._tick = tick
    return mounted
