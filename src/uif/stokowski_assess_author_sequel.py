"""Read-only lineage for a deliberately authorized writable step after Assess-only.

A sealed assessment result and genuine release are evidence, not permission.
Only the enrolled writable admission reader and independent exact Control
decision may select a fresh Author original. No operation is dispatched here.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256

from .effect_authority import (
    ClaimFence, Completion, ReleaseReceipt, ReleaseRequest, Scope, SourcePin,
    pinned_sha, transition_request_sha256,
)
from .handoff_store import decode, digest, require, wire
from .native_model_adapter import Unavailable
from .quota_handoff import LinearKey, token
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission


_MAX_ORIGINAL = 512 * 1024
_MAX_RESULT = 256 * 1024


@dataclass(frozen=True)
class ApprovedAssessAuthorSequel:
    """Exact independent Control decision; caller does not provide model text."""

    author: WritableNativeAuthorAdmission
    retained_assess_sha256: str
    release_request_sha256: str


def _completion(raw, approved, admission):
    require(type(raw) is bytes and 0 < len(raw) <= _MAX_ORIGINAL
            and sha256(raw).hexdigest() == approved.retained_assess_sha256,
            "assess_author_retained_original")
    document = decode(raw, limit=_MAX_ORIGINAL)
    require(type(document) is dict and set(document) == {
        'schema', 'control_request', 'intent', 'provider_receipt', 'result_text',
    } and document['schema'] == 'uif.assess-only-result/1' and wire(document) == raw,
            "assess_author_retained_schema")
    request, intent = document["control_request"], document["intent"]
    provider, text = document["provider_receipt"], document["result_text"]
    require(type(request) is dict and set(request) == {
        'request_id', 'fence', 'attempt_id', 'claim_request_id', 'grant_sha256',
        'run', 'intent_sha256', 'result_sha256',
    } and type(request["run"]) is int and request["run"] > 0,
            "assess_author_attestation")
    token(request["attempt_id"])
    pinned_sha(request["claim_request_id"])
    pinned_sha(request["grant_sha256"])
    unsigned = {key: value for key, value in request.items() if key != 'request_id'}
    require(request["request_id"] == digest({'schema': 'uif.assess-only-attestation/1', **unsigned}),
            "assess_author_attestation_changed")
    old = request["fence"]
    old_scope = old["scope"]
    fence = ClaimFence(**{**old,
        "scope": Scope(old_scope["repository_id"], LinearKey(**old_scope["key"])),
        "source": SourcePin(**old["source"]),
    })
    assignment = admission.assignment
    require(asdict(fence) == old and fence.scope == assignment.scope and fence.source == assignment.source
            and request["attempt_id"] not in assignment.attempts
            and request["grant_sha256"] != assignment.expected_grant_sha256,
            "assess_author_scope_source_or_attempt_changed")
    payload = text.encode("utf-8") if type(text) is str else b""
    require(0 < len(payload) <= _MAX_RESULT and type(intent) is dict and intent.get("role") == "assess"
            and type(provider) is dict and type(provider.get("session_id")) is str
            and bool(provider["session_id"]) and provider == dict(intent, session_id=provider["session_id"])
            and request["intent_sha256"] == digest(intent)
            and request["result_sha256"] == sha256(payload).hexdigest(),
            "assess_author_result_changed")
    route = intent.get("selected_route")
    require(type(route) is dict
            and (route.get("workspace_id"), route.get("project_id"), route.get("repository"), route.get("roles"))
            == (fence.scope.key.workspace_id, fence.scope.key.project_id, fence.source.repository, ["assess"]),
            "assess_author_result_route")
    fact = {'schema': 'uif.assess-only-no-write-completion/1',
            **{key: request[key] for key in ('fence', 'attempt_id', 'run', 'intent_sha256', 'result_sha256')},
            'report': {'kind': 'suppressed'}}
    return Completion(fence, True, digest(fact))


def bind_assess_author_sequel(*, read_admission, read_control_decision, read_retained_original,
                              historical_release_request, observe_original_release):
    """Compose the normal preclaim callback for an explicitly selected sequel.

    read_control_decision(project, issue, scope) reads the installed independent
    approval. read_retained_original(approval) reads bounded exact original
    bytes through enrolled custody. historical_release_request(completion) is
    the original Native authority's read-only deterministic request constructor.
    observe_original_release(request) must be its authenticated historical
    lookup, never a release mutation. No default authorities are inferred.
    """
    if not all(callable(port) for port in (read_admission, read_control_decision,
                                           read_retained_original, historical_release_request,
                                           observe_original_release)):
        raise ValueError("Expected enrolled Assess and Author evidence readers")

    def read(project, issue_id, scope_sha256):
        try:
            if project != "UIF":
                return None
            admission = read_admission(project, issue_id, scope_sha256)
            if type(admission) is not WritableNativeAuthorAdmission:
                return None
            approved = read_control_decision(project, issue_id, scope_sha256)
            require(type(approved) is ApprovedAssessAuthorSequel and approved.author == admission
                    and admission.project == project and admission.assignment.scope.key.issue_id == issue_id
                    and admission.assignment.scope_sha256 == scope_sha256,
                    "assess_author_explicit_approval_absent")
            pinned_sha(approved.retained_assess_sha256)
            pinned_sha(approved.release_request_sha256)
            completion = _completion(read_retained_original(approved), approved, admission)
            original = historical_release_request(completion)
            require(type(original) is ReleaseRequest and original.completion == completion
                    and transition_request_sha256(original) == approved.release_request_sha256,
                    "assess_author_release_original")
            receipt = observe_original_release(original)
            require(type(receipt) is ReleaseReceipt and receipt.request_kind == original.kind
                    and receipt.request_id == original.request_id
                    and receipt.request_sha256 == approved.release_request_sha256
                    and receipt.completion == completion,
                    "assess_author_release_unobserved")
            require(read_control_decision(project, issue_id, scope_sha256) == approved
                    and read_admission(project, issue_id, scope_sha256) == admission,
                    "assess_author_sequel_changed")
            return admission
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, Unavailable):
            return None

    return read
