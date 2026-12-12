"""Exact publication-release handoff to the separately enrolled checkout owner."""
import asyncio
from dataclasses import asdict
from hashlib import sha256
import os
import socket
import subprocess

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_checkout_export import FooCheckoutExport, MAX_BUNDLE_BYTES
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
                    and witness.verified_merge is not None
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


_RELEASE_SCHEMA = "uif.foo-normal-source-release-read/1"
_IDLE_SCHEMA = "uif.foo-retirement-idle/1"
_EXPORT_SCHEMA = "uif.foo-normal-source-checkout-export/1"


def _release_request(installation, release, completion, *, schema=_RELEASE_SCHEMA):
    return wire({"schema": schema, "installation_sha256": installation,
                 "release_sha256": release, "completion_sha256": pinned_sha(completion)})


def bind_foo_native_source_release_ingress(*, installation_sha256, release_sha256,
                                           observe_source_owner, observe_release, export_checkout=None):
    """Offer the checkout owner read-only proof of one retired publication."""
    installation, release = pinned_sha(installation_sha256), pinned_sha(release_sha256)
    require(callable(observe_source_owner) and callable(observe_release)
            and (export_checkout is None or callable(export_checkout)),
            "foo_normal_source_release_binding")

    def source_identity():
        try:
            return observe_source_owner()
        except subprocess.SubprocessError as error:
            raise Hold("foo_normal_source_release_identity_unavailable") from error

    def receive(peer, raw, record, prior):
        if type(record) is not dict or record.get("schema") not in (_RELEASE_SCHEMA, _EXPORT_SCHEMA, _IDLE_SCHEMA):
            return prior(peer, raw, record)
        selected = source_identity()
        require(type(selected) is ControlProcessIdentity, "foo_normal_source_release_owner")
        _peer_equals(peer, 0, selected.pid)
        if record["schema"] == _IDLE_SCHEMA:
            from .stokowski_foo_retirement_readback import idle_response
            response = idle_response(raw, record, installation=installation, release=release)
            require(source_identity() == selected, "foo_normal_source_release_owner_changed")
            peer.sendall(response)
            return True
        require(set(record) == {"schema", "installation_sha256", "release_sha256", "completion_sha256"},
                "foo_normal_source_release_request")
        key, schema = record["completion_sha256"], record["schema"]
        require(raw == _release_request(installation, release, key, schema=schema), "foo_normal_source_release_scope")
        observed = asyncio.run(observe_release(key))
        require(observed is None or type(observed) is ReleasedPublication
                and (observed.project, observed.repository, observed.completion_sha256) ==
                    ("UIF", "maldous/uif", key) and observed.verified_merge is not None
                    and pinned_sha(observed.release_sha256),
                "foo_normal_source_release_original")
        reply = {"schema": schema, "request_sha256": digest(record),
                 "witness": None if observed is None else asdict(observed)}
        bundle = None
        if schema == _EXPORT_SCHEMA:
            require(observed is not None and export_checkout is not None,
                    "foo_normal_source_checkout_unavailable")
            try:
                result = export_checkout(observed)
            except subprocess.SubprocessError as error:
                raise Hold("foo_normal_source_checkout_git") from error
            require(type(result) is FooCheckoutExport and type(result.bundle) is bytes
                    and 0 < len(result.bundle) <= MAX_BUNDLE_BYTES
                    and sha256(result.bundle).hexdigest() == result.bundle_sha256
                    and asyncio.run(observe_release(key)) == observed,
                    "foo_normal_source_checkout_changed")
            _checkout_source(result.source, observed.repository)
            bundle = result.bundle
            reply.update(source=asdict(result.source), bundle_sha256=result.bundle_sha256)
        require(source_identity() == selected, "foo_normal_source_release_owner_changed")
        if bundle is None:
            peer.sendall(wire(reply))
        else:
            peer.settimeout(5)
            peer.sendall(wire(reply) + b"\n" + bundle)
        return True

    return receive


