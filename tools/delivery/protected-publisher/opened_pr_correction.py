"""Fail-closed, readback-recoverable appends to an already-open pull request.

This is deliberately only an effect boundary.  It has no route discovery,
policy loading, forge client, or retry loop: its caller must supply an already
qualified immutable proof and an adapter which is authorized for this one CAS
append.  A lost response is retained by ``custody_receiver`` and is recovered
only by an exact destination observation.
"""
from dataclasses import dataclass
import hashlib
import json
import re

try:
    from custody_receiver import CustodyError, OPENED_PR_APPEND_OPERATION, operation_key
except ImportError:  # Allows the module to be loaded by path in isolated tests.
    from .custody_receiver import CustodyError, OPENED_PR_APPEND_OPERATION, operation_key


_SHA1 = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_TOKEN = re.compile(r"[A-Za-z0-9_.:@/-]{1,160}")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,159}")


@dataclass(frozen=True)
class OriginalPublication:
    repository: str
    issue_id: str
    publication_identity: str
    pr_node: str
    pr_number: str
    owner: str
    branch: str
    base: str
    base_branch: str
    original_head: str
    original_tree: str
    authority_sha256: str


@dataclass(frozen=True)
class CorrectionCandidate:
    stage_head: str
    corrected_tree: str
    receipt_sha256: str
    approval_sha256: str
    signer: str


@dataclass(frozen=True)
class OpenedPRCorrection:
    original: OriginalPublication
    candidate: CorrectionCandidate


def _require(value, matcher, name):
    if type(value) is not str or not matcher.fullmatch(value):
        raise ValueError("invalid " + name)


def _require_fields(value, expected, name):
    if not isinstance(value, dict) or not set(expected).issubset(value):
        raise CustodyError("invalid " + name + " readback")
    for key, wanted in expected.items():
        if type(value[key]) is not type(wanted) or value[key] != wanted:
            raise CustodyError("mismatched " + name + " " + key)


def validate(proof):
    if not isinstance(proof, OpenedPRCorrection):
        raise ValueError("opened pull request correction proof required")
    old, new = proof.original, proof.candidate
    _require(old.repository, _REPO, "repository")
    _require(old.issue_id, _UUID, "issue identifier")
    _require(old.publication_identity, _SHA256, "publication identity")
    _require(old.pr_node, _TOKEN, "pull request node")
    if type(old.pr_number) is not str or not re.fullmatch(r"[1-9][0-9]*", old.pr_number):
        raise ValueError("invalid pull request number")
    _require(old.owner, _TOKEN, "pull request owner")
    _require(old.branch, _BRANCH, "pull request branch")
    _require(old.base, _SHA1, "pull request base")
    _require(old.base_branch, _BRANCH, "pull request base branch")
    _require(old.original_head, _SHA1, "original pull request head")
    _require(old.original_tree, _SHA1, "original pull request tree")
    _require(old.authority_sha256, _SHA256, "authority digest")
    _require(new.stage_head, _SHA1, "correction stage head")
    _require(new.corrected_tree, _SHA1, "corrected tree")
    _require(new.receipt_sha256, _SHA256, "correction receipt digest")
    _require(new.approval_sha256, _SHA256, "approval digest")
    _require(new.signer, _TOKEN, "trusted signer")
    return proof


def correction_operation(proof):
    """The complete immutable identity for this one append effect."""
    validate(proof)
    old, new = proof.original, proof.candidate
    return (
        OPENED_PR_APPEND_OPERATION, old.repository, old.issue_id,
        old.publication_identity, old.pr_node, old.pr_number, old.owner,
        old.branch, old.base, old.base_branch, old.original_head, old.original_tree,
        new.corrected_tree,
        new.stage_head, new.receipt_sha256, new.approval_sha256, new.signer,
        old.authority_sha256,
    )


def correction_marker(proof):
    """A deterministic destination marker; it contains no attempt nonce."""
    encoded = operation_key(correction_operation(proof))
    return "uif-opened-pr-append-v1:" + hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _fresh_authority(proof, callback):
    if not callable(callback) or callback() != proof.original.authority_sha256:
        raise CustodyError("opened pull request correction authority is not current")


def _read_stage(proof, forge):
    value = forge.inspect_stage(proof.candidate)
    _require_fields(value, {
        "head": proof.candidate.stage_head,
        "tree": proof.candidate.corrected_tree,
        "receipt_sha256": proof.candidate.receipt_sha256,
        "approval_sha256": proof.candidate.approval_sha256,
        "signer": proof.candidate.signer,
    }, "correction stage")


