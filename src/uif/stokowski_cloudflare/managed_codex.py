"""Bind the native runner to an protected included-use scope for native Codex CLI."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from ..handoff_store import Hold
from ..openai_quota_admission import CodexEvidence, CodexRoute, allows_codex
from .budget import BudgetRefused


def managed_turn_timeout(config):
    """Return the bounded native timeout and the reservation's whole seconds."""
    milliseconds = config.turn_timeout_ms
    if type(milliseconds) is not int or milliseconds <= 0:
        return 0, 0
    milliseconds = min(milliseconds, 60_000)
    return milliseconds, (milliseconds + 999) // 1000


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
    # upstream run_turn. Only the port can supply the verified environment for
    # that callback. The port does not start its own App Server/runner.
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

    def ready(self, now, seconds, *, model):
        if (type(model) is not str or model != self.route.model
                or type(seconds) is not int or not 0 < seconds <= 60):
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

    async def dispatch(self, *, clock, seconds, model, claim, run_native, **turn):
        now = clock()
        ready = self.ready(now, seconds, model=model)
        if ready is None or ready[1].timestamp() > claim.lease.expires_at:
            raise BudgetRefused('Managed Codex admission unavailable')
        evidence, deadline = ready

        async def bounded_invocation(*, environment):
            remaining = int((deadline - clock()).total_seconds() * 1000)
            if remaining <= 0:
                raise BudgetRefused('Managed Codex admission unavailable')
            return await run_native(environment=environment, maximum_runtime_ms=remaining)

        return await self.port.dispatch_fenced(auth_scope_id=self.auth_scope_id, route=self.route,
            claim=claim, evidence=evidence, deadline=deadline, run_native=bounded_invocation, **turn)
