"""Fail-closed, readback-recoverable appends to an already-open pull request.

This is deliberately only an effect boundary.  It has no route discovery,
policy loading, forge client, or retry loop: its caller must supply an already
qualified immutable proof and an adapter which is authorized for this one CAS
append.  A lost response is retained by ``custody_receiver`` and is recovered
only by an exact destination observation.
"""
from dataclasses import dataclass
import base64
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
_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9]*-[1-9][0-9]*")
_NATIVE_RUN = re.compile(r"run-[a-f0-9]+")
_MAX_REVIEW_FEEDBACK = 64 * 1024
_MAX_BLOCK_ENCODED = 128 * 1024
_MAX_CORRECTION_RECORD = 16 * 1024
_CORRECTION_APPROVAL_PHASE = "opened-pr-correction-approved"
_GIT_URL = re.compile(r"https://github[.]com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+[.]git")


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


_CORRECTION_APPROVAL_FIELDS = {
    "version", "phase", "issue_id", "identifier", "route_key", "repository", "branch",
    "base", "head", "tree", "ref", "original_run_id", "original_head", "original_tree",
    "source_authority_sha256", "correction_run_id", "stage_intent_sha256",
    "review_block_sha256", "reviewer_run_id", "reviewer_stage", "reviewer_profile",
    "reviewer_session", "approval_sha256",
}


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


def _validate_original(old):
    if not isinstance(old, OriginalPublication):
        raise ValueError("opened pull request original required")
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
    return old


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
    original = proof.original if isinstance(proof, OpenedPRCorrection) else proof
    if not isinstance(original, OriginalPublication):
        raise ValueError("opened pull request original required")
    if not callable(callback) or callback() != original.authority_sha256:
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


def _verify_original_publication_observation(old, value):
    """Validate one normalized, read-only observation of the original PR."""
    common = {
        "repository": old.repository, "node": old.pr_node,
        "number": old.pr_number, "owner": old.owner, "branch": old.branch,
        "base": old.base, "base_branch": old.base_branch, "draft": False,
        "merged": False, "state": "open",
    }
    common.update({"head": old.original_head, "tree": old.original_tree})
    _require_fields(value, common, "opened pull request")
    _require(value.get("base_tip"), _SHA1, "opened pull request base tip")
    if value["base_tip"] != old.base:
        raise CustodyError("opened pull request live base tip changed")


def _read_original_publication(old, forge):
    """Read the immutable open PR coordinates before any correction exists."""
    _verify_original_publication_observation(old, forge.read_publication(old))


def observe_original_publication(original, *, api, repository, repository_id):
    """Read one open GitHub pull request into the protected forge shape.

    This is deliberately an observation-only adapter for the initial native
    correction reservation.  It has neither an expected-head append method
    nor a correction-tree payload builder, so it cannot become a sender by
    being passed to a generic publisher call site.  The separately enrolled
    publisher signing policy remains the source of any signer identity.
    """
    _validate_original(original)
    _require(repository, _REPO, "configured repository")
    if (repository != original.repository or not callable(api)
            or type(repository_id) is not int or isinstance(repository_id, bool) or repository_id <= 0):
        raise ValueError("configured repository transport required")

    def read(path):
        # The configured transport has the same bounded read form as the
        # protected publisher API. Do not retry after an adapter TypeError:
        # a second invocation would make the observation ambiguous.
        value = api(path, timeout=4)
        if type(value) is not dict:
            raise CustodyError("opened pull request forge readback differs")
        return value

    pr = read("repos/" + repository + "/pulls/" + original.pr_number)
    head = pr.get("head")
    base = pr.get("base")
    user = pr.get("user")
    if not all(type(value) is dict for value in (head, base, user)):
        raise CustodyError("opened pull request forge readback differs")
    head_repo = head.get("repo")
    base_repo = base.get("repo")
    if not all(type(value) is dict for value in (head_repo, base_repo)):
        raise CustodyError("opened pull request forge readback differs")
    head_sha = head.get("sha")
    if type(head_sha) is not str or not _SHA1.fullmatch(head_sha):
        raise CustodyError("opened pull request forge head differs")
    commit = read("repos/" + repository + "/git/commits/" + head_sha)
    tree = commit.get("tree")
    ref = read("repos/" + repository + "/git/ref/heads/" + original.base_branch)
    head_ref = read("repos/" + repository + "/git/ref/heads/" + original.branch)
    obj = ref.get("object")
    head_obj = head_ref.get("object")
    if type(tree) is not dict or type(obj) is not dict or type(head_obj) is not dict:
        raise CustodyError("opened pull request forge readback differs")
    owner = user.get("id")
    number = pr.get("number")
    if (type(owner) is bool or not isinstance(owner, (str, int))
            or type(number) is bool or not isinstance(number, (str, int))):
        raise CustodyError("opened pull request forge coordinates differ")
    if (not all(repo.get("full_name") == repository and repo.get("id") == repository_id
                for repo in (head_repo, base_repo))
            or commit.get("sha") != head_sha
            or ref.get("ref") != "refs/heads/" + original.base_branch
            or head_ref.get("ref") != "refs/heads/" + original.branch
            or obj.get("type") != "commit" or head_obj.get("type") != "commit"
            or head_obj.get("sha") != head_sha
            or pr.get("draft") is not False or "merged_at" not in pr or pr.get("merged_at") is not None
            or pr.get("state") != "open"):
        raise CustodyError("opened pull request forge coordinates differ")
    observed = {
        "repository": repository,
        "node": pr.get("node_id"),
        "number": str(number),
        "owner": str(owner),
        "branch": head.get("ref"),
        "base": base.get("sha"),
        "base_branch": base.get("ref"),
        "base_tip": obj.get("sha"),
        "head": head_sha,
        "tree": tree.get("sha"),
        "draft": pr.get("draft"),
        "merged": pr.get("merged_at") is not None,
        "state": pr.get("state"),
    }
    _verify_original_publication_observation(original, observed)
    return observed


