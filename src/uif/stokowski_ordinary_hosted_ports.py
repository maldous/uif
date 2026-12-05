"""Typed hosted stage registrations for the protected ordinary native release."""

from dataclasses import replace
import re

from .native_model_adapter import Unavailable
from .provider_pool import ProviderRoute
from .stokowski_native_author_receipt import AuthorCaptureAuthority
from .stokowski_trial_author_transport import (
    OrdinaryAuthorEndpoint, TrialAuthorOriginal, bind_trial_author_client,
)
from .stokowski_trial_core_binding import OrdinaryCoreAuthorScope
from .stokowski_trial_hosted_site import ordinary_endpoint
from .stokowski_trial_hosted_transport import bind_hosted_trial_sender
from .stokowski_trial_openrouter_readback import EXACT_REVIEW_MODEL, REVIEW_MODEL
from .stokowski_uif1359_composition import LocalReviewerPort, OpenRouterAuthorPort


def bind_ordinary_author_port(port, scope, endpoint, publication):
    """Bind a previously enrolled free route to its exact protected receiver."""
    if (
        type(port) is not OpenRouterAuthorPort or type(scope) is not OrdinaryCoreAuthorScope
        or type(endpoint) is not OrdinaryAuthorEndpoint or scope.route != port.route
        or (endpoint.issue_id, endpoint.scope_sha256, endpoint.client_uid)
        != (scope.issue_id, scope.scope_sha256, scope.publisher_uid)
    ):
        raise ValueError("Ordinary author port and protected enrollment differ")
    invoke = bind_trial_author_client(endpoint, timeout=port.transport.timeout_seconds)

    async def original(call):
        stage, turn = call.stage, call.turn
        if (
            (stage.issue_id, stage.issue_identifier, stage.scope_sha256, stage.workspace,
             stage.stage, stage.role)
            != (scope.issue_id, scope.identifier, scope.scope_sha256, scope.workspace,
                "investigate", "author")
            or stage.permission_mode not in {"auto", "workspace-write"}
            or (turn.issue_id, turn.run, turn.attempt, turn.runner, turn.model)
            != (stage.issue_id, stage.run, stage.attempt, scope.route.client, scope.route.model)
            or not callable(call.assert_current)
        ):
            raise Unavailable("Ordinary author lost its current prepared issue custody")
        await call.assert_current()
        return TrialAuthorOriginal(stage.issue_id, stage.scope_sha256, stage.run, stage.attempt, turn.invocation)

    async def authority(call):
        current = await original(call)
        record = publication._read_working_source(scope.workspace)
        selection = record.get("selection")
        if (
            (record.get("phase"), record.get("issue_id"), record.get("scope_sha256"), record.get("run"))
            != ("prepared", current.issue_id, current.scope_sha256, current.run)
            or type(selection) is not dict
            or (selection.get("repo"), selection.get("ref")) != ("maldous/uif", "refs/heads/develop")
            or not re.fullmatch(r"[0-9a-f]{40}", str(selection.get("commit", "")))
        ):
            raise Unavailable("Ordinary author has no matching prepared source")
        await call.assert_current()
        return AuthorCaptureAuthority(
            selection["commit"], scope.approved_paths, current.invocation,
            workspace_exclusive=True, sandbox_workspace_write=True,
        )

    async def execute(call, command):
        if command.permission_mode not in {"auto", "workspace-write"} or command.workspace != scope.workspace:
            raise Unavailable("Ordinary hosted author requires the fenced writable mode")
        return await invoke(await original(call), call.prompt)

    return replace(port, source_authority=authority, execute_original=execute)


def bind_ordinary_reviewer_port(route, *, shared_key_author, max_prompt_bytes):
    """Keep exact candidate review with the native composition."""
    if (
        type(route) is not ProviderRoute
        or (route.repository, route.provider, route.client, route.roles)
        != ("maldous/uif", "openrouter", "opencode", frozenset({"review"}))
        or route.model not in {REVIEW_MODEL, EXACT_REVIEW_MODEL}
        # This socket uses the same pinned key as the ordinary author worker.
        # Configuration cannot turn that into a distinct billing principal.
        or type(shared_key_author) is not ProviderRoute
        or shared_key_author.provider != "openrouter"
        or (route.account_sha256, route.credential_epoch_sha256)
        != (shared_key_author.account_sha256, shared_key_author.credential_epoch_sha256)
        or type(max_prompt_bytes) is not int or not 0 < max_prompt_bytes <= 65536
    ):
        raise ValueError("Expected the enrolled ordinary hosted reviewer route")
    sender = bind_hosted_trial_sender(ordinary_endpoint("review"), route, "review")
    return LocalReviewerPort(route, sender, max_prompt_bytes)
