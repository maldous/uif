"""Claim wire adapter for an enrolled Morgan caller and its existing journal."""

from dataclasses import asdict

from .effect_authority import ClaimRequest, LeaseReceipt, _lease_reply
from .handoff_store import Hold, require, wire
from .quota_handoff import token
from .shared_issue_coordinator import _lease


def reconcile_claim(request, attempt_id, *, reserve_original, exchange):
    """Submit at most once, then observe the exact original.

    The admitted caller supplies its bound claim and granted attempt.
    reserve_original(request_id, bytes) must atomically persist the bytes
    before returning True to the sole creator. It returns False only for
    an identical retained record and refuses divergent reuse. Its keyspace
    must be the caller's existing durable originals, shared by its runners.

    exchange(path, bytes) uses the caller's enrolled Morgan transport and
    returns decoded JSON. It returns None only for original_claim_not_found
    on observe and raises OSError for an uncertain transport outcome. A
    historical receipt does not authorize effects under its lease.
    """
    require(type(request) is ClaimRequest, "morgan_claim_request")
    token(attempt_id)
    original = dict(asdict(request), attempt_id=attempt_id)
    # Retain the local authority binding. The server derives it from Access.
    body = wire({key: value for key, value in original.items() if key != "authority"})
    first = reserve_original(request.request_id, wire(original))
    require(type(first) is bool, "morgan_claim_original_unverified")
    if first:
        try:
            return _receipt(request, exchange("/v1/claim", body))
        except OSError:
            pass

    try:
        observed = exchange("/v1/claim/observe", body)
    except OSError:
        raise Hold("morgan_claim_outcome_unknown") from None
    require(observed is not None, "morgan_claim_outcome_unknown")
    return _receipt(request, observed)


def _receipt(request, response):
    require(type(response) is dict and response.keys() == {
        "request_kind", "request_id", "request_sha256", "lease",
    }, "morgan_claim_receipt_invalid")
    try:
        lease = _lease(response["lease"])
        require(asdict(lease) == response["lease"], "morgan_claim_receipt_invalid")
        receipt = LeaseReceipt(response["request_kind"], response["request_id"],
                               response["request_sha256"], lease)
    except (KeyError, TypeError, ValueError):
        raise Hold("morgan_claim_receipt_invalid") from None
    return _lease_reply(request, receipt)
