"""Bounded receiver for the enrolled ordinary Git custody owner."""
from dataclasses import asdict
from hashlib import sha256
import os
import re
import socket
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import decode, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import _peer_equals
from .stokowski_github_publisher_runtime import RepositoryMetadataReceipt
from .stokowski_native_git_publisher import ProtectedGitPublicationRequest


SCHEMA = "uif.foo-normal-git-custody/1"
LIMIT = 4096


def custody_locator(*, release_sha256, issue_id, operation):
    """No workspace, principal, candidate or permissions are accepted on the wire."""
    try:
        canonical = str(UUID(issue_id))
    except (ValueError, AttributeError, TypeError):
        canonical = None
    require(type(issue_id) is str and issue_id == canonical and type(operation) is str
            and re.fullmatch(r"[0-9a-f]{32}", operation), "foo_git_custody_locator")
    return wire({"schema": SCHEMA, "release_sha256": pinned_sha(release_sha256),
                 "issue_id": issue_id, "operation": operation})


def bind_normal_git_custody_ingress(*, native_uid, release_sha256, read_request, transfer):
    """Mount under the existing root custody role and its enrolled Native peer.

    The caller wires the actual protected owner reader and reconciled transfer.
    The request contains only a locator, never an alternate owner or target.
    """
    pin = pinned_sha(release_sha256)
    require(type(native_uid) is int and 0 < native_uid < 2**32 - 1
            and callable(read_request) and callable(transfer), "foo_git_custody_ingress_binding")

    async def receive(connection, raw):
        require(os.geteuid() == 0 and connection.family == socket.AF_UNIX
                and connection.type == socket.SOCK_STREAM, "foo_git_custody_receiver_identity")
        _peer_equals(connection, native_uid)
        row = decode(raw, limit=LIMIT)
        require(type(row) is dict and row.keys() == {"schema", "release_sha256", "issue_id", "operation"}
                and raw == custody_locator(release_sha256=pin, issue_id=row["issue_id"],
                                           operation=row["operation"]), "foo_git_custody_request")
        request = await read_request(row["issue_id"], row["operation"])
        require(type(request) is ProtectedGitPublicationRequest
                and request.binding.issue_id == row["issue_id"] and request.operation == row["operation"],
                "foo_git_custody_owner_original")
        receipt = await transfer(request)
        require(type(receipt) is RepositoryMetadataReceipt and receipt.workspace == request.workspace,
                "foo_git_custody_owner_receipt")
        document = {**asdict(receipt), "workspace": str(receipt.workspace)}
        result = wire({"schema": SCHEMA, "request_sha256": sha256(raw).hexdigest(), "receipt": document})
        require(len(result) <= LIMIT, "foo_git_custody_reply_size")
        return result

    return receive