def _read_publication(proof, forge, *, before_send):
    old, new = proof.original, proof.candidate
    if before_send:
        _read_original_publication(old, forge)
        return
    value = forge.read_publication(old)
    common = {
        "repository": old.repository, "node": old.pr_node,
        "number": old.pr_number, "owner": old.owner, "branch": old.branch,
        "base": old.base, "base_branch": old.base_branch, "draft": False,
        "merged": False, "state": "open", "parent": old.original_head,
        "tree": new.corrected_tree, "marker": correction_marker(proof),
        "signer": new.signer,
    }
    _require_fields(value, common, "opened pull request")
    _require(value.get("base_tip"), _SHA1, "opened pull request base tip")
    _require(value.get("head"), _SHA1, "appended pull request head")
    if value["head"] == old.original_head:
        raise CustodyError("opened pull request append did not advance head")
    if type(value.get("signature_verified")) is not bool or value["signature_verified"] is not True:
        raise CustodyError("opened pull request append signature is not verified")


def _publication_conflicts(original, other):
    """Whether a retained sending effect conflicts with this original.

    This is the same conservative coordinate rule used by ``append_once``;
    a preflight has no candidate yet, so it intentionally reasons only about
    the immutable original publication identity.
    """
    if not isinstance(other, tuple) or not all(type(item) is str for item in other):
        return True
    if len(other) >= 1 and other[0] == OPENED_PR_APPEND_OPERATION:
        if len(other) != 18:
            return True
        repo, issue, identity, node, number, branch = other[1], other[2], other[3], other[4], other[5], other[7]
        if issue == original.issue_id:
            return True
        if repo != original.repository:
            return False
        return any((identity == original.publication_identity, node == original.pr_node,
                    number == original.pr_number, branch == original.branch))
    if len(other) >= 1 and other[0] == "linear-publication":
        return len(other) != 8 or other[1] == original.issue_id
    if len(other) >= 2 and other[0] == "github":
        if other[1] != original.repository:
            return False
        if (len(other) == 8 and _TOKEN.fullmatch(other[2]) and _SHA1.fullmatch(other[3])
                and _BRANCH.fullmatch(other[4]) and other[5] == "create-ref"
                and other[6] == "refs/heads/" + other[4] and _SHA1.fullmatch(other[7])):
            return (other[2] == original.publication_identity
                    or other[4] in (original.branch, original.base_branch))
        return True
    return True


def _conflicts_with(proof, other):
    """Use the preflight collision rule for the append's same original."""
    return _publication_conflicts(proof.original, other)


