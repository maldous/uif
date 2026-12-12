"""Check an ordinary Git custody request against enrolled owner observations.

The owner supplies the same socket peer and claim verification used by its
existing effect boundary. This function never changes workspace permissions.
"""
from dataclasses import asdict, dataclass
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import require
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_native_git_publisher import ProtectedGitPublicationRequest


@dataclass(frozen=True)
class NormalGitCustodyOriginal:
    workspace: Path
    workspace_directory: tuple[int, int]
    issue_id: str
    scope_sha256: str
    attempt_id: str
    operation: str
    record_sha256: str
    author_original_sha256: str
    writer_proof: dict | None = None


def custody_original_document(original):
    row = asdict(original) | {"workspace": str(original.workspace)}
    if row["writer_proof"] is None:
        row.pop("writer_proof")
    return row


def writer_proof_pin(proof):
    if proof is None:
        return None
    from .stokowski_native_stock_author import _writer_incarnation
    keys = {"account_sha256", "credential_epoch_sha256", "client_build_sha256"}
    require(type(proof) is dict and keys <= set(proof)
            and _writer_incarnation({name:value for name,value in proof.items() if name not in keys}),
            "foo_normal_git_custody_writer_proof")
    for key in keys:
        pinned_sha(proof[key])
    return dict(proof)


def authorize_normal_git_custody(request, *, continuation, current, author_original_sha256,
                                 observed_operation, observed_record_sha256, now, writer_proof=None):
    """Derive the original from verified owner reads, never request credentials."""
    require(type(request) is ProtectedGitPublicationRequest
            and type(continuation) is NormalDeliveryContinuation and type(current) is NativeClaim,
            "foo_normal_git_custody_original_absent")
    assignment = continuation.assignment
    issue_id = assignment.scope.key.issue_id
    publish_attempt = dict(continuation.stage_attempts).get("publish")
    require(request.workspace == continuation.workspace
            and request.binding == continuation.candidate.binding
            and (request.binding.issue_id, request.binding.scope_sha256, request.binding.repo)
            == (issue_id, assignment.scope_sha256, assignment.source.repository)
            and current.project == continuation.claim.project == "UIF"
            and current.lease.fence == continuation.claim.lease.fence
            and current.attempt_id == publish_attempt
            and current.lease.expires_at > now,
            "foo_normal_git_custody_original_changed")
    require(type(observed_operation) is str and re.fullmatch(r"[0-9a-f]{32}", observed_operation)
            and request.operation == observed_operation
            and request.record_sha256 == pinned_sha(observed_record_sha256),
            "foo_normal_git_custody_publication_changed")
    return NormalGitCustodyOriginal(continuation.workspace, continuation.workspace_directory,
        issue_id, assignment.scope_sha256, current.attempt_id, observed_operation,
        observed_record_sha256, pinned_sha(author_original_sha256), writer_proof_pin(writer_proof))


def bind_normal_git_custody_owner(*, read_current, observe_transfer, freeze_original, clock):
    """Adapt existing enrolled readers and the existing exclusive freeze owner.

    The owner must authenticate and serialize freeze_original by exact original.
    An uncertain freeze is read back, never retried by this invocation.
    """
    from .stokowski_github_publisher_runtime import RepositoryMetadataReceipt

    require(all(callable(port) for port in
                (read_current, observe_transfer, freeze_original, clock)),
            "foo_normal_git_custody_owner_ports")

    async def transfer(request):
        async def checked():
            await request.assert_current()
            values = await read_current(request.binding.issue_id)
            return authorize_normal_git_custody(request, now=clock(), **values)

        original = await checked()
        receipt = await observe_transfer(original)
        if receipt is None:
            require(await checked() == original, "foo_normal_git_custody_original_changed")
            # The effect owner reconciles idempotence durably under its own
            # operation identity; no local lock is substituted for its custody.
            try:
                await freeze_original(original)
            except (OSError, TimeoutError):
                pass
            receipt = await observe_transfer(original)
        require(type(receipt) is RepositoryMetadataReceipt and receipt.workspace == original.workspace
                and receipt.exclusive_publisher is True
                and receipt.author_git_config_read_only is True
                and receipt.author_auth_config_read_only is True,
                "foo_normal_git_custody_transfer_unverified")
        require(await checked() == original, "foo_normal_git_custody_original_changed")
        return receipt

    return transfer


def build_ordinary_git_custody_receiver(*, native_uid, native_endpoint, release_sha256, native_pid,
        observe_native_process, observe_transfer, freeze_original, clock):
    """Compose the existing authenticated Native reader and enrolled root freeze owner."""
    from .handoff_store import digest
    from .stokowski_foo_normal_git_custody_evidence import bind_root_custody_evidence_reader
    from .stokowski_foo_normal_git_custody_ingress import bind_normal_git_custody_ingress
    from .stokowski_foo_admission_publication_transport import ControlProcessIdentity

    require(native_endpoint.uid == native_uid and callable(native_pid)
            and callable(observe_native_process), "foo_normal_git_custody_native_binding")

    def selected_process():
        observed = observe_native_process()
        require(type(observed) is ControlProcessIdentity and observed.pid == native_pid(),
                "foo_normal_git_custody_native_binding")
        return observed

    read = bind_root_custody_evidence_reader(endpoint=native_endpoint, release_sha256=release_sha256,
                                            observe_native_process=selected_process)

    async def read_request(issue_id, operation):
        original = await read(issue_id, operation)
        proof, selected_operation, record_pin, author_pin = original[:4]
        require(selected_operation == operation, "foo_normal_git_custody_publication_changed")

        async def assert_current():
            require(await read(issue_id, operation) == original, "foo_normal_git_custody_original_changed")

        observation = digest({"control_receipt": proof.receipt_sha256, "operation": operation,
                              "record_sha256": record_pin, "author_original_sha256": author_pin})
        return ProtectedGitPublicationRequest(proof.workspace, proof.candidate.binding, operation, record_pin,
                                               observation, assert_current)

    async def transfer(request):
        async def read_current(issue_id):
            original = await read(issue_id, request.operation)
            proof, operation, record_pin, author_pin = original[:4]
            return {"continuation": proof, "current": proof.claim, "author_original_sha256": author_pin,
                    "observed_operation": operation, "observed_record_sha256": record_pin,
                    "writer_proof": original[4] if len(original) == 5 else None}

        owner = bind_normal_git_custody_owner(read_current=read_current, observe_transfer=observe_transfer,
            freeze_original=freeze_original, clock=clock)
        return await owner(request)

    return bind_normal_git_custody_ingress(native_uid=native_uid, native_pid=lambda: selected_process().pid,
            release_sha256=release_sha256, read_request=read_request, transfer=transfer)
