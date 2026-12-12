"""Check an ordinary Git custody request against enrolled owner observations.

The owner supplies the same socket peer and claim verification used by its
existing effect boundary. This function never changes workspace permissions.
"""
from dataclasses import dataclass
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


def authorize_normal_git_custody(request, *, continuation, current, author_original_sha256,
                                 observed_operation, observed_record_sha256, now):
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
        observed_record_sha256, pinned_sha(author_original_sha256))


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
