"""Bind an enrolled Responses quote owner to Native's one-shot preparation.

Startup never queries provider or grant state. At dispatch the protected
owner supplies the actual fresh, exact request and its fenced candidate
senders. No quote alone can claim an issue or start provider work.
"""
from dataclasses import dataclass
from typing import Callable

from .native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from .provider_pool import PoolRequest, PoolSelection
from .stokowski_native_provider_runner import ModelCall, NativeStage, PreparedAuthorNoStart, ProviderSnapshot, ReservedSender
from .stokowski_openai_responses_author import OpenAIResponsesAuthorSender


@dataclass(frozen=True)
class ResponsesAuthorCandidate:
    sender: OpenAIResponsesAuthorSender
    upper_microusd: int


def bind_responses_author_reserver(*, read_admitted, assert_grant, observe_funded, reserve_exact):
    """Build the opt-in Native prepared Author reservation callback.

    read_admitted returns (protected ProviderSnapshot, ordered candidates), or
    NotImplemented to leave Native's existing route choice untouched. An
    admitted but unavailable candidate returns the original protected
    snapshot for a checked, one-preparation hosted fallback. reserve_exact must only return a sender bound
    to the quoted request, not invoke it; None is a definitive no-start.
    """
    if not all(callable(port) for port in (read_admitted, assert_grant, observe_funded, reserve_exact)):
        raise ValueError("Responses Author requires all protected owner ports")

    async def reserve(stage, prompt, assert_current, prepare_once):
        admitted = await read_admitted(stage)
        if admitted is NotImplemented:
            return NotImplemented
        if admitted is None:
            return None
        if type(admitted) is not tuple or len(admitted) != 2:
            raise Unavailable("Invalid protected Responses Author observation")
        snapshot, candidates = admitted
        if (type(stage) is not NativeStage or type(snapshot) is not ProviderSnapshot
                or type(snapshot.request) is not PoolRequest or type(candidates) is not tuple
                or type(snapshot.routes) is not tuple or type(snapshot.request.route_ids) is not tuple):
            raise Unavailable("Invalid protected Responses Author observation")
        request = snapshot.request
        if snapshot.pending_original is not False:
            raise UnconfirmedTurn("Original Author operation requires reconciliation")
        if snapshot.owner_paused is not False:
            return None
        if (stage.role != "author" or request.role != stage.role or request.intent != "new"
                or (request.key.issue_id, request.scope_sha256) != (stage.issue_id, stage.scope_sha256)
                or request.responses is not None or request.original_route is not None):
            raise Unavailable("Responses Author request differs from the current stage")

        seen = set()
        for item in candidates:
            if type(item) is not ResponsesAuthorCandidate or type(item.sender) is not OpenAIResponsesAuthorSender:
                raise Unavailable("Expected an exact enrolled Responses Author candidate")
            route = item.sender.route
            if (route not in snapshot.routes or route.route_id not in request.route_ids
                    or route.route_id in seen or (route.provider, route.client, route.roles)
                    != ("openai-responses", "responses", frozenset({"author"}))):
                raise Unavailable("Responses Author candidate is outside the enrolled roster")
            seen.add(route.route_id)
        candidates = tuple(item for item in candidates if item.sender.route in snapshot.prequote_capable)
        if not candidates:
            return NotImplemented

        async def guarded():
            await assert_current()
            if await assert_grant(stage, request) is not True:
                raise Unavailable("Responses Author grant no longer covers the original")

        await guarded()
        await prepare_once()
        await guarded()
        for item in candidates:
            sender, route = item.sender, item.sender.route
            turn = TurnKey(stage.issue_id, stage.stage, stage.run, stage.attempt,
                           request.operation_id, route.client, route.model)
            call = ModelCall(turn, stage, prompt, None, None, guarded)
            try:
                choice = await sender.quote_post_hook(
                    call, request, author_opt_in=True, upper_microusd=item.upper_microusd,
                    observe=observe_funded,
                )
            except Unavailable:
                # Quote-only preparation never launches the provider. Still
                # stop if the failure was loss of the shared issue/workspace grant.
                await guarded()
                continue
            if type(choice) is not PoolSelection:
                raise Unavailable("Responses quote does not describe a candidate selection")
            if choice.route is None:
                continue
            if (choice.route != route or choice.observation is None
                    or choice.observation.request.operation_id != request.operation_id
                    or choice.observation.request.responses is None):
                raise Unavailable("Responses quote differs from the original candidate")
            await guarded()
            result = await reserve_exact(stage, choice)
            if result is None:
                continue
            if (type(result) is not ReservedSender or result.stage != stage
                    or result.selected_route != route or not callable(result.invoke)
                    or (result.route_id, result.client, result.model, result.invocation)
                    != (route.route_id, route.client, route.model, request.operation_id)):
                raise Unavailable("Prepared Responses reservation differs from its exact quote")
            return result
        return PreparedAuthorNoStart(snapshot, guarded)

    return reserve
