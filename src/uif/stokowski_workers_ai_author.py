"""Compose direct Workers AI with a separately enrolled local Author editor.

This adapter does not implement a shell, change Assess, mount a site, or let
provider output choose files or credentials. The protected editor owns the
proposal format and confinement. Native still verifies the full terminal diff.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
import re
from typing import AsyncContextManager, Awaitable, Callable

from .handoff_store import digest
from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.account_admission import FreeRoute
from .stokowski_author_workspace_tools import bind_author_workspace_tools
from .stokowski_native_author_receipt import (
    AuthorCaptureAuthority, PreparedAuthorWorkspace, capture_author_postimage,
    prepare_author_workspace,
)
from .stokowski_native_provider_runner import ModelCall
from .stokowski_workers_ai_sender import (
    MODEL_RESERVATIONS, RUNNER, WorkersAIRequest, WorkersAIReservation,
    _direct_request, _send_direct, _valid_prompt,
)


@dataclass(frozen=True)
class WorkersAIAuthorEditor:
    """Existing site-owned bound edit port, not a provider-side tool.

    The installation must bind this port to an isolated editor that rejects
    writes outside the prepared paths and never executes returned text.
    The typed result names the exact provider turn and terminal session.
    """

    route: ProviderRoute
    direct_route: FreeRoute
    apply: Callable[[PreparedAuthorWorkspace, ModelResult, Callable[[], Awaitable[None]]], Awaitable[None]]


@dataclass(frozen=True)
class WorkersAIWritableSender:
    """One direct, budget-reserved text proposal and one confined local apply.

    The injected account owner must reserve per exact original and refuse
    re-entry or replay; this adapter neither retries nor swaps credentials.
    Construction is not a readiness signal or permission to dispatch.
    """

    route: FreeRoute
    selected: ProviderRoute
    deadline: datetime
    authority: AuthorCaptureAuthority
    reserve: Callable[[WorkersAIRequest], AsyncContextManager[WorkersAIReservation]]
    editor: WorkersAIAuthorEditor
    # The enrolled site re-reads the exact live grant/fence and workspace.
    # The Core stage assertion alone does not prove protected authority.
    assert_authority: Callable[
        [ModelCall, AuthorCaptureAuthority, ProviderRoute, FreeRoute], Awaitable[bool]
    ]
    max_file_bytes: int
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    async def __call__(self, call: ModelCall) -> ModelResult:
        stage = call.stage
        if (
            not _exact_direct_author(self.selected, self.route)
            or type(self.editor) is not WorkersAIAuthorEditor or self.editor.route != self.selected
            or self.editor.direct_route != self.route
            or not callable(self.editor.apply) or not callable(self.reserve)
            or not callable(self.assert_authority)
            or type(self.authority) is not AuthorCaptureAuthority
            or self.authority.workspace_directory is None or not _valid_prompt(call)
        ):
            raise Unavailable("Exact Workers AI Author editor or direct route is not enrolled")
        original_call = call

        async def current():
            await original_call.assert_current()
            if await self.assert_authority(original_call, self.authority, self.selected, self.route) is not True:
                raise Unavailable("Workers AI Author live grant or workspace proof is unavailable")

        call = replace(original_call, assert_current=current)
        prepared = await prepare_author_workspace(
            stage.workspace, stage, call.turn, self.selected, self.authority, current,
            max_file_bytes=self.max_file_bytes,
        )
        request = _direct_request(call, self.route, self.deadline)
        proposal = await _send_direct(call, request, self.reserve, self.now)
        try:
            await call.assert_current()
            await self.editor.apply(prepared, proposal, call.assert_current)
            receipt = await capture_author_postimage(prepared, proposal, call.assert_current)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise UnconfirmedTurn("Original Workers AI Author outcome requires reconciliation") from None
        return replace(proposal, author_receipt=receipt)


# One JSON object is the logical framing on the existing text response. Do not
# accept Markdown, multiple edits, alternate field spellings, or duplicate keys.
_EDIT_SCHEMA = "uif.workers-ai-author-edit/1"
_EDIT_FIELDS = frozenset({"schema", "path", "expected_sha256", "old", "new"})
_MAX_EDIT_FRAME = 256 * 1024


def _unique_keys(pairs):
    value = {}
    for name, item in pairs:
        if name in value:
            raise ValueError("duplicate edit field")
        value[name] = item
    return value


def _proposal(text):
    try:
        if type(text) is not str or not 0 < len(text) <= _MAX_EDIT_FRAME:
            raise ValueError("invalid edit frame size")
        if len(text.encode("utf-8")) > _MAX_EDIT_FRAME:
            raise ValueError("invalid edit frame size")
        value = json.loads(text, object_pairs_hook=_unique_keys)
        if (type(value) is not dict or set(value) != _EDIT_FIELDS
                or value["schema"] != _EDIT_SCHEMA
                or any(type(item) is not str or "\0" in item for item in value.values())):
            raise ValueError("invalid edit frame fields")
        # JSON escapes can encode isolated surrogates even in ASCII input.
        for item in value.values():
            item.encode("utf-8")
    except (ValueError, UnicodeError, RecursionError):
        raise Unavailable("Expected one exact Workers AI Author edit object") from None
    return value


def _exact_direct_author(route, direct_route):
    # Same canonical account projection as the existing Foo Free roster.
    # This compares an already-selected owner route with the actual FreeRoute
    # used by the protected reserve port; it does not discover credentials.
    return (
        type(route) is ProviderRoute and type(direct_route) is FreeRoute
        and (route.provider, route.client, route.roles)
        == ("cloudflare", RUNNER, frozenset({"author"}))
        and direct_route.gateway_id is None and direct_route.model in MODEL_RESERVATIONS
        and type(direct_route.account_id) is str
        and re.fullmatch(r"[a-f0-9]{32}", direct_route.account_id) is not None
        and (route.model, route.credential_epoch_sha256, route.account_sha256)
        == (direct_route.model, direct_route.credential_epoch_sha256,
            digest({"account_id": direct_route.account_id}))
    )


def bind_workers_ai_text_editor(route: ProviderRoute, direct_route: FreeRoute) -> WorkersAIAuthorEditor:
    """Provide the isolated site's local edit callback; does not enroll it.

    The site requests one JSON text response, with schema
    uif.workers-ai-author-edit/1 and strings path, expected_sha256, old, new.
    A path/hash mismatch or an invalid frame must not touch any source.
    """
    if not _exact_direct_author(route, direct_route):
        raise ValueError("Expected an exact Workers AI Author and direct route pair")

    async def apply(prepared, proposal, assert_current):
        if (type(prepared) is not PreparedAuthorWorkspace or prepared.route != route
                or type(proposal) is not ModelResult or proposal.turn != prepared.turn):
            raise Unavailable("Workers AI Author edit does not match the prepared turn")
        edit = _proposal(proposal.text)
        preimage = next((state for state in prepared.preimage if state.path == edit["path"]), None)
        if preimage is None or preimage.sha256 is None or preimage.sha256 != edit["expected_sha256"]:
            raise Unavailable("Workers AI edit path or hash differs from the approved preimage")
        tools = bind_author_workspace_tools(prepared, assert_current=assert_current)
        await tools.replace_text(edit["path"], expected_sha256=edit["expected_sha256"],
                                 old=edit["old"], new=edit["new"])

    return WorkersAIAuthorEditor(route, direct_route, apply)