def _strict_review_feedback(raw):
    if type(raw) is not bytes or not raw or len(raw) > _MAX_REVIEW_FEEDBACK or b"\0" in raw:
        raise CustodyError("native review feedback differs")
    try:
        text = raw.decode("utf-8")
        def no_duplicates(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError("duplicate key")
                value[key] = item
            return value
        verdict = json.loads(
            text, object_pairs_hook=no_duplicates,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("non-finite constant")),
        )
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
        raise CustodyError("native review feedback differs") from error
    if (type(verdict) is not dict or "verdict" not in verdict or "reasons" not in verdict
            or verdict["verdict"] != "block" or type(verdict["reasons"]) is not list
            or not verdict["reasons"]
            or any(type(reason) is not str or not reason.strip() for reason in verdict["reasons"])):
        raise CustodyError("native review feedback is not a blocked structured verdict")
    return verdict


def _validate_blocked_review(original, block, feedback):
    if type(block) is not dict:
        raise CustodyError("native blocked review differs")
    fields = {
        "version", "phase", "issue_id", "identifier", "route_key", "repository", "branch",
        "source_authority_sha256", "description_sha256", "original_run_id", "stage_intent_sha256",
        "base", "head", "tree", "pr_number", "pr_node", "pr_owner", "pr_base", "base_ref",
        "public_branch", "expected_head", "expected_tree", "review_stage", "review_run_id",
        "review_session", "review_verdict_sha256",
    }
    if set(block) != fields:
        raise CustodyError("native blocked review fields differ")
    try:
        encoded = json.dumps(block, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise CustodyError("native blocked review differs") from error
    if len(encoded) > _MAX_BLOCK_ENCODED:
        raise CustodyError("native blocked review exceeds bound")
    identifier = block["identifier"]
    string_fields = fields - {"version", "pr_number", "pr_owner"}
    if (any(type(block[name]) is not str for name in string_fields)
            or type(block["version"]) is not int or isinstance(block["version"], bool) or block["version"] != 1
            or type(block["pr_number"]) is not int or isinstance(block["pr_number"], bool) or block["pr_number"] <= 0
            or type(block["pr_owner"]) is not int or isinstance(block["pr_owner"], bool) or block["pr_owner"] <= 0
            or block["phase"] != "opened-pr-review-blocked"
            or type(identifier) is not str or not _IDENTIFIER.fullmatch(identifier)
            or not block["route_key"]
            or block["issue_id"] != original.issue_id
            or block["repository"] != "https://github.com/" + original.repository + ".git"
            or not _BRANCH.fullmatch(block["branch"])
            or not block["branch"].startswith("feature/" + identifier.lower() + "-")
            or block["source_authority_sha256"] != original.authority_sha256
            or block["base"] != original.base or block["head"] != original.original_head
            or block["tree"] != original.original_tree or str(block["pr_number"]) != original.pr_number
            or str(block["pr_owner"]) != original.owner or block["pr_node"] != original.pr_node
            or block["pr_base"] != original.base or block["base_ref"] != original.base_branch
            or block["public_branch"] != original.branch
            or block["expected_head"] != original.original_head or block["expected_tree"] != original.original_tree
            or block["review_stage"] != "opened-pr-review:" + block["original_run_id"]
            or not all(type(block[name]) is str and _SHA256.fullmatch(block[name])
                       for name in ("description_sha256", "stage_intent_sha256", "review_verdict_sha256"))
            or not block["original_run_id"] or not block["review_run_id"]
            or block["review_run_id"] == block["original_run_id"]
            or not block["review_session"]):
        raise CustodyError("native blocked review differs")
    _strict_review_feedback(feedback)
    if hashlib.sha256(feedback).hexdigest() != block["review_verdict_sha256"]:
        raise CustodyError("native review feedback digest differs")


def qualify_blocked_review(original, *, receiver, forge, fresh_authority, read_native_review, retain=None):
    """Read-only locked qualification of a blocked review for native custody.

    The caller supplies an already-authenticated native reader.  ``retain`` is
    an optional protected handoff callback: it receives the exact constructed
    receipt and the lock-scoped ``require_current`` checker while the receiver
    lock is still held. A native consumer calls that checker immediately before
    its durable reservation, so an expired owner lease cannot bridge the
    Python-to-native handoff.
    With no callback this remains read-only: it creates no intent, native role,
    filesystem record, or forge mutation.
    """
    _validate_original(original)
    if (receiver is None or forge is None or not callable(read_native_review)
            or retain is not None and not callable(retain)):
        raise ValueError("receiver, forge, native review reader, and optional retainer required")
    with receiver.readonly_preflight(
            authorize=lambda: _fresh_authority(original, fresh_authority),
            conflicts_with=lambda other: _publication_conflicts(original, other)) as require_current:
        _fresh_authority(original, fresh_authority)
        value = read_native_review()
        if type(value) is not tuple or len(value) != 2:
            raise CustodyError("native blocked review unavailable")
        block, feedback = value
        _validate_blocked_review(original, block, feedback)
        _read_original_publication(original, forge)
        _fresh_authority(original, fresh_authority)
        receipt = dict(block)
        receipt["review_feedback_b64"] = base64.b64encode(feedback).decode("ascii")
        try:
            encoded = json.dumps(receipt, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError) as error:
            raise CustodyError("native blocked review differs") from error
        if len(encoded) > _MAX_BLOCK_ENCODED:
            raise CustodyError("native blocked review exceeds bound")
        # The readback may have consumed most of a short owner lease.  Recheck
        # immediately before the optional native reservation while the same
        # custody transaction still excludes another publisher process.
        require_current()
        if retain is not None:
            retain(receipt, require_current)
        return receipt


def _strict_object(raw, *, fields, name, limit):
    if type(raw) is not bytes or not raw or len(raw) > limit or b"\0" in raw:
        raise CustodyError(name + " differs")
    try:
        def no_duplicates(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate key")
                result[key] = value
            return result
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError("non-finite constant")))
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
        raise CustodyError(name + " differs") from error
    if type(value) is not dict or set(value) != fields:
        raise CustodyError(name + " fields differ")
    return value


