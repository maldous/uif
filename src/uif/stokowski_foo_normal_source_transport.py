"""Exact publication-release handoff to the separately enrolled checkout owner."""
import asyncio
from dataclasses import asdict
import os
import socket

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_refill import RefillSourceReceipt, ReleasedPublication

_SCHEMA = "uif.foo-normal-source-refresh/1"
_LIMIT = 4096


def _request(installation, release, kind, key):
    require(kind in {"refresh", "observe"}, "foo_normal_source_action")
    return wire({"schema": _SCHEMA, "installation_sha256": installation,
                 "release_sha256": release, "kind": kind, "key": pinned_sha(key)})


def _receipt(row, operation, repository):
    if row is None:
        return None
    require(type(row) is dict and set(row) == {"operation", "source", "release_sha256"}
            and row["operation"] == operation, "foo_normal_source_receipt")
    source = SourcePin(**row["source"])
    require((source.repository, source.branch, source.head) == (repository, "develop", source.base),
            "foo_normal_source_source")
    return RefillSourceReceipt(operation, source, pinned_sha(row["release_sha256"]))


def bind_foo_normal_source_owner(*, installation_sha256, release_sha256, repository,
        native_uid, observe_native, observe_release, refresh_source, observe_refresh):
    """Observe the exact authority release independently before requesting refresh."""
    installation, release = pinned_sha(installation_sha256), pinned_sha(release_sha256)
    require(type(native_uid) is int and native_uid > 0
            and all(callable(port) for port in (observe_native, observe_release, refresh_source, observe_refresh)),
            "foo_normal_source_owner_binding")

    async def receive(peer, raw):
        native = observe_native()
        require(type(native) is ControlProcessIdentity, "foo_normal_source_native")
        _peer_equals(peer, native_uid, native.pid)
        row = decode(raw, limit=_LIMIT)
        require(type(row) is dict and set(row) == {"schema", "installation_sha256",
                "release_sha256", "kind", "key"}
                and raw == _request(installation, release, row["kind"], row["key"]),
                "foo_normal_source_scope")
        kind, key = row["kind"], row["key"]
        if kind == "refresh":
            witness = await observe_release(key)
            require(type(witness) is ReleasedPublication
                    and (witness.project, witness.repository, witness.completion_sha256) ==
                        ("UIF", repository, key)
                    and pinned_sha(witness.release_sha256) and observe_native() == native,
                    "foo_normal_source_release")
            # This owner journals the refresh and reconciles the exact original.
            # A client never supplies a checkout, policy, repository or path.
            await refresh_source(witness)
            operation = witness.operation
            require(await observe_release(key) == witness, "foo_normal_source_release_changed")
        else:
            operation = key
        result = await observe_refresh(operation)
        receipt = None if result is None else asdict(result)
        _receipt(receipt, operation, repository)
        require(observe_native() == native, "foo_normal_source_native_changed")
        return wire({"schema": _SCHEMA, "request_sha256": digest(row),
                     "operation": operation, "receipt": receipt})

    return receive


def bind_foo_normal_source_client(*, endpoint, installation_sha256, release_sha256,
                                 repository, native_uid, observe_owner, timeout=15):
    """Return read/refresh callbacks; do not retry effects after a lost reply."""
    installation, release = pinned_sha(installation_sha256), pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and type(native_uid) is int and native_uid > 0
            and native_uid != endpoint.uid and callable(observe_owner)
            and type(timeout) is int and 1 <= timeout <= 60, "foo_normal_source_client")

    def exchange(kind, key, operation):
        require(os.geteuid() == native_uid, "foo_normal_source_client_uid")
        raw = _request(installation, release, kind, key)
        owner = observe_owner()
        require(type(owner) is ControlProcessIdentity, "foo_normal_source_owner_process")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(timeout)
            peer.connect(str(endpoint.path))
            _peer_equals(peer, endpoint.uid, owner.pid)
            peer.sendall(raw)
            peer.shutdown(socket.SHUT_WR)
            response = _read_deadline(peer, timeout, limit=_LIMIT)
        row = decode(response, limit=_LIMIT)
        require(type(row) is dict and set(row) == {"schema", "request_sha256", "operation", "receipt"}
                and row["schema"] == _SCHEMA and row["operation"] == operation
                and row["request_sha256"] == digest(decode(raw)) and response == wire(row)
                and observe_owner() == owner, "foo_normal_source_owner_reply")
        return _receipt(row["receipt"], operation, repository)

    async def observe(operation):
        return await asyncio.to_thread(exchange, "observe", operation, operation)

    async def refresh(witness):
        require(type(witness) is ReleasedPublication and witness.project == "UIF"
                and witness.repository == repository, "foo_normal_source_client_release")
        return await asyncio.to_thread(exchange, "refresh", witness.completion_sha256, witness.operation)

    return observe, refresh