def bind_foo_source_release_reader(*, endpoint, installation_sha256, release_sha256,
                                   observe_native, timeout=20):
    """Observe real released custody in Native; never invoke its release write path."""
    installation, release = pinned_sha(installation_sha256), pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid > 0 and callable(observe_native)
            and type(timeout) is int and 1 <= timeout <= 30, "foo_normal_source_release_reader")

    def exchange(key):
        require(os.geteuid() == 0, "foo_normal_source_release_reader_owner")
        raw = _release_request(installation, release, key)
        native = observe_native()
        require(type(native) is ControlProcessIdentity, "foo_normal_source_release_native")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(timeout)
            peer.connect(str(endpoint.path))
            _peer_equals(peer, endpoint.uid, native.pid)
            peer.sendall(raw)
            peer.shutdown(socket.SHUT_WR)
            response = _read_deadline(peer, timeout, limit=_LIMIT)
        reply = decode(response, limit=_LIMIT)
        require(type(reply) is dict and set(reply) == {"schema", "request_sha256", "witness"}
                and reply["schema"] == _RELEASE_SCHEMA and reply["request_sha256"] == digest(decode(raw))
                and response == wire(reply) and observe_native() == native,
                "foo_normal_source_release_reply")
        if reply["witness"] is None:
            return None
        observed = ReleasedPublication(**reply["witness"])
        require((observed.project, observed.repository, observed.completion_sha256) ==
                ("UIF", "maldous/uif", key) and observed.verified_merge is not None
                    and pinned_sha(observed.release_sha256),
                "foo_normal_source_release_original")
        return observed

    async def read(key):
        return await asyncio.to_thread(exchange, key)

    return read


def _checkout_source(source, repository):
    require(type(source) is SourcePin and
            (source.repository, source.branch, source.head) == (repository, "develop", source.base),
            "foo_normal_source_checkout_scope")


def bind_foo_source_checkout_reader(*, endpoint, installation_sha256, release_sha256,
                                     observe_native, timeout=45):
    """Fetch a bounded exact-original Git export from the enrolled Native process."""
    installation, release = pinned_sha(installation_sha256), pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid > 0 and callable(observe_native)
            and type(timeout) is int and 1 <= timeout <= 60, "foo_normal_source_checkout_reader")

    def exchange(witness):
        require(os.geteuid() == 0 and type(witness) is ReleasedPublication
                and (witness.project, witness.repository) == ("UIF", "maldous/uif")
                and witness.verified_merge is not None, "foo_normal_source_checkout_original")
        raw = _release_request(installation, release, witness.completion_sha256, schema=_EXPORT_SCHEMA)
        native = observe_native()
        require(type(native) is ControlProcessIdentity, "foo_normal_source_release_native")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(timeout)
            peer.connect(str(endpoint.path))
            _peer_equals(peer, endpoint.uid, native.pid)
            peer.sendall(raw)
            peer.shutdown(socket.SHUT_WR)
            response = _read_deadline(peer, timeout, limit=_LIMIT + 1 + MAX_BUNDLE_BYTES)
        header, separator, bundle = response.partition(b"\n")
        require(bool(separator) and 0 < len(bundle) <= MAX_BUNDLE_BYTES, "foo_normal_source_checkout_frame")
        row = decode(header, limit=_LIMIT)
        require(type(row) is dict and set(row) == {"schema", "request_sha256", "witness",
                "source", "bundle_sha256"} and row["schema"] == _EXPORT_SCHEMA
                and row["request_sha256"] == digest(decode(raw))
                and row["witness"] == asdict(witness) and header == wire(row)
                and sha256(bundle).hexdigest() == row["bundle_sha256"]
                and observe_native() == native, "foo_normal_source_checkout_reply")
        source = SourcePin(**row["source"])
        _checkout_source(source, witness.repository)
        return FooCheckoutExport(source, bundle, row["bundle_sha256"])

    async def read(witness):
        return await asyncio.to_thread(exchange, witness)

    return read
