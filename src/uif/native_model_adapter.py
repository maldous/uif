"""Offline integration seam for a single already-selected model turn.

Availability, account restrictions and funding belong to the caller's existing
selection. An adapter owns exactly one client invocation. A transport error
after invocation has an uncertain outcome and must not trigger substitution.
"""
from dataclasses import dataclass
from typing import Awaitable, Callable


@dataclass(frozen=True)
class TurnKey:
    issue_id: str
    stage: str
    run: int
    attempt: int
    invocation: str
    runner: str
    model: str


@dataclass(frozen=True)
class ModelResult:
    turn: TurnKey
    session_id: str
    text: str


class Unavailable(Exception):
    """No client was invoked."""


class UnconfirmedTurn(Exception):
    """The selected client did not return a correlated work result."""


async def run_selected_turn(turn: TurnKey, *, selected: tuple[str, str] | None,
                            invoke: Callable[[TurnKey], Awaitable[ModelResult]]) -> ModelResult:
    if selected != (turn.runner, turn.model):
        raise Unavailable('Selected model unavailable')
    try:
        result = await invoke(turn)
    except Exception as exc:
        raise UnconfirmedTurn('Selected client outcome unknown') from exc
    if (not isinstance(result, ModelResult) or result.turn != turn
            or not isinstance(result.session_id, str) or not result.session_id.strip()
            or not isinstance(result.text, str) or not result.text.strip()):
        raise UnconfirmedTurn('Missing correlated model result')
    return result


async def run_native_turn(turn: TurnKey, *, selected, claude_cfg, hooks_cfg, prompt,
                          workspace_path, issue, attempt, on_event=None, on_pid=None, env=None):
    """Invoke the retained native entry for a fresh attempt.

    The native attempt does not expose run/invocation identifiers; the returned
    key is caller correlation, not an independently authenticated receipt.
    """
    if (turn.runner not in ('codex', 'claude') or claude_cfg.model != turn.model
            or issue.id != turn.issue_id or attempt.issue_id != turn.issue_id
            or attempt.issue_identifier != issue.identifier or attempt.state_name != turn.stage
            or attempt.attempt != turn.attempt or attempt.session_id or attempt.result_text):
        raise Unavailable('Native inputs do not identify a fresh matching turn')

    async def invoke(key):
        from stokowski.runner import run_turn

        returned = await run_turn(key.runner, claude_cfg, hooks_cfg, prompt, workspace_path,
                                  issue, attempt, on_event, on_pid, env)
        if returned is not attempt or returned.status != 'succeeded' or returned.error:
            raise UnconfirmedTurn('Native runner did not confirm this attempt')
        return ModelResult(key, returned.session_id, returned.result_text)

    return await run_selected_turn(turn, selected=selected, invoke=invoke)


async def run_opencode_fixture_turn(
    turn: TurnKey, *, original: TurnKey, selected: tuple[str, str] | None,
    route, evidence, now, observed_binary_sha256: str, prompt: str,
    max_output_tokens: int, fixture_reply: Callable[[TurnKey, dict], Awaitable[ModelResult]],
) -> ModelResult:
    """Conformance only: correlate one text reply via an injected fixture.

    This does not launch OpenCode, perform I/O, or authenticate a production
    receipt. The original identifies the caller's retained attempt.
    """
    from uif.opencode_admission import SingleChatAttempt, admissible

    if (turn != original or turn.runner != 'opencode'
            or not turn.invocation or selected != (turn.runner, turn.model)
            or not admissible(route, evidence, now=now,
                              observed_binary_sha256=observed_binary_sha256)
            or route.model != turn.model
            or not isinstance(prompt, str) or not prompt.strip()
            or type(max_output_tokens) is not int or max_output_tokens <= 0):
        raise Unavailable('Inputs do not identify an admitted OpenCode fixture turn')

    destination = {
        'openrouter': 'https://openrouter.ai/api/v1/chat/completions',
        'groq': 'https://api.groq.com/openai/v1/chat/completions',
    }[route.provider]
    slot = SingleChatAttempt(route, max_output_tokens=max_output_tokens)
    wire = slot.admit(purpose='main', method='POST', url=destination, body={
        'model': turn.model, 'messages': [{'role': 'user', 'content': prompt}],
        'stream': False, 'max_completion_tokens': max_output_tokens,
    })

    async def invoke(key):
        try:
            return await fixture_reply(key, wire)
        finally:
            slot.stop()

    return await run_selected_turn(turn, selected=selected, invoke=invoke)