def _native_original_block(original, raw, digest):
    _require(digest, _SHA256, "review block digest")
    if type(raw) is not bytes or hashlib.sha256(raw).hexdigest() != digest:
        raise CustodyError("native original review block digest differs")
    fields = {
        "version", "phase", "issue_id", "identifier", "route_key", "repository", "branch",
        "source_authority_sha256", "description_sha256", "original_run_id", "stage_intent_sha256",
        "base", "head", "tree", "pr_number", "pr_node", "pr_owner", "pr_base", "base_ref",
        "public_branch", "expected_head", "expected_tree", "review_stage", "review_run_id",
        "review_session", "review_verdict_sha256", "review_feedback_b64",
    }
    value = _strict_object(raw, fields=fields, name="native original review block", limit=_MAX_BLOCK_ENCODED)
    try:
        feedback = base64.b64decode(value.pop("review_feedback_b64"), validate=True)
    except (TypeError, ValueError) as error:
        raise CustodyError("native original review feedback differs") from error
    _validate_blocked_review(original, value, feedback)
    return value


def _approved_native_feedback(raw, digest):
    _require(digest, _SHA256, "approval digest")
    if type(raw) is not bytes or hashlib.sha256(raw).hexdigest() != digest:
        raise CustodyError("native approval digest differs")
    if len(raw) == 0 or len(raw) > _MAX_REVIEW_FEEDBACK or b"\0" in raw:
        raise CustodyError("native approval differs")
    try:
        def no_duplicates(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate key")
                result[key] = value
            return result
        verdict = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates,
                             parse_constant=lambda _: (_ for _ in ()).throw(ValueError("non-finite constant")))
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
        raise CustodyError("native approval differs") from error
    if type(verdict) is not dict or verdict.get("verdict") != "approve":
        raise CustodyError("native approval is not approved")
    if any(key != "verdict" and key.lower() == "verdict" for key in verdict):
        raise CustodyError("native approval verdict alias differs")


