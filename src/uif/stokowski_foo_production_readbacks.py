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


@dataclass(frozen=True)
class FooSelectedDestination:
    """One operator-enrolled production destination and its protected selection."""
    repository: str
    unit: str
    selection_path: Path
    receipt_root: Path
    entry_path: Path


def _bound_foo_systemd_destination(destination, observe_process=None,
                                     observe_argv=None, observe_entry=None):
    from hashlib import sha256
    import os
    import stat
    from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity

    require(type(destination) is FooSelectedDestination and type(destination.repository) is str
            and re.fullmatch(r"[\w.-]+/[\w.-]+", destination.repository)
            and all(isinstance(p, Path) and p.is_absolute() and p != Path("/")
                    and ".." not in p.parts for p in (destination.selection_path, destination.receipt_root, destination.entry_path))
            and destination.selection_path.parent != destination.receipt_root
            and not destination.selection_path.is_relative_to(destination.receipt_root),
            "foo_systemd_deployment_binding")
    process = observe_process or bind_control_systemd_identity(destination.unit)

    def process_argv(pid):
        with Path(f"/proc/{pid}/cmdline").open("rb") as stream:
            raw = stream.read(32769)
        require(0 < len(raw) <= 32768 and raw.endswith(b"\0"), "foo_systemd_deployment_argv")
        return raw[:-1].decode("utf-8").split("\0")

    def protected_entry():
        path = destination.entry_path
        for parent in path.parents:
            info = parent.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                    "foo_systemd_deployment_entry_directory")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                    and not info.st_mode & 0o022 and 0 < info.st_size <= 4194304,
                    "foo_systemd_deployment_entry")
            data = stream.read(4194305)
        require(0 < len(data) <= 4194304, "foo_systemd_deployment_entry")
        return sha256(data).hexdigest()

    return process, observe_argv or process_argv, observe_entry or protected_entry


def bind_foo_live_destination_observer(destination):
    """Observe the actual current invocation, selected argv and entry bytes."""
    process, process_argv, protected_entry = _bound_foo_systemd_destination(destination)

    def read(expected):
        require(expected == destination, "foo_live_destination_identity")
        selected = process()
        require(type(selected) is ControlProcessIdentity, "foo_live_destination_active")
        argv = process_argv(selected.pid)
        entry_sha = protected_entry()
        require(str(destination.entry_path) in argv and process() == selected and
                process_argv(selected.pid) == argv and protected_entry() == entry_sha,
                "foo_live_destination_changed")
        return selected, digest(argv), entry_sha

    return read


def bind_foo_systemd_active_deployment(*, destination, observe_process=None, observe_argv=None,
                                       observe_entry=None):
    """Check the exact retained install receipt against Foo's current process.

    This is a destination backend, not a synthetic receipt issuer. Only the
    deployment owner can retain the selected release and its receipt. A merge,
    a selector change alone, or selecting an already-running old PID fails.
    """
    process, process_argv, read_entry = _bound_foo_systemd_destination(
        destination, observe_process, observe_argv, observe_entry)

    def read(locator):
        require(locator["repository"] == destination.repository, "foo_systemd_deployment_destination")
        formation = {key: locator[key] for key in
            ("installation_sha256", "repository", "issue_id", "scope_sha256", "source_commit",
             "release_sha256", "candidate", "run")}
        receipt_path = destination.receipt_root / ("install-" + digest(formation) + ".json")
        receipt = protected_record(receipt_path)
        require(type(receipt) is dict and set(receipt) == {"schema", "formation", "destination_unit",
                "invocation_id", "argv_sha256", "entry_sha256"}
                and (receipt["schema"], receipt["formation"], receipt["destination_unit"]) ==
                ("uif.foo-destination-install-receipt/1", formation, destination.unit),
                "foo_systemd_deployment_install_receipt")
        selected = process()
        require(type(selected) is ControlProcessIdentity and selected.invocation == receipt["invocation_id"],
                "foo_systemd_deployment_invocation")
        expected = {"schema": "uif.foo-live-destination-selection/1", "unit": destination.unit,
                    "repository": destination.repository, "installation_sha256": formation["installation_sha256"],
                    "release_sha256": formation["release_sha256"], "source_commit": formation["source_commit"],
                    "invocation_id": selected.invocation, "argv_sha256": pinned_sha(receipt["argv_sha256"]),
                    "entry_sha256": pinned_sha(receipt["entry_sha256"])}
        argv = process_argv(selected.pid)
        require(protected_record(destination.selection_path) == expected
                and str(destination.entry_path) in argv and digest(argv) == expected["argv_sha256"]
                and read_entry() == expected["entry_sha256"]
                and process() == selected and protected_record(destination.selection_path) == expected
                and protected_record(receipt_path) == receipt and read_entry() == expected["entry_sha256"],
                "foo_systemd_deployment_not_selected")
        return FooDeploymentReadback(formation["installation_sha256"], formation["release_sha256"],
                                     formation["source_commit"], digest(receipt))

    return read
