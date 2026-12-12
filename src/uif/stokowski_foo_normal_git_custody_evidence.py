"""Read-only custody evidence over the enrolled Native workspace socket."""
import asyncio
from hashlib import sha256
import os
import socket
import struct

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _read_deadline
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_normal_git_custody_ingress import custody_locator
from .stokowski_normal_delivery_transport import continuation_document, parse_continuation

SCHEMA = "uif.foo-normal-git-custody-evidence/1"
LIMIT = 65536


def _request(release, issue, operation):
    selected = decode(custody_locator(release_sha256=release, issue_id=issue, operation=operation), limit=4096)
    return wire({**selected, "schema": SCHEMA})


def _reply(request, proof, *, operation, record_sha256, author_original_sha256, writer_proof=None):
    from .stokowski_foo_normal_git_custody import writer_proof_pin
    row = {"schema": SCHEMA, "request_sha256": sha256(request).hexdigest(),
           "continuation": continuation_document(proof), "operation": operation,
           "record_sha256": pinned_sha(record_sha256),
           "author_original_sha256": pinned_sha(author_original_sha256)}
    if writer_proof is not None:
        row["writer_proof"] = writer_proof_pin(writer_proof)
    return wire(row)


def _credentials(socket_):
    pid, uid, _ = struct.unpack("iII", socket_.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                        struct.calcsize("iII")))
    return pid, uid


def bind_native_custody_evidence(*, native_uid, release_sha256, observe_root_process, observe, prior):
    """Only the selected root custody process can read the approved operation."""
    release = pinned_sha(release_sha256)
    require(type(native_uid) is int and native_uid > 0
            and all(callable(port) for port in (observe_root_process, observe, prior)),
            "foo_git_custody_evidence_binding")

    def receive(peer, raw, record):
        if type(record) is not dict or record.get("schema") != SCHEMA:
            return prior(peer, raw, record)
        require(os.geteuid() == native_uid and peer.family == socket.AF_UNIX
                and peer.type == socket.SOCK_STREAM, "foo_git_custody_evidence_receiver")
        selected = observe_root_process()
        require(type(selected) is ControlProcessIdentity and _credentials(peer) == (selected.pid, 0),
                "foo_git_custody_evidence_peer")
        require(set(record) == {"schema", "release_sha256", "issue_id", "operation"}
                and raw == _request(release, record["issue_id"], record["operation"]),
                "foo_git_custody_evidence_request")
        observed = observe(record["issue_id"], record["operation"])
        proof, operation, record_pin, author_pin = observed[:4]
        require(proof.assignment.scope.key.issue_id == record["issue_id"]
                and proof.claim.attempt_id == dict(proof.stage_attempts)["publish"]
                and operation == record["operation"] and observe_root_process() == selected,
                "foo_git_custody_evidence_original")
        reply = _reply(raw, proof, operation=operation, record_sha256=record_pin,
                       author_original_sha256=author_pin, writer_proof=observed[4] if len(observed) == 5 else None)
        require(len(reply) <= LIMIT, "foo_git_custody_evidence_size")
        peer.sendall(reply)
        return True

    return receive


