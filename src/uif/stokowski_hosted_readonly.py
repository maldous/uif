"""Bind a native read-only turn to its enrolled hosted provider callback."""

from dataclasses import dataclass
import time

from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .provider_pool import ProviderRoute
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_ordinary_openrouter_worker import verified_ordinary_generation
from .stokowski_trial_openrouter_readback import (
    EXACT_MODEL, EXACT_REVIEW_MODEL, MODEL, REVIEW_MODEL,
    verified_ernie_generation, verified_reviewer_generation,
)


@dataclass(frozen=True)
class VerifiedOpenRouterCompletion:
    """Protected callback result with the authenticated same-generation readback."""

    result: ModelResult
    response: dict
    generation: dict
    reviewer_uid: int | None = None
    repository_inaccessible: bool = False
    account_sha256: str | None = None
    credential_epoch_sha256: str | None = None


@dataclass(frozen=True)
class VerifiedAntigravityReview:
    """Evidence returned by the protected signed-in reviewer callback."""

    result: ModelResult
    account_sha256: str
    credential_epoch_sha256: str
    model: str
    observed_at: float
    expires_at: float
    included_quota: bool
    credits_enabled: bool
    repository_inaccessible: bool


@dataclass(frozen=True)
class HostedReadOnlySender:
    route: ProviderRoute
    role: str
    invoke: object
    ordinary_offer: ExactOpenRouterOffer | None = None

    @property
    def model(self):
        return self.route.model

    async def __call__(self, call):
        expected = {"assess": "assess", "review": "independent-review"}.get(self.role)
        stage = call.stage
        clients = {"openrouter": "opencode", "groq": "opencode", "cloudflare": "workers-ai",
                   "antigravity": "agy"}
        ordinary = type(self.ordinary_offer) is ExactOpenRouterOffer
        allowed_openrouter = (REVIEW_MODEL, EXACT_REVIEW_MODEL) if self.role == "review" else (MODEL, EXACT_MODEL)
        if (
            expected is None or self.route.provider not in clients
            or self.route.client != clients[self.route.provider]
            or (self.route.provider == "openrouter" and not ordinary and self.route.model not in allowed_openrouter)
            or (ordinary and (
                self.route.provider != "openrouter"
                or (self.ordinary_offer.model, self.ordinary_offer.role) != (self.route.model, self.role)
                or not self.ordinary_offer.current(time.time())
            ))
            or (self.route.provider == "antigravity"
                and (self.role, self.route.model) != ("review", "gemini-4-hydrogen-low"))
            or self.route.roles != frozenset({self.role})
            or (stage.stage, stage.role, stage.permission_mode) != (expected, self.role, "plan")
            or (call.turn.runner, call.turn.model) != (self.route.client, self.route.model)
            or not callable(self.invoke) or not callable(call.assert_current)
        ):
            raise Unavailable("Hosted read-only turn is outside its enrolled route")
        await call.assert_current()
        result = await self.invoke(call)
        if self.route.provider == "openrouter":
            if type(result) is not VerifiedOpenRouterCompletion:
                raise UnconfirmedTurn("Original OpenRouter generation evidence is unavailable")
            verifier = verified_ernie_generation
            if self.role == "review":
                if (
                    type(result.reviewer_uid) is not int or result.reviewer_uid != 883
                    or result.repository_inaccessible is not True
                    or (result.account_sha256, result.credential_epoch_sha256)
                    != (self.route.account_sha256, self.route.credential_epoch_sha256)
                ):
                    raise UnconfirmedTurn("OpenRouter reviewer execution custody is unverified")
                verifier = verified_reviewer_generation
            if ordinary:
                verified = verified_ordinary_generation(self.ordinary_offer, result.response, result.generation)
            else:
                verified = verifier(result.response, result.generation)
            if not verified:
                raise UnconfirmedTurn("Original OpenRouter generation identity or cost differs")
            try:
                choices = result.response["choices"]
                message = choices[0]["message"]
                bound = (
                    len(choices) == 1 and choices[0]["finish_reason"] == "stop"
                    and message["role"] == "assistant" and not message.get("tool_calls")
                    and message["content"] == result.result.text
                    and result.result.session_id == result.generation["id"]
                )
            except (IndexError, KeyError, TypeError, AttributeError):
                bound = False
            if not bound:
                raise UnconfirmedTurn("Original OpenRouter completion differs from the native result")
            result = result.result
        if self.route.provider == "antigravity":
            now = time.time()
            if (
                type(result) is not VerifiedAntigravityReview
                or (result.account_sha256, result.credential_epoch_sha256, result.model)
                != (self.route.account_sha256, self.route.credential_epoch_sha256, self.route.model)
                or not result.observed_at <= now < result.expires_at
                or now - result.observed_at > 90
                or result.included_quota is not True or result.credits_enabled is not False
                or result.repository_inaccessible is not True
            ):
                raise UnconfirmedTurn("Antigravity review evidence differs from the enrolled account")
            result = result.result
        if type(result) is not ModelResult or result.turn != call.turn or result.author_receipt is not None:
            raise UnconfirmedTurn("Hosted read-only result does not bind the original turn")
        try:
            await call.assert_current()
        except Unavailable:
            # `invoke` has returned a correlated provider result.  A lost
            # custody fence here is post-submission uncertainty, never proof
            # that no client was invoked.
            raise UnconfirmedTurn("Hosted read-only result lost its current fence") from None
        return result
