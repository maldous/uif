"""Enrolled Control IPC: exact-original locator, never client-proposed rights."""
from dataclasses import asdict, fields
from hashlib import sha256
import os
from pathlib import Path
import socket
from .effect_authority import AuthorityIdentity, Completion, ReleaseReceipt, SourcePin, pinned_sha
from .handoff_store import decode, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_control_inputs import _scope
from .stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline, _uid
from .stokowski_cloudflare.remote_authority import NativeAssignment, _lease
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_control_normal_delivery import (NativeNormalDeliveryCandidate, NormalDeliveryContinuation,
    NormalDeliveryGrant, ReclaimedOrdinaryGrant)
from .shared_issue_coordinator import _fence
from .stokowski_native_git_publisher import validated_git_publication_binding
SCHEMA = "uif.normal-delivery-control-ipc/1"
LIMIT = 65536

def continuation_document(proof):
    require(type(proof) is NormalDeliveryContinuation and type(proof.grant) is NormalDeliveryGrant,
            "normal_delivery_transport_proof")
    return asdict(proof) | {"workspace": str(proof.workspace)}

def parse_continuation(document):
    require(type(document) is dict and set(document) == {f.name for f in fields(NormalDeliveryContinuation)},
            "normal_delivery_transport_shape")
    row = dict(document)
    assignment = dict(row["assignment"])
    if assignment["previous"] is not None:
        assignment["previous"] = _lease(assignment["previous"])
    assignment.update(scope=_scope(assignment["scope"]), source=SourcePin(**assignment["source"]),
                      attempts=tuple(assignment["attempts"]))
    row["assignment"] = NativeAssignment(**assignment)
    row["control_identity"] = AuthorityIdentity(**row["control_identity"])
    row["claim"] = NativeClaim(**{**row["claim"], "lease": _lease(row["claim"]["lease"])})
    row["workspace"] = Path(row["workspace"])
    row["workspace_directory"] = tuple(row["workspace_directory"])
    row["approved_paths"] = tuple(row["approved_paths"])
    row["stage_attempts"] = tuple(tuple(item) for item in row["stage_attempts"])
    candidate = dict(row["candidate"])
    candidate.update(binding=validated_git_publication_binding(candidate["binding"]),
                     workspace_directory=tuple(candidate["workspace_directory"]))
    row["candidate"] = NativeNormalDeliveryCandidate(**candidate)
    grant = dict(row["grant"])
    first = dict(grant["first"])
    first.update(scope=_scope(first["scope"]), source=SourcePin(**first["source"]))
    if grant.get("candidate") is not None:
        nested = dict(grant["candidate"])
        nested.update(binding=validated_git_publication_binding(nested["binding"]),
                      workspace_directory=tuple(nested["workspace_directory"]))
        grant["candidate"] = NativeNormalDeliveryCandidate(**nested)
    if grant.get("current") is not None:
        grant["current"] = _lease(grant["current"])
    if set(first) == {f.name for f in fields(FirstOrdinaryGrant)}:
        first = FirstOrdinaryGrant(**first)
        require(row["assignment"].previous is None, "normal_delivery_transport_predecessor")
    else:
        require(set(first) == {f.name for f in fields(ReclaimedOrdinaryGrant)},
                "normal_delivery_transport_grant_kind")
        first["previous"] = _lease(first["previous"])
        release = dict(first["previous_release"])
        completion = dict(release["completion"])
        completion["fence"] = _fence(completion["fence"])
        release["completion"] = Completion(**completion)
        first["previous_release"] = ReleaseReceipt(**release)
        first = ReclaimedOrdinaryGrant(**first)
        require(row["assignment"].previous == first.previous
                and row["assignment"].previous_completion_sha256
                == first.previous_release.completion.receipt_sha256
                and row["assignment"].expected_grant_sha256 is None,
                "normal_delivery_transport_predecessor")
    grant.update(first=first,
                 stage_attempts=tuple(tuple(item) for item in grant["stage_attempts"]))
    row["grant"] = NormalDeliveryGrant(**grant)
    proof = NormalDeliveryContinuation(**row)
    if type(first) is FirstOrdinaryGrant:
        require(proof.claim.lease.fence.generation == 1,
                "normal_delivery_transport_first_generation")
    else:
        require(proof.claim.lease.fence.generation == first.previous.fence.generation + 1
                and proof.claim.lease.fence.lease_id != first.previous.fence.lease_id,
                "normal_delivery_transport_reclaimed_generation")
    require(wire(continuation_document(proof)) == wire(document), "normal_delivery_transport_changed")
    return proof

def _request(release, hint, action):
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF"
            and action in ("advance", "read"), "normal_delivery_transport_locator")
    return wire({"schema": SCHEMA, "release_sha256": release, "action": action, "hint": asdict(hint)})

def bind_control_normal_delivery_ingress(*, control_uid, native_uid, release_sha256, advance, timeout=5):
    """Serve only on a caller-supplied enrolled Control endpoint. No installer."""
    release = pinned_sha(release_sha256)
    require(_uid(control_uid) != _uid(native_uid) and callable(advance)
            and callable(getattr(advance, "read_original", None)), "normal_delivery_transport_binding")
    def serve(connection):
        with connection:
            require(os.geteuid() == control_uid and connection.family == socket.AF_UNIX
                    and connection.type == socket.SOCK_STREAM, "normal_delivery_transport_role")
            _peer_equals(connection, native_uid)
            raw = _read_deadline(connection, timeout, limit=LIMIT)
            record = decode(raw, limit=LIMIT)
            require(type(record) is dict and set(record) == {"schema", "release_sha256", "action", "hint"},
                    "normal_delivery_transport_request")
            hint = OrdinaryAdmissionCandidate(**record["hint"])
            action = record["action"]
            require(raw == _request(release, hint, action), "normal_delivery_transport_request")
            proof = advance(hint) if action == "advance" else advance.read_original(hint)
            response = wire({"schema": SCHEMA, "request_sha256": sha256(raw).hexdigest(),
                             "proof": continuation_document(proof)})
            require(len(response) <= LIMIT, "normal_delivery_transport_size")
            connection.sendall(response)
    return serve

def bind_native_normal_delivery_client(*, endpoint, native_uid, release_sha256, timeout=5):
    """Advance explicitly, or read an existing original without issuance."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(native_uid),
            "normal_delivery_transport_binding")
    def request(hint, *, action="read"):
        require(os.geteuid() == native_uid, "normal_delivery_transport_role")
        sent = _request(release, hint, action)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            _peer_equals(connection, endpoint.uid)
            connection.sendall(sent)
            connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=LIMIT)
        record = decode(raw, limit=LIMIT)
        require(type(record) is dict and set(record) == {"schema", "request_sha256", "proof"}
                and record["schema"] == SCHEMA and record["request_sha256"] == sha256(sent).hexdigest(),
                "normal_delivery_transport_reply")
        proof = parse_continuation(record["proof"])
        require(proof.assignment.scope.key.issue_id == hint.issue_id
                and proof.assignment.scope_sha256 == hint.scope_sha256,
                "normal_delivery_transport_scope")
        return proof
    return request