def bind_root_custody_evidence_reader(*, endpoint, release_sha256, observe_native_process):
    """Read only from the pinned current Native owner, with no fallback reader."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid > 0 and callable(observe_native_process),
            "foo_git_custody_evidence_client")

    def exchange(raw):
        require(os.geteuid() == 0, "foo_git_custody_evidence_root")
        selected = observe_native_process()
        require(type(selected) is ControlProcessIdentity, "foo_git_custody_evidence_native")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(25)
            peer.connect(str(endpoint.path))
            require(_credentials(peer) == (selected.pid, endpoint.uid), "foo_git_custody_evidence_native")
            peer.sendall(raw)
            peer.shutdown(socket.SHUT_WR)
            result = _read_deadline(peer, 25, limit=LIMIT)
        require(observe_native_process() == selected, "foo_git_custody_evidence_native_changed")
        return result

    async def read(issue_id, operation):
        raw = _request(release, issue_id, operation)
        response = await asyncio.to_thread(exchange, raw)
        row = decode(response, limit=LIMIT)
        names = {"schema", "request_sha256", "continuation", "operation", "record_sha256", "author_original_sha256"}
        require(type(row) is dict and set(row) in (names, names | {"writer_proof"}),
                "foo_git_custody_evidence_response")
        proof = parse_continuation(row["continuation"])
        require(proof.assignment.scope.key.issue_id == issue_id and row["operation"] == operation
                and proof.claim.attempt_id == dict(proof.stage_attempts)["publish"]
                and response == _reply(raw, proof, operation=operation,
                    record_sha256=row["record_sha256"], author_original_sha256=row["author_original_sha256"],
                    writer_proof=row.get("writer_proof")),
                "foo_git_custody_evidence_original")
        result = (proof, operation, row["record_sha256"], row["author_original_sha256"])
        return (*result, row["writer_proof"]) if "writer_proof" in row else result

    return read


def bind_native_publication_custody_observer(*, composition, publication, owner_for,
                                            read_author_original, timeout=20):
    """Project the existing approved Git intent and retained Author original."""
    from dataclasses import asdict, replace
    import json
    from .stokowski_native_git_publisher import ProtectedGitPublicationRequest
    from .stokowski_normal_delivery_native import current_verified_delivery

    require(callable(owner_for) and callable(read_author_original)
            and type(timeout) is int and 1 <= timeout <= 24,
            "foo_git_custody_observer_binding")

    async def capture(issue_id, operation):
        pair = await asyncio.to_thread(current_verified_delivery, composition, issue_id)
        require(pair is not None, "foo_git_custody_observer_original")
        proof, claim = pair
        proof = replace(proof, claim=claim)
        binding = proof.candidate.binding
        require(claim.attempt_id == dict(proof.stage_attempts)["publish"]
                and binding.issue_id == issue_id, "foo_git_custody_observer_publish")
        owner, loop = owner_for(issue_id)
        require(owner.project_name == "UIF" and asyncio.get_running_loop() is loop,
                "foo_git_custody_observer_owner")
        issue = await owner._ensure_linear_client().fetch_issue(issue_id, owner.cfg.tracker.project_slug)
        require(issue is not None and issue.id == issue_id and issue.identifier == binding.issue
                and publication.scope(issue) == binding.scope_sha256, "foo_git_custody_observer_scope")
        stage = owner._states_for(issue).get("publish")
        require(stage is not None and type(stage.publication) is dict
                and stage.publication.get("role") == "publish", "foo_git_custody_observer_publish")
        authority = owner._delivery_authority(stage.publication)
        record = await asyncio.to_thread(publication.accepted, proof.workspace, issue, binding.run, authority)
        require(type(record) is dict and set(record) == {"binding", "accepted_review", "publication_intent"}
                and record["binding"] == asdict(binding)
                and record["publication_intent"] == {"binding": asdict(binding), "operation": operation},
                "foo_git_custody_observer_intent")
        comments = await owner._publication_comments(issue_id)
        require(publication.tracked_acceptance(record, comments) is True
                and publication.tracked_intent(record, comments) == record["publication_intent"],
                "foo_git_custody_observer_review")
        record_pin = sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

        async def assert_current():
            require(owner_for(issue_id) == (owner, loop)
                    and await asyncio.to_thread(current_verified_delivery, composition, issue_id) == pair
                    and await asyncio.to_thread(publication.accepted, proof.workspace, issue, binding.run, authority)
                    == record, "foo_git_custody_observer_changed")

        observation = digest({"control_receipt": proof.receipt_sha256,
                              "operation": operation, "record_sha256": record_pin})
        request = ProtectedGitPublicationRequest(proof.workspace, binding, operation,
                                                 record_pin, observation, assert_current)
        retained = await read_author_original(request)
        from .stokowski_foo_normal_git_custody import writer_proof_pin
        if type(retained) is tuple:
            author_pin, writer = pinned_sha(retained[0]), writer_proof_pin(retained[1])
        else:
            author_pin, writer = pinned_sha(retained), None
        await assert_current()
        return (proof, operation, record_pin, author_pin, writer) if writer is not None else (
            proof, operation, record_pin, author_pin)

    def observe(issue_id, operation):
        _, loop = owner_for(issue_id)
        require(loop.is_running() and not loop.is_closed(), "foo_git_custody_observer_owner")
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        require(running is not loop, "foo_git_custody_observer_listener_loop")
        future = asyncio.run_coroutine_threadsafe(capture(issue_id, operation), loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            future.cancel()
            raise

    return observe
