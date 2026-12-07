"""Verify the two enrolled Native listeners using a retained read-only original."""
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path

from ..effect_authority import pinned_sha
from ..handoff_store import decode, require, wire
from .ordinary_completion_recovery_transport import bind_native_completion_result_client
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_pool_review_transport import _review, bind_native_pool_review_client

NATIVE_HOME = Path("/run/uif-1348-7cf1f8ae/native")
LIMIT = 1 << 16


def observe_retained_native(raw, *, request_sha256, release_sha256, native_pid):
    """Run under enrolled guard UID, never prepare, claim, settle or replay.

    A canonical absent result proves the guard listener answered the exact
    request, not that any held result was delivered. The Pool preparation must
    match the protected retained original.
    """
    require(os.getuid() == os.geteuid() == 879 and type(native_pid) is int and native_pid > 0
            and type(raw) is bytes and 0 < len(raw) <= LIMIT
            and sha256(raw).hexdigest() == pinned_sha(request_sha256),
            "retained_native_observation_scope")
    value = decode(raw, limit=LIMIT)
    request = _review(value)
    require(raw == wire(asdict(request)), "retained_native_observation_original")
    read_result = bind_native_completion_result_client(
        endpoint=OwnerEndpoint(NATIVE_HOME / "guard-source.sock", 1000),
        owner_uid=879, release_sha256=release_sha256, expected_pid=native_pid)
    _, lookup, _ = bind_native_pool_review_client(
        endpoint=OwnerEndpoint(NATIVE_HOME / "review-pool.sock", 1000), controller_uid=879,
        native_uid=1000, release_sha256=release_sha256,
        profile_sha256=request.evaluator_profile_sha256, expected_pid=native_pid)
    result = read_result(request.signal)
    prepared = lookup(request)
    require(prepared is not None and prepared.evaluation == request,
            "retained_native_pool_preparation_unverified")
    return {"native_pid": native_pid, "guard_source": "result" if result is not None else "exact_absent",
            "review_pool": "exact_retained_preparation", "request_sha256": request_sha256}
