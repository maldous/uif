"""Bind a native read-only turn to its enrolled hosted provider callback."""

from dataclasses import dataclass

from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .provider_pool import ProviderRoute


@dataclass(frozen=True)
class HostedReadOnlySender:
    route: ProviderRoute
    role: str
    invoke: object

    @property
    def model(self):
        return self.route.model

    async def __call__(self, call):
        expected = {"assess": "assess", "review": "independent-review"}.get(self.role)
        stage = call.stage
        clients = {"openrouter": "opencode", "groq": "opencode", "cloudflare": "workers-ai"}
        if (
            expected is None or self.route.provider not in clients
            or self.route.client != clients[self.route.provider]
            or (self.route.provider == "openrouter" and not self.route.model.endswith(":free"))
            or self.route.roles != frozenset({self.role})
            or (stage.stage, stage.role, stage.permission_mode) != (expected, self.role, "plan")
            or (call.turn.runner, call.turn.model) != (self.route.client, self.route.model)
            or not callable(self.invoke) or not callable(call.assert_current)
        ):
            raise Unavailable("Hosted read-only turn is outside its enrolled route")
        await call.assert_current()
        result = await self.invoke(call)
        if type(result) is not ModelResult or result.turn != call.turn or result.author_receipt is not None:
            raise UnconfirmedTurn("Hosted read-only result does not bind the original turn")
        await call.assert_current()
        return result
