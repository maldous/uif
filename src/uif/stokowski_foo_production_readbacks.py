"""Bounded Foo owner adapters. Neither adapter creates an approval or deploys."""
import asyncio
from dataclasses import dataclass
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_normal_owner_configuration import (
    FooNormalOwnerConfiguration, build_foo_configured_initial_plan_source,
)


def bind_foo_approved_plan_inbox(*, config, approval_root, observe_source):
    """Adopt only an exact record independently retained by the enrolled plan owner.

    The approval inbox is separate from the publish shelf. An issue locator alone
    never creates a decision. Proof, claim, workspace and source checks are unchanged.
    """
    require(type(config) is FooNormalOwnerConfiguration
            and isinstance(approval_root, Path) and approval_root.is_absolute()
            and approval_root != Path("/") and ".." not in approval_root.parts,
            "foo_approved_plan_inbox_binding")
    for output in (config.plan_heads, config.plan_records, config.workspace_root,
                   config.stage_policies, config.admission_leaves, config.publisher_journal):
        require(not approval_root.is_relative_to(output) and not output.is_relative_to(approval_root),
                "foo_approved_plan_inbox_overlap")
    publish = build_foo_configured_initial_plan_source(config=config, observe_source=observe_source)

    def adopt(hint):
        from uuid import UUID
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "foo_approved_plan_inbox_hint")
        try:
            issue = str(UUID(hint.issue_id))
        except (TypeError, ValueError, AttributeError):
            issue = None
        require(issue is not None and issue == hint.issue_id, "foo_approved_plan_inbox_hint")
        pin = digest({"project": hint.project, "issue_id": hint.issue_id,
                      "scope_sha256": pinned_sha(hint.scope_sha256)})
        try:
            approval = protected_record(approval_root / ("approved-" + pin + ".json"))
        except FileNotFoundError:
            return None
        require(type(approval) is dict and set(approval) == {"schema", "installation_sha256",
                "release_sha256", "subject_sha256", "approved_policy_sha256", "policy"}
                and (approval["schema"], approval["installation_sha256"], approval["release_sha256"],
                     approval["subject_sha256"]) == ("uif.foo-approved-plan-inbox/1",
                     config.installation_sha256, config.release_sha256, pin)
                and pinned_sha(approval["approved_policy_sha256"]) == digest(approval["policy"]),
                "foo_approved_plan_inbox_record")
        return publish(hint, reviewed_record=approval["policy"],
                       independently_approved_sha256=approval["approved_policy_sha256"])

    return adopt


@dataclass(frozen=True)
class FooDeploymentReadback:
    installation_sha256: str
    release_sha256: str
    source_commit: str
    verification_sha256: str


def bind_bounded_foo_deployment_verifier(*, endpoint, observe_owner, read_owner=None, timeout=5):
    """Read one attested active deployment from the selected owner over Unix IPC.

    The socket is an independent read-only deployment owner, not GitHub merge,
    Native liveness or the static receipt shelf. No caller-specified command,
    destination path or token crosses the wire.
    """
    from .handoff_store import decode, wire
    import socket

    require(type(endpoint) is OwnerEndpoint and callable(observe_owner)
            and (read_owner is None or callable(read_owner)) and type(timeout) is int and 1 <= timeout <= 5,
            "foo_bounded_deployment_binding")
    limit = 4096

    def exchange(raw, selected):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            _peer_equals(connection, endpoint.uid, selected.pid)
            connection.sendall(raw)
            connection.shutdown(socket.SHUT_WR)
            return _read_deadline(connection, timeout, limit=limit)

    def verify(proof, deployment):
        require(type(deployment) is dict and set(deployment) == {"installation_sha256",
                "release_sha256", "source_commit", "verification_sha256"},
                "foo_bounded_deployment_shape")
        value = FooDeploymentReadback(**deployment)
        binding = proof.candidate.binding
        require(pinned_sha(value.installation_sha256) == proof.installation_sha256
                and type(value.source_commit) is str and re.fullmatch(r"[0-9a-f]{40}", value.source_commit)
                and proof.assignment.scope.key.issue_id == binding.issue_id
                and proof.assignment.scope_sha256 == binding.scope_sha256
                and proof.assignment.source.repository == binding.repo,
                "foo_bounded_deployment_scope")
        request = {"schema": "uif.foo-deployment-readback/1", "installation_sha256": value.installation_sha256,
                   "repository": binding.repo, "issue_id": binding.issue_id,
                   "scope_sha256": pinned_sha(binding.scope_sha256),
                   "source_commit": value.source_commit, "release_sha256": pinned_sha(value.release_sha256),
                   "candidate": binding.candidate, "run": binding.run}
        expected_pin = pinned_sha(value.verification_sha256)
        selected = observe_owner()
        require(type(selected) is ControlProcessIdentity, "foo_bounded_deployment_owner")
        raw = (read_owner or exchange)(wire(request), selected)
        row = decode(raw, limit=limit)
        expected = {"schema": request["schema"], "request_sha256": digest(request),
                    "invocation_id": selected.invocation, "deployment": deployment,
                    "verified_receipt_sha256": expected_pin, "active": True}
        require(type(row) is dict and raw == wire(expected) and observe_owner() == selected,
                "foo_bounded_deployment_unverified")
        return True

    async def verified(proof, deployment):
        return await asyncio.to_thread(verify, proof, deployment)

    return verified


def bind_foo_deployment_readback_owner(*, native_uid, observe_native, owner_invocation,
                                       read_active_deployment):
    """Wrap the enrolled destination's real active-release observation."""
    from dataclasses import asdict
    from uuid import UUID

    from .handoff_store import decode, wire
    require(type(native_uid) is int and native_uid > 0 and callable(observe_native)
            and type(owner_invocation) is str and re.fullmatch(r"[0-9a-f]{32}", owner_invocation)
            and callable(read_active_deployment), "foo_deployment_readback_owner")
    allowed = {"schema", "installation_sha256", "repository", "issue_id", "scope_sha256",
               "source_commit", "release_sha256", "candidate", "run"}

    def receive(connection, raw):
        selected = observe_native()
        require(type(selected) is ControlProcessIdentity, "foo_deployment_readback_peer")
        _peer_equals(connection, native_uid, selected.pid)
        req = decode(raw, limit=4096)
        require(type(req) is dict and set(req) == allowed and raw == wire(req)
                and req["schema"] == "uif.foo-deployment-readback/1"
                and type(req["repository"]) is str and re.fullmatch(r"[\w.-]+/[\w.-]+", req["repository"])
                and all(type(req[k]) is str and re.fullmatch(r"[0-9a-f]{40}", req[k])
                        for k in ("source_commit", "candidate"))
                and type(req["run"]) is int and req["run"] >= 0,
                "foo_deployment_readback_locator")
        try:
            issue = str(UUID(req["issue_id"]))
        except (TypeError, ValueError, AttributeError):
            issue = None
        require(issue is not None and issue == req["issue_id"], "foo_deployment_readback_issue")
        for key in ("installation_sha256", "scope_sha256", "release_sha256"):
            pinned_sha(req[key])
        active = read_active_deployment(req)
        require(type(active) is FooDeploymentReadback and
                (active.installation_sha256, active.release_sha256, active.source_commit) ==
                (req["installation_sha256"], req["release_sha256"], req["source_commit"])
                and observe_native() == selected, "foo_deployment_readback_active_release")
        return wire({"schema": req["schema"], "request_sha256": digest(req),
                     "invocation_id": owner_invocation, "deployment": asdict(active),
                     "verified_receipt_sha256": pinned_sha(active.verification_sha256), "active": True})

    return receive
