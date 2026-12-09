"""Compose direct Workers AI with a separately enrolled local Author editor.

This adapter does not implement a shell, change Assess, mount a site, or let
provider output choose files or credentials. The protected editor owns the
proposal format and confinement. Native still verifies the full terminal diff.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import AsyncContextManager, Awaitable, Callable

from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.account_admission import FreeRoute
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
    max_file_bytes: int
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    async def __call__(self, call: ModelCall) -> ModelResult:
        stage = call.stage
        if (
            type(self.route) is not FreeRoute or self.route.gateway_id is not None
            or self.route.model not in MODEL_RESERVATIONS
            or type(self.selected) is not ProviderRoute
            or (self.selected.provider, self.selected.client, self.selected.roles)
            != ("cloudflare", RUNNER, frozenset({"author"}))
            or (self.selected.model, self.selected.credential_epoch_sha256)
            != (self.route.model, self.route.credential_epoch_sha256)
            or type(self.editor) is not WorkersAIAuthorEditor or self.editor.route != self.selected
            or self.editor.direct_route != self.route
            or not callable(self.editor.apply) or not callable(self.reserve)
            or type(self.authority) is not AuthorCaptureAuthority
            or self.authority.workspace_directory is None or not _valid_prompt(call)
        ):
            raise Unavailable("Exact Workers AI Author editor or direct route is not enrolled")
        prepared = await prepare_author_workspace(
            stage.workspace, stage, call.turn, self.selected, self.authority, call.assert_current,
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
