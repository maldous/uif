"""Cooperative checkpoint park for one verified published witness-wait.

The ordinary project pause remains authoritative. Only a previously observed
exact missing deployment witness can request parking. The current settlement
task must finish, all verification reads are joined, and then Core releases its
real local slot. Claim, checkpoint, publication and terminal intent are untouched.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, replace
import os
from pathlib import Path
import re

from .handoff_store import Hold, digest
from .native_model_adapter import Unavailable
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_native_terminal_settlement import NativeTerminalOriginal, ProtectedNativeTerminalPort
from .stokowski_writable_author_heartbeat import _joined_read

_ISSUES = frozenset({"df3dabba-f7c0-4029-9a2f-03389013a716", "3d53f929-d54c-47ec-8266-88b10d26ea81"})
_RECORDS = Path("/var/lib/uif-stokowski/commissioned-normal/deployment-readback")


def _require(value, reason):
    if not value:
        raise Unavailable(reason)


class _WitnessMissing(Unavailable):
    def __init__(self, source, original):
        super().__init__("Exact current deployment witness is absent")
        self.source, self.original = source, original


class NormalWitnessPark:
    def __init__(self, composition, publication, owner_for_original):
        self.composition, self.publication, self.owner_for_original = composition, publication, owner_for_original
        self.waiting, self.parked, self.tasks = {}, {}, {}

    @staticmethod
    def path(original):
        _require(type(original) is NativeTerminalOriginal and original.issue_id in _ISSUES
                 and original.project == "UIF" and original.repository == "maldous/uif"
                 and re.fullmatch("[a-f0-9]{32}", original.publication_operation) is not None,
                 "Witness park is outside the selected original")
        return _RECORDS / (original.issue_id + "." + original.publication_operation + ".json")

    def wrap_acceptance_reader(self, reader):
        async def acceptance(original):
            try:
                return await reader(original)
            except FileNotFoundError as error:
                # Policy/probe/source/permission failures are not a witness wait.
                if error.filename != str(self.path(original)):
                    raise
                raise _WitnessMissing(self, original) from None
        return acceptance

    def local(self, owner, original, *, active, slot, paused):
        issue = owner._last_issues.get(original.issue_id)
        attempt = owner.running.get(original.issue_id)
        _require(issue is not None and attempt is not None, "Witness park original is not retained")
        record, task = attempt.settlement_record, owner._tasks.get(original.issue_id)
        registered, loop = self.composition.ordinary_native_broker()._owner("UIF")
        _require(registered is owner and loop is asyncio.get_running_loop()
                 and owner.project_name == "UIF" and issue.identifier == original.issue_identifier
                 and issue.id == original.issue_id
                 and original.issue_id in owner.claimed and original.issue_id not in owner.completed
                 and original.issue_id not in owner._pending_gates
                 and owner.pool is not None and owner.pool.is_paused("UIF") is paused
                 and (original.issue_id in owner._slot_held) is slot
                 and (task is asyncio.current_task() and not task.cancelling() if active
                      else task is None or task.done())
                 and attempt.status == "settling" and attempt.state_name == "publish"
                 and type(record) is dict and record.get("state") == "publish"
                 and record.get("issue_id") == issue.id and record.get("identifier") == issue.identifier
                 and record.get("run") == original.run == owner._issue_state_runs.get(issue.id)
                 and owner._issue_current_state.get(issue.id) == "publish"
                 and record.get("scope_sha256") == original.scope_sha256 == self.publication.scope(issue)
                 and not record.get("attempted") and "native_terminal_original" not in record
                 and not record.get("terminal_retired") and record.get("publication_event") == "complete"
                 and record.get("report_posted") is True,
                 "Witness park is active, held, attempted or outside its exact published original")
        return issue, attempt, record

    def snapshot(self, owner, original, issue, record):
        proof = self.composition.normal_delivery_proof(issue.id)
        _require(type(proof) is NormalDeliveryContinuation
                 and proof.candidate.binding.candidate == original.candidate
                 and proof.candidate.binding.run == original.run
                 and proof.assignment.scope_sha256 == original.scope_sha256
                 and record.get("normal_delivery_control_request_id") == proof.control_request_id
                 and record.get("normal_delivery_receipt_sha256") == proof.receipt_sha256,
                 "Witness park continuation changed")
        stage = dict(proof.stage_attempts).get("publish")
        receipt, intent = record.get("provider_receipt"), record.get("provider_intent")
        _require(type(receipt) is dict and type(intent) is dict
                 and receipt.get("role") == "publish" and receipt.get("session_id") == record.get("session_id")
                 and receipt.get("invocation") == original.publication_operation
                 and all(receipt.get(key) == intent.get(key) for key in ("role", "client", "model", "invocation", "route_id")),
                 "Witness park publisher outcome is not retained")
        claim = self.composition.remote.read_claim("UIF", stage, True)
        _require(type(claim) is NativeClaim
                 and self.composition.remote.verify_claim(self.composition.remote.identity, claim) is True
                 and claim.project == "UIF" and claim.attempt_id == stage
                 and record.get("normal_delivery_authority_attempt_id") == stage
                 and claim.lease.fence == proof.claim.lease.fence
                 and claim.lease.expires_at - self.composition.remote.clock().timestamp() >= 60,
                 "Witness park lacks a live same-fence checkpoint window")
        path = owner._settlement_path(issue)
        stage_config = owner._states_for(issue)["publish"]
        value = self.publication.accepted(path, issue, original.run,
                                          owner._delivery_authority(stage_config.publication))
        _require(digest(value) == original.publication_sha256
                 and value.get("binding") == asdict(proof.candidate.binding)
                 and value.get("publication_intent", {}).get("operation") == original.publication_operation
                 and self.publication.observe(path, value) == "merged", "Witness park publication is not accepted and merged")
        canonical = self.publication.canonical(path, value)
        _require(canonical == owner._publication_receipts.get(issue.id)
                 == record.get("post_disposition", {}).get("publication_receipt")
                 and bool(canonical), "Witness park canonical publication changed")
        return claim, digest(record), digest(canonical)

    async def verify(self, owner, original, *, active, slot, paused):
        issue, attempt, record = self.local(owner, original, active=active, slot=slot, paused=paused)
        claim, checkpoint, canonical = await _joined_read(lambda: self.snapshot(owner, original, issue, record))
        comments = await owner._publication_comments(issue.id)
        body = record.get("expected_report_body")
        _require(type(body) is str and digest({"body": body}) == original.report_sha256
                 and sum(row.get("body") == body for row in comments) == 1
                 and any(row.get("id") == original.report_comment_id and row.get("body") == body for row in comments),
                 "Witness park original report changed")
        self.local(owner, original, active=active, slot=slot, paused=paused)
        _require(digest(record) == checkpoint
                 and claim.lease.expires_at - self.composition.remote.clock().timestamp() >= 60,
                 "Witness park changed during observation")
        return attempt, checkpoint, claim.lease.fence, canonical

    def schedule(self, owner):
        pending = self.tasks.get(owner)
        if pending is not None and not pending.done():
            return
        if not any(entry[0] is owner for entry in self.waiting.values()):
            return
        async def park():
            for issue_id, entry in tuple(self.waiting.items()):
                if entry[0] is not owner:
                    continue
                original = entry[1]
                try:
                    task = owner._tasks.get(issue_id)
                    if task is not None and not task.done():
                        await asyncio.shield(task)  # Never cancel an in-flight effect to get quiescence.
                    if issue_id not in owner._slot_held:
                        continue
                    attempt, checkpoint, fence, canonical = await self.verify(
                        owner, original, active=False, slot=True, paused=True)
                    _require(entry[2:] == (checkpoint, fence, canonical), "Witness park original was replaced")
                    before = owner.pool.total_running(), owner.pool.project_running("UIF")
                    owner._release_slot(issue_id)  # Actual ordinary Core bookkeeping, never fabricated counts.
                    _require(issue_id not in owner._slot_held and (owner.pool.total_running(), owner.pool.project_running("UIF"))
                             == (before[0] - 1, before[1] - 1), "Witness park pool release was not exact")
                    self.parked[issue_id] = entry
                except asyncio.CancelledError:
                    raise
                except (Hold, Unavailable, OSError, ValueError, KeyError, TypeError, RuntimeError):
                    # Unknown outcomes keep their task/slot/claim/checkpoint. No fallback.
                    continue
        self.tasks[owner] = asyncio.create_task(park())

    def wrap_terminal(self, port):
        _require(type(port) is ProtectedNativeTerminalPort and callable(port.preflight), "Expected the selected terminal preflight")
        async def preflight(original):
            try:
                return await port.preflight(original)
            except _WitnessMissing as wait:
                _require(wait.source is self and wait.original == original, "Witness wait source changed")
                owner = self.owner_for_original(original)
                # The underlying task may have been paused while its read completed.
                paused = owner.pool.is_paused("UIF")
                attempt, checkpoint, fence, canonical = await self.verify(
                    owner, original, active=True, slot=True, paused=paused)
                self.waiting[original.issue_id] = (owner, original, checkpoint, fence, canonical)
                self.parked.pop(original.issue_id, None)
                if paused:
                    self.schedule(owner)
                return False
        return replace(port, preflight=preflight)

    async def readback(self, issue_id):
        _require(issue_id in _ISSUES, "Witness park readback is outside the selected pair")
        entry = self.parked.get(issue_id)
        waiting = self.waiting.get(issue_id)
        if entry is None:
            return {"schema": "uif.native-normal-witness-park/1", "issue_id": issue_id,
                    "parkable": waiting is not None, "ready_for_checkpoint": False}
        owner, original, checkpoint, fence, canonical = entry
        task = self.tasks.get(owner)
        _require(task is not None and task.done() and not task.cancelled(), "Witness park task remains in flight")
        _, observed, current_fence, current_canonical = await self.verify(
            owner, original, active=False, slot=False, paused=True)
        _require((observed, current_fence, current_canonical) == (checkpoint, fence, canonical)
                 and owner.pool.project_running("UIF") == 0, "Witness park no longer matches the quiescent owner")
        return {"schema": "uif.native-normal-witness-park/1", "issue_id": issue_id, "parkable": True,
                "ready_for_checkpoint": True, "native_pid": os.getpid(), "original": asdict(original),
                "original_sha256": digest(asdict(original)), "checkpoint_sha256": checkpoint,
                "fence_sha256": digest(asdict(fence)), "canonical_sha256": canonical,
                "slot_held": False, "issue_task_running": False, "park_task_running": False}


def bind_normal_witness_park(orchestration, composition, publication, *, owner_for_original):
    """Mount source-pinned factory readers and the existing project pause hook.

    The returned wrappers must enclose the actual acceptance reader/terminal
    preflight. Existing authenticated Native ingress can expose readback(issue).
    No lease/provider/issue/control effect happens at construction.
    """
    from .stokowski_cloudflare.native_composition import NativeComposition
    _require(type(composition) is NativeComposition and callable(owner_for_original), "Expected the actual Native witness owner")
    previous_binding = getattr(composition, "_uif_normal_witness_park", None)
    if previous_binding is not None:
        _require(previous_binding.publication is publication and previous_binding.owner_for_original is owner_for_original,
                 "Witness park owner is already bound")
        return previous_binding
    result = NormalWitnessPark(composition, publication, owner_for_original)
    previous = orchestration.MultiOrchestrator.pause
    def pause(multi, project):
        changed = previous(multi, project)
        if changed and project == "UIF":
            owner = multi.orchestrators.get("UIF")
            if owner is not None:
                result.schedule(owner)
        return changed
    orchestration.MultiOrchestrator.pause = pause
    composition._uif_canary_witness_park_readback = result.readback
    composition._uif_normal_witness_park = result
    return result