def _read_publication(proof, forge, *, before_send):
    old, new = proof.original, proof.candidate
    value = forge.read_publication(old)
    common = {
        "repository": old.repository, "node": old.pr_node,
        "number": old.pr_number, "owner": old.owner, "branch": old.branch,
        "base": old.base, "base_branch": old.base_branch, "draft": False,
        "merged": False, "state": "open",
    }
    if before_send:
        common.update({"head": old.original_head, "tree": old.original_tree})
    else:
        common.update({
            "parent": old.original_head, "tree": new.corrected_tree,
            "marker": correction_marker(proof), "signer": new.signer,
        })
    _require_fields(value, common, "opened pull request")
    _require(value.get("base_tip"), _SHA1, "opened pull request base tip")
    if before_send and value["base_tip"] != old.base:
        raise CustodyError("opened pull request live base tip changed")
    if not before_send:
        _require(value.get("head"), _SHA1, "appended pull request head")
        if value["head"] == old.original_head:
            raise CustodyError("opened pull request append did not advance head")
        if type(value.get("signature_verified")) is not bool or value["signature_verified"] is not True:
            raise CustodyError("opened pull request append signature is not verified")


def _conflicts_with(proof, other):
    """Return whether a pending recognized original can collide with this one.

    Distinct Linear UUIDs are disjoint.  GitHub effects carry no universally
    comparable issue UUID, so a same-repository GitHub operation remains
    conservatively conflicting unless it is demonstrably unrelated by repo.
    Unknown/malformed identities also block rather than widening egress.
    """
    if not isinstance(other, tuple) or not all(type(item) is str for item in other):
        return True
    old = proof.original
    if len(other) >= 1 and other[0] == OPENED_PR_APPEND_OPERATION:
        if len(other) != 18:
            return True
        repo, issue, identity, node, number, branch = other[1], other[2], other[3], other[4], other[5], other[7]
        if issue == old.issue_id:
            return True
        if repo != old.repository:
            return False
        # A collision on any immutable PR coordinate is enough.  Requiring all
        # coordinates to match would allow an altered digest or branch to append
        # to the same PR while its prior effect remains uncertain.
        return any((identity == old.publication_identity, node == old.pr_node,
                    number == old.pr_number, branch == old.branch))
    if len(other) >= 1 and other[0] == "linear-publication":
        return len(other) != 8 or other[1] == old.issue_id
    if len(other) >= 2 and other[0] == "github":
        if other[1] != old.repository:
            return False
        # Only an ordinary create-ref has a proven, disjoint branch-only
        # effect. Unknown verbs may change the incumbent head or base.
        if (len(other) == 8 and _TOKEN.fullmatch(other[2]) and _SHA1.fullmatch(other[3])
                and _BRANCH.fullmatch(other[4]) and other[5] == "create-ref"
                and other[6] == "refs/heads/" + other[4] and _SHA1.fullmatch(other[7])):
            return (other[2] == old.publication_identity
                    or other[4] in (old.branch, old.base_branch))
        # A same-repository unknown github shape remains ambiguous.
        return True
    return True


def append_once(proof, *, receiver, forge, fresh_authority):
    """Append exactly once, or settle a prior uncertain append by readback.

    ``forge`` is intentionally a narrow adapter with only ``inspect_stage``,
    ``read_publication`` and ``append_expected_head``.  The latter must be an
    expected-head CAS and must not create, merge, wake, or force a PR.
    ``read_publication`` supplies the observed PR base and independently reads
    ``base_tip`` from the current target branch ref before authorizing an append.
    """
    validate(proof)
    if receiver is None or forge is None:
        raise ValueError("receiver and authorized forge adapter required")
    operation = correction_operation(proof)
    marker = correction_marker(proof)
    _fresh_authority(proof, fresh_authority)

    def authorize():
        _fresh_authority(proof, fresh_authority)

    def before_send():
        # The receiver invokes this under its custody lock only for an unsent
        # intent, immediately before persisting sending.  It cannot stale a
        # retained matching original into an old-head refusal.
        _fresh_authority(proof, fresh_authority)
        _read_stage(proof, forge)
        _read_publication(proof, forge, before_send=True)

    def send():
        forge.append_expected_head(
            proof.original, proof.candidate, expected_head=proof.original.original_head,
            marker=marker,
        )

    def verify(key):
        if key != operation:
            return None
        _fresh_authority(proof, fresh_authority)
        _read_publication(proof, forge, before_send=False)
        return (operation, "observed")

    # ``conflicts_with`` is provided by the custody receiver specifically so
    # another original cannot enter sending between conflict inspection and CAS.
    receiver.perform(operation, send, verify=verify, authorize=authorize,
                     before_send=before_send,
                     conflicts_with=lambda other: _conflicts_with(proof, other))
    # A previously settled receipt is not re-observed by Receiver.perform;
    # require current destination proof before reporting success in every case.
    verify(operation)
    return {"operation": operation, "marker": marker, "phase": receiver.inspect(operation)}
