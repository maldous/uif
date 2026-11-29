"""Bind the native runner to an owner-installed, already managed Codex session."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from ..handoff_store import Hold
from ..openai_quota_admission import CodexEvidence, CodexRoute, allows_codex
from .budget import BudgetRefused


@dataclass(frozen=True)
class PassiveCodexEvidence:
    session_id: str
    quota: CodexEvidence


class ManagedCodexPort(Protocol):
    # Read an already received, attributed observation. Do not call the account
    # usage RPC, open a new session, refresh credentials or launch a turn.
    def read_passive(self) -> PassiveCodexEvidence | None: ...

    # Read the existing native original. False/unknown prevents route switching.
    def original_clear(self, issue_id: str, attempt_id: str) -> bool: ...

    # The installed native sender owns same-session/epoch validation, atomic
    # included-only reservation, spend exclusion and original reconciliation.
    # The claim and scoped native turn are supplied by the existing scheduler.
    async def dispatch_fenced(self, *, session_id, route, claim, evidence, deadline,
                              issue, attempt, prompt, workspace, on_event, on_pid): ...


@dataclass(frozen=True)
class ManagedCodexBinding:
    session_id: str
    route: CodexRoute
    port: ManagedCodexPort

    def __post_init__(self):
        if (type(self.session_id) is not str or not 0 < len(self.session_id) <= 192
                or type(self.route) is not CodexRoute
                or not callable(getattr(self.port, 'read_passive', None))
                or not callable(getattr(self.port, 'dispatch_fenced', None))
                or not callable(getattr(self.port, 'original_clear', None))):
            raise ValueError('Expected installed managed Codex port and session')

    def ready(self, now, seconds):
        if type(seconds) is not int or seconds <= 0:
            return None
        try:
            observation = self.port.read_passive()
        except (Hold, OSError, RuntimeError):
            return None
        deadline = now + timedelta(seconds=seconds)
        if (type(observation) is not PassiveCodexEvidence or observation.session_id != self.session_id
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
        return await self.port.dispatch_fenced(session_id=self.session_id, route=self.route,
            claim=claim, evidence=evidence, deadline=deadline, **turn)
