"""Consume a protected owner's existing grant for one private Codex turn."""

from dataclasses import dataclass
from pathlib import Path
import re

from .handoff_store import Hold
from .native_model_adapter import TurnKey, Unavailable
from .provider_pool import ProviderRoute
from .stokowski_native_author_receipt import (
    AuthorCaptureAuthority, _approved_paths, _directory_identity,
)
from .stokowski_native_provider_runner import ModelCall, NativeStage


@dataclass(frozen=True)
class StockAuthorGrant:
    """Exact authority returned by the enrolled owner for the original turn."""

    stage: NativeStage
    turn: TurnKey
    route: ProviderRoute
    authority: AuthorCaptureAuthority


def _prepared_binding(publication, stage, route):
    workspace = stage.workspace
    try:
        if workspace.resolve(strict=True) != workspace:
            raise ValueError
        directory = _directory_identity(workspace)
        from .stokowski_scoped_author_permission import scoped_author_admission
        admission = scoped_author_admission(stage)
        try:
            record = publication._read_working_source(workspace)
        except FileNotFoundError:
            if admission is None:
                raise
            source = admission.assignment.source
            if (
                admission.workspace != workspace
                or admission.workspace_directory != directory
                or (source.repository, source.branch) != (route.repository, "develop")
                or (route.workspace_id, route.project_id)
                != (admission.assignment.scope.key.workspace_id, admission.assignment.scope.key.project_id)
            ):
                raise ValueError
            return directory, source.head
        selection = record.get("selection")
        commit = selection.get("commit")
        if (
            directory is None
            or (record.get("phase"), record.get("issue_id"), record.get("scope_sha256"), record.get("run"))
            != ("prepared", stage.issue_id, stage.scope_sha256, stage.run)
            or (selection.get("repo"), selection.get("ref")) != (route.repository, "refs/heads/develop")
            or type(commit) is not str or not re.fullmatch(r"[0-9a-f]{40}", commit)
        ):
            raise ValueError
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
        raise Unavailable("Private stock author has no matching prepared checkout") from None
    return directory, commit


def bind_stock_author_grant(route, publication, read_grant):
    """Bind the authenticated owner reader, called with only the stage and turn.

    The reader is responsible for authenticating its existing issuer. A typed
    grant by itself is not authentication, a new grant, or a sandbox attestation.
    """
    if (
        type(route) is not ProviderRoute
        or (route.provider, route.client, route.repository, route.roles)
        != ("codex", "codex", "maldous/uif", frozenset({"author"}))
        or not callable(read_grant) or not callable(getattr(publication, "_read_working_source", None))
    ):
        raise ValueError("Expected the enrolled private stock author and grant reader")

    async def capture_authority(call):
        if type(call) is not ModelCall or not callable(call.assert_current):
            raise Unavailable("Private stock author has no current Native original")
        stage, turn = call.stage, call.turn
        if (
            type(stage) is not NativeStage or type(turn) is not TurnKey
            or (stage.stage, stage.role) != ("investigate", "author")
            or stage.permission_mode not in {"auto", "workspace-write"}
            or not isinstance(stage.workspace, Path) or not stage.workspace.is_absolute()
            or stage.workspace.name != stage.issue_identifier
            or (turn.issue_id, turn.stage, turn.run, turn.attempt, turn.runner, turn.model)
            != (stage.issue_id, stage.stage, stage.run, stage.attempt, route.client, route.model)
            or type(turn.invocation) is not str or not re.fullmatch(r"[0-9a-f]{32}", turn.invocation)
        ):
            raise Unavailable("Private stock author differs from the enrolled Native stage")

        await call.assert_current()
        prepared = _prepared_binding(publication, stage, route)
        try:
            grant = await read_grant(stage, turn)
        except (Hold, OSError, TypeError, Unavailable, ValueError):
            raise Unavailable("Protected stock author grant could not be read") from None
        await call.assert_current()
        if (
            type(grant) is not StockAuthorGrant
            or (grant.stage, grant.turn, grant.route) != (stage, turn, route)
            or _prepared_binding(publication, stage, route) != prepared
        ):
            raise Unavailable("Protected stock author grant differs from the current original")

        authority = grant.authority
        if (
            type(authority) is not AuthorCaptureAuthority
            or (authority.source_base_commit, authority.operation) != (prepared[1], turn.invocation)
            or authority.workspace_directory != prepared[0]
            or authority.workspace_exclusive is not True or authority.sandbox_workspace_write is not True
            or type(authority.approved_paths) is not tuple
            or any(type(path) is not str for path in authority.approved_paths)
        ):
            raise Unavailable("Protected stock author grant lacks exact source and confinement authority")
        _approved_paths(authority.approved_paths)
        from .stokowski_scoped_author_permission import scoped_author_admission
        admission = scoped_author_admission(stage)
        if admission is not None and (
            authority.source_base_commit != admission.assignment.source.head
            or authority.workspace_directory != admission.workspace_directory
            or authority.approved_paths != admission.approved_paths
        ):
            raise Unavailable("Protected stock author grant differs from the scoped writable admission")
        return authority

    return capture_authority
