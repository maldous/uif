"""Offline integration seam for a single already-selected model turn.

Availability, account restrictions and funding belong to the caller's existing
selection. An adapter owns exactly one client invocation. A transport error
after invocation has an uncertain outcome and must not trigger substitution.
"""
from dataclasses import dataclass
from decimal import Decimal
import json
import re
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


@dataclass(frozen=True)
class OpenCodeCommand:
    """The one documented, non-interactive OpenCode invocation we admit."""
    argv: tuple[str, ...]
    provider: str
    model: str
    endpoint: str
    timeout_seconds: int
    configuration_sha256: str
    account: str
    max_output_tokens: int


@dataclass(frozen=True)
class OpenCodeProcess:
    """Captured process boundary, supplied by the enrolled executor.

    ``started=False`` is the sole proved pre-send denial.  Once the executor
    has started a process, every non-terminal or malformed outcome remains
    uncertain; the caller must reconcile the same original operation rather
    than try another route.
    """
    started: bool
    returncode: int | None
    stdout: str
    stderr: str = ""


@dataclass(frozen=True)
class OpenCodeTransport:
    """Trusted route configuration injected by the enrolled native sender.

    This seam never reads credentials or configuration files.  The sender is
    responsible for mapping this pinned descriptor to its installed OpenCode
    configuration and enforcing the process timeout. The provider ID selects
    an isolated configured OpenCode provider. The upstream provider and
    account separately identify the evidence and credential scope. These
    fields describe the configuration; they do not qualify it for free use.
    """
    executable: str
    binary_sha256: str
    configuration_sha256: str
    provider: str
    model: str
    endpoint: str
    timeout_seconds: int
    provider_id: str
    account: str
    max_output_tokens: int
    auxiliary_models: tuple[str, ...] = ()


@dataclass(frozen=True)
class OpenCodeOriginalSelection:
    """Immutable selected-route custody passed from the native attempt.

    A TurnKey identifies the logical model turn but not a provider account.
    Console's unpriced stock wire therefore requires this existing custody
    field to prevent an equal model string from being rebound at execution.
    """
    provider: str
    account: str
    model: str
    configuration_sha256: str


_SHA256 = re.compile(r"[a-f0-9]{64}")


def _opencode_destination(route):
    return {
        'openrouter': 'https://openrouter.ai/api/v1/chat/completions',
        'groq': 'https://api.groq.com/openai/v1/chat/completions',
        # Retained signed-out stock-client evidence records this exact
        # Console endpoint.  Admission separately verifies current zero-cost
        # account/quota evidence; this mapping alone never qualifies a route.
        'opencode': 'https://opencode.ai/inference/openai/v1/chat/completions',
    }[route.provider]


def _valid_transport(transport, route, observed_binary_sha256,
                     observed_configuration_sha256, max_output_tokens):
    return (
        type(transport) is OpenCodeTransport
        and isinstance(transport.executable, str) and transport.executable.startswith('/')
        and all(type(value) is str and _SHA256.fullmatch(value) for value in (
            transport.binary_sha256, transport.configuration_sha256,
        ))
        and transport.binary_sha256 == observed_binary_sha256 == route.binary_sha256
        and transport.configuration_sha256 == observed_configuration_sha256
        and transport.provider == route.provider and transport.model == route.model
        and type(transport.provider_id) is str
        and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", transport.provider_id)
        and ((route.provider == 'opencode' and transport.provider_id == 'opencode')
             or (route.provider != 'opencode' and transport.provider_id != route.provider))
        and transport.account == route.account
        and type(transport.max_output_tokens) is int
        and 0 < transport.max_output_tokens <= max_output_tokens
        and transport.endpoint == _opencode_destination(route)
        and type(transport.timeout_seconds) is int and 0 < transport.timeout_seconds <= 3600
        and transport.auxiliary_models == ()
    )


