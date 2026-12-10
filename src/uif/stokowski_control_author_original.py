"""Read one independently pinned Control author original, never issue a grant.

The current Native owner supplies the claim observation, and the enrolled
Control owner supplies the original's fingerprint. Neither may be inferred
from a provider route, the presence of a checkout, or a Linear issue state.
This module creates no listeners, claims, assignments, or workspace effects.
"""
import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
import re

from .handoff_store import decode, require, wire, Hold
from .native_model_adapter import TurnKey, Unavailable
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.ordinary_provisioning import _protected_directory, _read_record_at
from .stokowski_native_author_receipt import AuthorCaptureAuthority, _approved_paths, _directory_identity
from .stokowski_native_provider_runner import NativeStage
from .stokowski_stock_author_grant import StockAuthorGrant
from .quota_handoff import TOKEN

_SCHEMA = "uif.foo-control-author-original/1"
_SHA = re.compile(r"[a-f0-9]{64}")
_COMMIT = re.compile(r"[a-f0-9]{40}")
_INVOCATION = re.compile(r"[a-f0-9]{32}")


@dataclass(frozen=True)
class ControlAuthorOriginalPin:
    """Owner-protected digest and exact current Native claim digest."""

    original_sha256: str
    claim_sha256: str


def _stage_record(stage):
    """Preserve historical stage bytes; bind explicit capability extensions.

    The empty default was absent before NativeStage gained owner-declared
    capabilities. Do not rehash retained originals just because the Python
    dataclass acquired that field. A nonempty scope has a canonical sorted
    JSON list and therefore cannot match an older, unscoped original.
    """
    require(type(stage) is NativeStage
            and type(stage.required_capabilities) is frozenset
            and type(stage.managed) is bool
            and all(type(value) is str and TOKEN.fullmatch(value)
                    for value in stage.required_capabilities),
            "control_author_original_capabilities")
    row = asdict(stage)
    capabilities = row.pop("required_capabilities")
    managed = row.pop("managed")
    row["workspace"] = str(stage.workspace)
    if capabilities:
        row["required_capabilities"] = sorted(capabilities)
    if managed:
        row["managed"] = True
    return row


def _record_identity(stage, turn, route):
    require(
        type(stage) is NativeStage and type(turn) is TurnKey
        and type(route) is ProviderRoute
        and (stage.stage, stage.role) == ("investigate", "author")
        and stage.permission_mode in {"auto", "workspace-write"}
        and (turn.issue_id, turn.stage, turn.run, turn.attempt, turn.runner, turn.model)
        == (stage.issue_id, stage.stage, stage.run, stage.attempt, route.client, route.model)
        and type(turn.invocation) is str and _INVOCATION.fullmatch(turn.invocation)
        and type(stage.scope_sha256) is str and _SHA.fullmatch(stage.scope_sha256)
        and isinstance(stage.workspace, Path) and stage.workspace.is_absolute()
        and stage.workspace.name == stage.issue_identifier,
        "control_author_original_scope",
    )
    route_row = asdict(route)
    route_row["roles"] = sorted(route.roles)
    return {
        "stage": _stage_record(stage),
        "turn": asdict(turn),
        "route": route_row,
    }


def _observe(root, stage, turn, route, pin, claim):
    expected = _record_identity(stage, turn, route)
    require(
        type(pin) is ControlAuthorOriginalPin
        and type(pin.original_sha256) is str and _SHA.fullmatch(pin.original_sha256)
        and type(pin.claim_sha256) is str and _SHA.fullmatch(pin.claim_sha256)
        and type(claim) is str and claim == pin.claim_sha256,
        "control_author_original_unbound",
    )
    with _protected_directory(root, 0) as fd:
        raw = _read_record_at(fd, turn.invocation + ".json", 0)
        require(raw is not None and sha256(raw).hexdigest() == pin.original_sha256,
                "control_author_original_digest")
        row = decode(raw)
        require(
            row.keys() == {
                "schema", "stage", "turn", "route", "claim_sha256", "source_base_commit",
                "workspace_directory", "approved_paths", "workspace_exclusive",
                "sandbox_workspace_write",
            }
            and row["schema"] == _SCHEMA and row["claim_sha256"] == pin.claim_sha256
            and all(wire(row[k]) == wire(v) for k, v in expected.items())
            and type(row["source_base_commit"]) is str and _COMMIT.fullmatch(row["source_base_commit"])
            and type(row["workspace_directory"]) is list and len(row["workspace_directory"]) == 2
            and all(type(item) is int and item > 0 for item in row["workspace_directory"])
            and tuple(row["workspace_directory"]) == _directory_identity(stage.workspace)
            and type(row["approved_paths"]) is list
            and row["workspace_exclusive"] is True and row["sandbox_workspace_write"] is True,
            "control_author_original_scope",
        )
        paths = _approved_paths(row["approved_paths"])
        require(list(paths) == row["approved_paths"], "control_author_original_paths")
        return StockAuthorGrant(stage, turn, route, AuthorCaptureAuthority(
            row["source_base_commit"], paths, turn.invocation, True, True,
            tuple(row["workspace_directory"]),
        ))


def bind_control_author_original_reader(*, root, route, read_control_pin, observe_current_claim):
    """Provide the async callback for the existing stock writer integration.

    Both callbacks must already be mounted to the enrolled authorities.
    observe_current_claim returns the authoritative digest of the current
    lease for this exact original, or None. No default source is provided.
    """
    if (
        not isinstance(root, Path) or not root.is_absolute() or ".." in root.parts
        or type(route) is not ProviderRoute
        or (route.provider, route.client, route.repository, route.roles)
        != ("codex", "codex", "maldous/uif", frozenset({"author"}))
        or not callable(read_control_pin) or not callable(observe_current_claim)
    ):
        raise ValueError("Expected existing enrolled Control and Native author evidence")

    async def read(stage, turn):
        try:
            _record_identity(stage, turn, route)
            pin = await read_control_pin(stage, turn)
            claim = await observe_current_claim(stage, turn)
            grant = await asyncio.to_thread(_observe, root, stage, turn, route, pin, claim)
            require(await observe_current_claim(stage, turn) == claim,
                    "control_author_original_lease_changed")
            return grant
        except (Hold, OSError, TypeError, ValueError, Unavailable):
            raise Unavailable("No verified current Control author original") from None

    return read
