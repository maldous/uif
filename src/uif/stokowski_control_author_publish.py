"""Publish an exact author original from existing enrolled owner evidence.

The protected deployment supplies authenticated readers. An ordinary grant
authorizes a provider call but is not an approved file policy. A separately
enrolled Control decision must bind that grant to the exact author turn and
paths after Native demonstrates the current claim and prepared workspace.
This owner action cannot issue a grant, obtain a claim, or prepare a checkout.
"""

import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
from uuid import UUID

from .effect_authority import AuthorityIdentity, Lease, wire_seconds
from .handoff_store import digest, Hold, require, wire
from .native_model_adapter import TurnKey, Unavailable
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.ordinary_provisioning import _protected_directory, _publish_at
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_control_author_original import ControlAuthorOriginalPin, _record_identity, _SCHEMA
from .stokowski_native_author_receipt import _approved_paths, _directory_identity
from .stokowski_native_provider_runner import NativeStage

_REPOSITORY = "1447590493"
_PROJECT = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"


@dataclass(frozen=True)
class ControlAuthorPathDecision:
    """One authenticated Control path decision, not inferred from the grant."""

    stage: NativeStage
    turn: TurnKey
    route: ProviderRoute
    grant_sha256: str
    claim_sha256: str
    workspace_directory: tuple[int, int]
    approved_paths: tuple[str, ...]
    sandbox_workspace_write: bool


@dataclass(frozen=True)
class NativePreparedAuthorObservation:
    """Exact prepared workspace attested by the enrolled Native custodian."""

    stage: NativeStage
    commit: str
    workspace_directory: tuple[int, int]
    workspace_exclusive: bool


def native_author_claim_fingerprint(claim):
    """Stable across expiry-only renewals, different for a successor fence."""
    require(type(claim) is NativeClaim and type(claim.lease) is Lease, "author_native_claim")
    return digest({"project": claim.project, "attempt_id": claim.attempt_id,
                   "fence": asdict(claim.lease.fence)})


def _observe(stage, turn, route, identity, expected_attempt, grant, claim, placement, decision, now):
    keys = _record_identity(stage, turn, route)
    claim_sha = native_author_claim_fingerprint(claim)
    f = claim.lease.fence
    key = f.scope.key
    require(
        claim.project == "UIF" and claim.attempt_id == expected_attempt
        and f.scope.repository_id == _REPOSITORY and key.issue_id == stage.issue_id
        and str(UUID(key.issue_id)) == key.issue_id
        and key.workspace_id == route.workspace_id and key.project_id == route.project_id == _PROJECT
        and f.source.repository == route.repository == "maldous/uif" and f.source.branch == "develop"
        and (f.authority_id, f.deployment_sha256, f.policy_sha256, f.owner_session)
        == (identity.authority_id, identity.deployment_sha256, identity.policy_sha256, identity.session_id)
        and claim.lease.expires_at > now,
        "author_native_claim",
    )
    require(
        type(grant) is dict
        and wire(grant.get("scope")) == wire(asdict(f.scope))
        and wire(grant.get("source")) == wire(asdict(f.source))
        and grant.get("sessions") == [f.owner_session]
        and grant.get("attempt_ids") == [expected_attempt]
        and grant.get("allow_provider") is True
        and grant.get("review_of") == {}
        and "fresh_assessment" not in grant
        and wire_seconds(grant.get("valid_until")) > now,
        "author_control_grant",
    )
    directory = _directory_identity(stage.workspace)
    require(
        type(placement) is NativePreparedAuthorObservation and placement.stage == stage
        and placement.commit == f.source.head
        and placement.workspace_exclusive is True and directory is not None
        and placement.workspace_directory == directory,
        "author_native_prepared_workspace",
    )
    require(
        type(decision) is ControlAuthorPathDecision
        and (decision.stage, decision.turn, decision.route) == (stage, turn, route)
        and decision.grant_sha256 == digest(grant)
        and decision.claim_sha256 == claim_sha
        and decision.workspace_directory == directory
        and decision.sandbox_workspace_write is True
        and type(decision.approved_paths) is tuple,
        "author_control_path_decision",
    )
    paths = _approved_paths(decision.approved_paths)
    require(paths == decision.approved_paths, "author_control_path_decision")
    raw = wire(keys | {
        "schema": _SCHEMA, "claim_sha256": claim_sha, "source_base_commit": placement.commit,
        "workspace_directory": list(directory), "approved_paths": list(paths),
        "workspace_exclusive": True, "sandbox_workspace_write": True,
    })
    return raw, claim_sha


def _publish(root, stage, turn, placement, raw):
    from .stokowski_foo_writer_barrier import guard_send
    with guard_send(), _protected_directory(root, 0) as fd:
        require(_directory_identity(stage.workspace) == placement.workspace_directory,
                "author_native_prepared_workspace")
        _publish_at(fd, turn.invocation + ".json", raw, 0)
        require(_directory_identity(stage.workspace) == placement.workspace_directory,
                "author_native_prepared_workspace")


def bind_control_author_original_publish(*, root, native_identity, route, read_grant_original,
                                         read_approved_paths, read_native_claim, verify_native_claim,
                                         observe_prepared_workspace, clock):
    """Build an action for the protected root-owned Control publisher.

    Claim reader is passed the approved authority's attempt token, not a
    guessed conversion of Native's local numeric attempt. The enrolled
    Control original reader resolves it from the same authenticated dispatch
    request. The other owner readers resolve only the requested stage and
    turn, and never accept raw paths or work authority from the caller. Mounting this function does not enroll
    any of those roles.
    """
    if (
        not isinstance(root, Path) or not root.is_absolute() or ".." in root.parts
        or type(native_identity) is not AuthorityIdentity or type(route) is not ProviderRoute
        or (route.provider, route.client, route.repository, route.roles)
        != ("codex", "codex", "maldous/uif", frozenset({"author"}))
        or not all(callable(fn) for fn in (read_grant_original, read_approved_paths, read_native_claim,
                                          verify_native_claim, observe_prepared_workspace, clock))
    ):
        raise ValueError("Expected enrolled Control and Native author observations")

    async def publish(stage, turn):
        async def observe():
            grant = await read_grant_original(stage, turn)
            require(type(grant) is dict and type(grant.get("attempt_ids")) is list
                    and len(grant["attempt_ids"]) == 1
                    and type(grant["attempt_ids"][0]) is str, "author_control_grant")
            expected_attempt = grant["attempt_ids"][0]
            claim = await read_native_claim("UIF", expected_attempt, True)
            require(verify_native_claim(native_identity, claim) is True, "author_native_claim_unverified")
            placement = await observe_prepared_workspace(stage, turn)
            decision = await read_approved_paths(stage, turn)
            evidence = _observe(stage, turn, route, native_identity, expected_attempt,
                                grant, claim, placement, decision, wire_seconds(clock()))
            return evidence, placement

        try:
            require(os.getresuid() == (0, 0, 0), "author_control_publisher_identity")
            _record_identity(stage, turn, route)
            evidence, placement = await observe()
            require(await observe() == (evidence, placement), "author_control_original_changed")
            raw, claim_sha = evidence
            await asyncio.to_thread(_publish, root, stage, turn, placement, raw)
            require(await observe() == (evidence, placement), "author_control_original_changed")
            return ControlAuthorOriginalPin(sha256(raw).hexdigest(), claim_sha)
        except (Hold, OSError, TypeError, ValueError, Unavailable):
            raise Unavailable("No verified Control author original could be published") from None

    return publish
