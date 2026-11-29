"""Bind the native runner to an protected included-use scope for native Codex CLI."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from ..handoff_store import Hold
from ..openai_quota_admission import CodexEvidence, CodexRoute, allows_codex
from .budget import BudgetRefused


@dataclass(frozen=True)
class PassiveCodexEvidence:
    auth_scope_id: str
    quota: CodexEvidence


class ManagedCodexPort(Protocol):
    # Read an already received, attributed observation. Do not call the account
    # usage RPC, start another client, refresh credentials or launch a turn.
    def read_passive(self) -> PassiveCodexEvidence | None: ...

    # Read the existing native original. False/unknown prevents route switching.
    def original_clear(self, issue_id: str, attempt_id: str) -> bool: ...

    # The installed native sender owns same-CLI-scope/epoch validation, atomic
    # included-only reservation, spend exclusion and original reconciliation.
    # The existing scheduler supplies the claim and a one-use callback to
    # upstream run_turn. The port does not start its own App Server/runner.
    async def dispatch_fenced(self, *, auth_scope_id, route, claim, evidence, deadline,
                              issue, attempt, run_native): ...


@dataclass(frozen=True)
class ManagedCodexBinding:
    auth_scope_id: str
    route: CodexRoute
    port: ManagedCodexPort

    def __post_init__(self):
        if (type(self.auth_scope_id) is not str or not 0 < len(self.auth_scope_id) <= 192
                or type(self.route) is not CodexRoute
                or not callable(getattr(self.port, 'read_passive', None))
                or not callable(getattr(self.port, 'dispatch_fenced', None))
                or not callable(getattr(self.port, 'original_clear', None))):
            raise ValueError('Expected installed managed Codex port and CLI auth scope')

    def ready(self, now, seconds):
        if type(seconds) is not int or seconds <= 0:
            return None
        try:
            observation = self.port.read_passive()
        except (Hold, OSError, RuntimeError):
            return None
        deadline = now + timedelta(seconds=seconds)
        if (type(observation) is not PassiveCodexEvidence or observation.auth_scope_id != self.auth_scope_id
                or not allows_codex(self.route, observation.quota, operation='new',
                                    now=now, deadline=deadline)):
            return None
        return observation.quota, deadline

    def original_clear(self, issue_id, attempt_id):
        try:
            return self.port.original_clear(issue_id, attempt_id) is True
        except (Hold, OSError, RuntimeError):
            return False

    async def dispatch(self, *, now, seconds, claim, **turn):
        ready = self.ready(now, seconds)
        if ready is None or ready[1].timestamp() > claim.lease.expires_at:
            raise BudgetRefused('Managed Codex admission unavailable')
        evidence, deadline = ready
        return await self.port.dispatch_fenced(auth_scope_id=self.auth_scope_id, route=self.route,
            claim=claim, evidence=evidence, deadline=deadline, **turn)
