"""Maintain only a live, authenticated canary normal settlement's same lease.

There is no background claim keeper. The existing Native settlement context or
terminal owner call must present the exact active task/run and retained normal
continuation. Historical rows, holds, missing slots and expired fences do not
gain maintenance. Cold entry uses the existing verified settlement_context;
this module never reconstructs a claim, invents a slot or changes a checkpoint.
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, replace

from .native_model_adapter import Unavailable
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_native_terminal_settlement import NativeTerminalOriginal, ProtectedNativeTerminalPort
from .stokowski_writable_author_heartbeat import _joined_read

_ISSUES = frozenset({"df3dabba-f7c0-4029-9a2f-03389013a716", "3d53f929-d54c-47ec-8266-88b10d26ea81"})


def _require(value, reason):
    if not value:
        raise Unavailable(reason)


class NormalSettlementLeaseMaintenance:
    def __init__(self, composition, publication):
        self.composition, self.publication = composition, publication
        self._caller = ContextVar("native_normal_lease_caller", default=None)
        self._previous = composition.settlement_context

    def _task(self):
        supplied = self._caller.get()
        if supplied is not None:
            return supplied
        try:
            return asyncio.current_task()
        except RuntimeError:
            return None

    def _selected(self, owner, issue, attempt):
        record = getattr(attempt, "settlement_record", None)
        return (getattr(owner, "project_name", None) == "UIF" and issue.id in _ISSUES
                and type(record) is dict and record.get("kind") == "worker"
                and record.get("issue_id") == issue.id and record.get("identifier") == issue.identifier
                and record.get("state") == attempt.state_name
                and record.get("phase") in {"report-unknown", "transition", "complete"}
                and not record.get("terminal_retired") and not record.get("gate_retired")
                and (record.get("phase") != "complete" or "native_terminal_original" in record)
                and all(type(record.get(key)) is str and bool(record[key]) for key in (
                    "normal_delivery_control_request_id", "normal_delivery_receipt_sha256",
                    "normal_delivery_authority_attempt_id")))

    def _local(self, owner, issue, attempt):
        task, record = self._task(), attempt.settlement_record
        _require(task is not None and not task.done() and not task.cancelling()
                 and owner.running.get(issue.id) is attempt and owner._tasks.get(issue.id) is task
                 and issue.id in owner.claimed and issue.id not in owner.completed
                 and issue.id not in owner._pending_gates and issue.id in owner._slot_held
                 and owner.pool is not None and not owner.pool.is_paused("UIF")
                 and attempt.status == "settling"
                 and owner._issue_state_runs.get(issue.id) == record.get("run")
                 and owner._issue_current_state.get(issue.id) == record.get("state")
                 and self.publication.scope(issue) == record.get("scope_sha256"),
                 "Normal settlement lease maintenance lacks its active Native original")

    def _maintain(self, owner, issue, attempt, pair):
        self._local(owner, issue, attempt)
        proof = self.composition.normal_delivery_proof(issue.id)
        _require(type(proof) is NormalDeliveryContinuation,
                 "Normal settlement lease maintenance requires its authenticated continuation")
        grant, bound = pair
        record = attempt.settlement_record
        selected = dict(proof.stage_attempts).get(attempt.state_name)
        _require(grant == proof.assignment and len(grant.attempts) == 3
                 and grant.expected_grant_sha256 is None
                 and selected == bound.attempt_id
                 and proof.claim.project == bound.project and proof.claim.attempt_id in grant.attempts
                 and bound.lease.fence == proof.claim.lease.fence
                 and record["normal_delivery_control_request_id"] == proof.control_request_id
                 and record["normal_delivery_receipt_sha256"] == proof.receipt_sha256
                 and record["normal_delivery_authority_attempt_id"] == selected
                 and record["scope_sha256"] == grant.scope_sha256
                 and record["run"] == proof.candidate.binding.run,
                 "Normal settlement lease maintenance cannot substitute an original")
        # The context is the existing authenticated warm/cold settlement path.
        # current() alone performs the existing same-fence live renewal CAS.
        current = self.composition.current(issue.id)
        _require(current.project == bound.project and current.attempt_id == bound.attempt_id
                 and current.lease.fence == bound.lease.fence
                 and self.composition.remote.verify_claim(self.composition.remote.identity, current) is True
                 and current.lease.expires_at > self.composition.remote.clock().timestamp(),
                 "Normal settlement lease maintenance cannot restore an expired or changed fence")
        self._local(owner, issue, attempt)
        return current

    @contextmanager
    def settlement_context(self, owner, issue, attempt):
        # Keep all historical/unselected behavior in the existing context. A
        # selected held task gains no renewal; its caller retains normal holds.
        selected = self._selected(owner, issue, attempt)
        if selected:
            self._local(owner, issue, attempt)
        with self._previous(owner, issue, attempt) as pair:
            if selected:
                self._maintain(owner, issue, attempt, pair)
            yield pair

    def wrap_terminal(self, port, *, owner_for_original):
        _require(type(port) is ProtectedNativeTerminalPort and port.project == "UIF"
                 and port.repository == "maldous/uif" and callable(port.preflight)
                 and callable(owner_for_original), "Expected the selected Native terminal owner")

        async def maintain(original):
            _require(type(original) is NativeTerminalOriginal and original.issue_id in _ISSUES
                     and original.project == "UIF" and original.repository == "maldous/uif",
                     "Terminal lease original is outside the selected pair")
            owner = owner_for_original(original)
            issue = owner._last_issues.get(original.issue_id)
            attempt = owner.running.get(original.issue_id)
            _require(issue is not None and issue.identifier == original.issue_identifier
                     and attempt is not None and self._selected(owner, issue, attempt)
                     and attempt.settlement_record.get("run") == original.run
                     and attempt.settlement_record.get("scope_sha256") == original.scope_sha256,
                     "Terminal lease maintenance lacks the retained normal original")
            self._local(owner, issue, attempt)
            task = asyncio.current_task()
            def read():
                token = self._caller.set(task)
                try:
                    proof = self.composition.normal_delivery_proof(issue.id)
                    retained = attempt.settlement_record.get("native_terminal_original")
                    _require(type(proof) is NormalDeliveryContinuation
                             and proof.candidate.binding.candidate == original.candidate
                             and (retained == asdict(original) if retained is not None
                                  else not attempt.settlement_record.get("attempted")),
                             "Terminal lease candidate or retained operation changed")
                    with self.settlement_context(owner, issue, attempt):
                        pass
                finally:
                    self._caller.reset(token)
            await _joined_read(read)
            self._local(owner, issue, attempt)

        async def preflight(original):
            await maintain(original)
            return await port.preflight(original)

        async def read_original(original):
            await maintain(original)
            return await port.read_original(original)

        async def submit(request):
            await maintain(request.original)
            return await port.submit(request)

        return replace(port, preflight=preflight, read_original=read_original, submit=submit)


def install_normal_settlement_lease_maintenance(composition, publication):
    """Mount from the protected factory and wrap its actual terminal port.

    Return value's wrap_terminal(...) must be selected in FooDeliveryPorts. The
    context hook also maintains genuine normal settlement callbacks. There are
    no reads, renewals, new tasks, timers or effects at installation.
    """
    from .stokowski_cloudflare.native_composition import NativeComposition
    _require(type(composition) is NativeComposition and callable(publication.scope),
             "Expected the actual Native normal settlement composition")
    mounted = getattr(composition, "_uif_normal_settlement_lease_maintenance", None)
    if mounted is not None:
        _require(mounted.publication is publication, "Normal settlement maintenance is already bound")
        return mounted
    mounted = NormalSettlementLeaseMaintenance(composition, publication)
    composition.settlement_context = mounted.settlement_context
    composition._uif_normal_settlement_lease_maintenance = mounted
    return mounted