def _approved_correction_record(original, raw, expected):
    if not isinstance(expected, dict) or set(expected) != _CORRECTION_APPROVAL_FIELDS:
        raise ValueError("current native correction binding required")
    record = _strict_object(raw, fields=_CORRECTION_APPROVAL_FIELDS,
                            name="native correction approval", limit=_MAX_CORRECTION_RECORD)
    if record != expected:
        raise CustodyError("native correction approval differs from current binding")
    string_fields = _CORRECTION_APPROVAL_FIELDS - {"version"}
    if (any(type(record[name]) is not str for name in string_fields)
            or type(record["version"]) is not int or isinstance(record["version"], bool)
            or record["version"] != 1 or record["phase"] != _CORRECTION_APPROVAL_PHASE
            or not _UUID.fullmatch(record["issue_id"]) or not _IDENTIFIER.fullmatch(record["identifier"])
            or not _TOKEN.fullmatch(record["route_key"]) or not _GIT_URL.fullmatch(record["repository"])
            or not _BRANCH.fullmatch(record["branch"]) or not _SHA1.fullmatch(record["base"])
            or not _SHA1.fullmatch(record["head"]) or not _SHA1.fullmatch(record["tree"])
            or not _TOKEN.fullmatch(record["ref"]) or not record["ref"].startswith("refs/")
            or not all(_SHA256.fullmatch(record[name]) for name in (
                "source_authority_sha256", "stage_intent_sha256", "review_block_sha256", "approval_sha256"))
            or not all(_NATIVE_RUN.fullmatch(record[name]) for name in (
                "original_run_id", "correction_run_id", "reviewer_run_id"))
            or not all(_TOKEN.fullmatch(record[name]) for name in (
                "reviewer_stage", "reviewer_profile", "reviewer_session"))):
        raise CustodyError("native correction approval differs")
    if (record["issue_id"] != original.issue_id or record["repository"] != "https://github.com/" + original.repository + ".git"
            or record["base"] != original.base or record["original_head"] != original.original_head
            or record["original_tree"] != original.original_tree or record["source_authority_sha256"] != original.authority_sha256
            or record["head"] == original.original_head or record["tree"] == original.original_tree
            or len({record["original_run_id"], record["correction_run_id"], record["reviewer_run_id"]}) != 3
            or record["reviewer_stage"] != "opened-pr-correction-review:" + record["correction_run_id"]
            or record["ref"] != "refs/itervox/opened-pr-corrections/"
            + hashlib.sha256(record["issue_id"].encode("utf-8")).hexdigest() + "/" + record["correction_run_id"]):
        raise CustodyError("native correction approval identity differs")
    return record


def qualify_approved_correction(original, *, receiver, forge, fresh_authority,
                                expected_signer, read_native_snapshot):
    """Read a native-approved correction without reserving or sending an effect."""
    _validate_original(original)
    if (receiver is None or forge is None or not all(callable(item) for item in (
            fresh_authority, expected_signer, read_native_snapshot))):
        raise ValueError("protected correction qualification inputs required")
    with receiver.readonly_preflight(authorize=lambda: _fresh_authority(original, fresh_authority),
                                     conflicts_with=lambda other: _publication_conflicts(original, other)) as require_current:
        signer = expected_signer()
        _require(signer, _TOKEN, "trusted signer")
        snapshot = read_native_snapshot()
        if type(snapshot) is not tuple or len(snapshot) != 4:
            raise CustodyError("native correction approval snapshot differs")
        expected, raw, approval, block_raw = snapshot
        record = _approved_correction_record(original, raw, expected)
        block = _native_original_block(original, block_raw, record["review_block_sha256"])
        _approved_native_feedback(approval, record["approval_sha256"])
        if (record["identifier"] != block["identifier"] or record["route_key"] != block["route_key"]
                or record["branch"] != block["branch"] or record["original_run_id"] != block["original_run_id"]
                or record["reviewer_run_id"] == block["review_run_id"]
                or record["reviewer_session"] == block["review_session"]):
            raise CustodyError("native correction approval lineage differs")
        _read_original_publication(original, forge)
        _fresh_authority(original, fresh_authority)
        snapshot_after = read_native_snapshot()
        if type(snapshot_after) is not tuple or len(snapshot_after) != 4:
            raise CustodyError("native correction approval snapshot differs")
        expected_after, raw_after, approval_after, block_after = snapshot_after
        record_after = _approved_correction_record(original, raw_after, expected_after)
        _native_original_block(original, block_after, record_after["review_block_sha256"])
        _approved_native_feedback(approval_after, record_after["approval_sha256"])
        signer_after = expected_signer()
        _require(signer_after, _TOKEN, "trusted signer")
        if (expected_after != expected or raw_after != raw or block_after != block_raw
                or approval_after != approval or signer_after != signer):
            raise CustodyError("native correction approval changed during qualification")
        proof = OpenedPRCorrection(original, CorrectionCandidate(
            stage_head=record["head"], corrected_tree=record["tree"],
            receipt_sha256=hashlib.sha256(raw).hexdigest(),
            approval_sha256=record["approval_sha256"], signer=signer))
        _read_stage(proof, forge)
        require_current()
        return proof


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