def _parse_opencode_terminal(turn, captured, *, require_zero_cost=False):
    """Parse the documented ``opencode run --format json`` terminal stream."""
    if type(captured) is not OpenCodeProcess:
        raise UnconfirmedTurn('OpenCode executor returned no process receipt')
    if captured.started is False:
        raise Unavailable('OpenCode denied before process start')
    if captured.started is not True:
        raise UnconfirmedTurn('OpenCode process start marker is malformed')
    if captured.returncode != 0 or not isinstance(captured.stdout, str):
        raise UnconfirmedTurn('OpenCode process outcome unknown')
    session_id = None
    texts = []
    terminal = False
    for raw in captured.stdout.splitlines():
        try:
            event = json.loads(raw, parse_float=Decimal if require_zero_cost else float)
        except (TypeError, ValueError):
            raise UnconfirmedTurn('OpenCode emitted malformed structured output') from None
        if type(event) is not dict or type(event.get('sessionID')) is not str:
            raise UnconfirmedTurn('OpenCode event lacks a correlated session')
        if session_id is None:
            session_id = event['sessionID']
        if event['sessionID'] != session_id or not session_id.strip():
            raise UnconfirmedTurn('OpenCode output crossed session boundaries')
        part = event.get('part')
        if type(part) is not dict or part.get('sessionID') != session_id:
            raise UnconfirmedTurn('OpenCode event part lacks the correlated session')
        if event.get('type') == 'text' and part.get('type') == 'text':
            text = part.get('text')
            if type(text) is not str:
                raise UnconfirmedTurn('OpenCode text event is malformed')
            texts.append(text)
        elif event.get('type') == 'step_finish' and part.get('type') == 'step-finish':
            if terminal or part.get('reason') != 'stop':
                raise UnconfirmedTurn('OpenCode did not report one normal terminal step')
            if require_zero_cost and (type(part.get('cost')) not in (int, Decimal)
                                      or isinstance(part.get('cost'), bool)
                                      or part.get('cost') != 0):
                raise UnconfirmedTurn('Stock Console did not report exact zero terminal cost')
            terminal = True
    text = ''.join(texts)
    if not terminal or not session_id or not text.strip():
        raise UnconfirmedTurn('OpenCode did not return a correlated terminal result')
    return ModelResult(turn, session_id, text)


async def run_selected_turn(turn: TurnKey, *, selected: tuple[str, str] | None,
                            invoke: Callable[[TurnKey], Awaitable[ModelResult]]) -> ModelResult:
    if selected != (turn.runner, turn.model):
        raise Unavailable('Selected model unavailable')
    try:
        result = await invoke(turn)
    except Unavailable:
        # A transport may establish that it never started the selected client.
        # Preserve that distinction for the caller's existing admission loop.
        raise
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


async def run_opencode_turn(
    turn: TurnKey, *, original: TurnKey, selected: tuple[str, str] | None,
    route, evidence, now, observed_binary_sha256: str,
    observed_configuration_sha256: str, prompt: str,
    max_output_tokens: int, transport: OpenCodeTransport,
    original_selection: OpenCodeOriginalSelection | None = None,
    execute: Callable[[OpenCodeCommand], Awaitable[OpenCodeProcess]],
) -> ModelResult:
    """Run one exact OpenCode CLI turn through an enrolled sender.

    The command is the v2.3.2 documented structured CLI form.  It specifies
    exactly one provider/model pair, starts a private service, and does not
    resume a session or attach files. An explicit title avoids automatic
    title generation. The enrolled sender must verify the effective isolated
    configuration, credential binding, all effective wire output ceilings, and
    any internal OpenCode requests before qualifying live use. The executor may start the
    process once; a process timeout alone cannot bound SDK retries.
    """
    from uif.opencode_admission import admissible

    if (turn != original or turn.runner != 'opencode' or not turn.invocation
            or selected != (turn.runner, turn.model)
            or not admissible(route, evidence, now=now,
                              observed_binary_sha256=observed_binary_sha256,
                              observed_configuration_sha256=observed_configuration_sha256)
            or route.model != turn.model
            or not isinstance(prompt, str) or not prompt.strip()
            or type(max_output_tokens) is not int or not 0 < max_output_tokens <= 16384
            or not _valid_transport(transport, route, observed_binary_sha256,
                                    observed_configuration_sha256, max_output_tokens)
            or (original_selection is not None and (
                type(original_selection) is not OpenCodeOriginalSelection
                or original_selection.provider != route.provider
                or original_selection.account != route.account
                or original_selection.model != route.model
                or original_selection.configuration_sha256 != observed_configuration_sha256))
            or (route.provider == 'opencode'
                and type(original_selection) is not OpenCodeOriginalSelection)):
        raise Unavailable('Inputs do not identify an admitted OpenCode turn')

    command = OpenCodeCommand(
        argv=(transport.executable, '--standalone', 'run', '--format', 'json',
              '--model', f'{transport.provider_id}/{route.model}',
              '--title', 'UIF native turn', '--archived', '--', prompt),
        provider=route.provider,
        model=route.model,
        endpoint=transport.endpoint,
        timeout_seconds=transport.timeout_seconds,
        configuration_sha256=transport.configuration_sha256,
        account=transport.account,
        max_output_tokens=transport.max_output_tokens,
    )

    async def invoke(key):
        try:
            captured = await execute(command)
        except Unavailable:
            raise
        except Exception as exc:
            raise UnconfirmedTurn('OpenCode executor outcome unknown') from exc
        result = _parse_opencode_terminal(key, captured,
                                         require_zero_cost=route.provider == 'opencode')
        return result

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
        'opencode': 'https://opencode.ai/inference/openai/v1/chat/completions',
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
