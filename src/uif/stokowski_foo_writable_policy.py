"""Read a real independently pinned Foo Author policy and publish its admission.

Ordinary policy, provider authorization and workspace metadata never supply
write paths. This uses the existing protected record and immutable root leaf
primitives; it does not generate policy from a ticket or claim.
"""

from dataclasses import asdict, dataclass, replace
import os
from pathlib import Path

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_cloudflare.ordinary_control_inputs import _absolute, _plan
from .stokowski_cloudflare.ordinary_provisioning import _protected_directory, _publish_at, _read_record_at
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from .stokowski_control_writable_provision import ReviewedWritableControlPlan
from .stokowski_native_author_receipt import _approved_paths
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission, _placement

_POLICY = "uif.foo-writable-author-policy/1"
_CONTROL_HEAD = "uif.foo-control-writable-plan-head/1"
_LEAF = "uif.foo-writable-native-admission/1"
_PINNED_LEAF = "uif.foo-writable-native-admission/2"
_PROJECT = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
_REPOSITORY = "1447590493"


@dataclass(frozen=True)
class WritablePolicyLookup:
    read_plan: object
    read_pin: object
    read_hint: object = None
    read_envelope_pin: object = None


@dataclass(frozen=True)
class RetainedWritablePolicyLookup:
    """Historical observation only; never accepted by a publishing binder."""

    read_plan: object
    read_pin: object
    read_envelope_pin: object = None


def bind_foo_writable_policy_reader(*, policy_path, policy_sha256, installation_sha256,
                                    workspace_root, observe_source):
    """Consume an already-authorized, root-protected policy, never its contents as a pin.

    Both Foo owners must use the same independently retained installation and
    policy hashes. Canonical source/bytes are independently observed through
    the enrolled owner, not taken from paths in the policy.
    """
    return _bind_foo_writable_policy_reader(
        policy_path=policy_path, policy_sha256=policy_sha256, installation_sha256=installation_sha256,
        workspace_root=workspace_root, observe_source=observe_source, retained=False,
    )


@dataclass(frozen=True)
class WritableIssuePolicyDirectories:
    """Fixed upstream inputs, not the downstream publisher's mirrored heads."""
    heads: Path
    policies: Path


def _disjoint_roots(first, second):
    return (first.anchor == second.anchor == "/" and first != second
            and first not in second.parents and second not in first.parents)


def validate_foo_writable_output_root(issue_policies, output):
    """Reject a publication sink that can also hold the inputs authorizing it."""
    if issue_policies is not None:
        require(isinstance(output, Path), "foo_writable_issue_policy_output")
        _absolute(str(output))
        require(all(_disjoint_roots(root, output) for root in
                    (issue_policies.heads, issue_policies.policies)),
                "foo_writable_issue_policy_output")


def render_foo_control_writable_plan_head(*, hint, policy_sha256, installation_sha256,
                                          workspace_root, observe_source, issue_policies):
    """Render a reference to already approved Control bytes, never approve or install.

    The caller must supply the trusted approval digest independently of
    the policy being read. Verify it against the enrolled source before
    handing the rendered reference to the existing owner maintenance path.
    """
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
            "foo_writable_issue_policy_hint")
    _control_issue_roots(issue_policies, workspace_root, observe_source)
    pin, installation = pinned_sha(policy_sha256), pinned_sha(installation_sha256)
    path = issue_policies.policies / ("policy-" + pin + ".json")
    policy = bind_foo_writable_policy_reader(
        policy_path=path, policy_sha256=pin, installation_sha256=installation,
        workspace_root=workspace_root, observe_source=observe_source,
    )
    require(type(policy.read_plan(hint)) is ReviewedWritableControlPlan,
            "foo_writable_issue_policy_plan_absent")
    return wire({
        "schema": _CONTROL_HEAD, "installation_sha256": installation,
        "issue_id": hint.issue_id, "scope_sha256": hint.scope_sha256,
        "policy_path": str(path), "policy_sha256": pin,
    })


def bind_foo_control_initial_plan_publisher(*, installation_sha256, workspace_root,
                                            observe_source, issue_policies):
    """Expose a create-only head writer for the existing protected plan owner.

    The owner supplies the independently retained approval digest; this code
    cannot choose a policy, approve it, prepare a workspace, or issue a claim.
    Moving a previously published head remains with the enrolled refresh path.
    """
    _control_issue_roots(issue_policies, workspace_root, observe_source)
    installation = pinned_sha(installation_sha256)

    def publish(hint, approved_policy_sha256):
        require(os.getresuid() == (0, 0, 0)
                and type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "foo_control_initial_plan_publisher_role")
        pin = pinned_sha(approved_policy_sha256)
        with _protected_directory(issue_policies.heads, 0) as fd:
            raw = render_foo_control_writable_plan_head(
                hint=hint, policy_sha256=pin, installation_sha256=installation,
                workspace_root=workspace_root, observe_source=observe_source,
                issue_policies=issue_policies)
            name = hint.issue_id + ".json"
            created = _publish_at(fd, name, raw, 0)
            require(_read_record_at(fd, name, 0) == raw, "foo_control_initial_plan_readback")
        return {"created": created, "issue_id": hint.issue_id,
                "scope_sha256": hint.scope_sha256, "policy_sha256": pin}

    return publish


def bind_foo_control_initial_plan_source(*, installation_sha256, workspace_root,
                                         observe_source, issue_policies):
    """Publish one reviewed writable policy and its first upstream head.

    The independently retained approval digest and envelope must come from
    the enrolled approval owner. Verification occurs before any write. The
    record is published first, so an interrupted operation can leave only
    inert approved bytes, never a dangling or unapproved head.
    """
    publish_head = bind_foo_control_initial_plan_publisher(
        installation_sha256=installation_sha256, workspace_root=workspace_root,
        observe_source=observe_source, issue_policies=issue_policies)
    installation = pinned_sha(installation_sha256)

    def publish(hint, *, reviewed_record, independently_approved_sha256):
        require(os.getresuid() == (0, 0, 0)
                and type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "foo_control_initial_plan_source_role")
        pin = pinned_sha(independently_approved_sha256)
        raw = wire(reviewed_record)
        # Verify and publish the same canonical bytes, not mutable caller input.
        reviewed = decode(raw)
        validated = _approved_foo_plan_from_envelope(
            envelope=reviewed, hint=hint, policy_pin=pin, installation=installation,
            workspace_root=workspace_root, observe_source=observe_source)
        require(validated is not None and len(reviewed["entries"]) == 1,
                "foo_control_initial_plan_source_exact_issue")
        with _protected_directory(issue_policies.policies, 0) as fd:
            name = "policy-" + pin + ".json"
            _publish_at(fd, name, raw, 0)
            require(_read_record_at(fd, name, 0) == raw, "foo_control_initial_policy_readback")
        return publish_head(hint, pin)

    return publish


def _control_issue_roots(issue_policies, workspace_root, observe_source):
    require(type(issue_policies) is WritableIssuePolicyDirectories
            and isinstance(issue_policies.heads, Path)
            and isinstance(issue_policies.policies, Path)
            and isinstance(workspace_root, Path)
            and callable(observe_source), "foo_writable_issue_policy_bind")
    _absolute(str(issue_policies.heads))
    _absolute(str(issue_policies.policies))
    _absolute(str(workspace_root))
    require(_disjoint_roots(issue_policies.heads, issue_policies.policies)
            and all(_disjoint_roots(root, workspace_root)
                    for root in (issue_policies.heads, issue_policies.policies)),
            "foo_writable_issue_policy_roots")


def select_foo_writable_policy(*, policy_path, policy_sha256, installation_sha256,
                               workspace_root, observe_source, issue_policies=None):
    """Share one fresh-plan lookup between Control, Native and the leaf writer.

    Only reads already approved records. The enrolled owner, not the tracker,
    creates and selects a per-issue head. Historical readers keep their own
    retained pins and do not use this selector.
    """
    if issue_policies is None:
        return bind_foo_writable_policy_reader(
            policy_path=policy_path, policy_sha256=policy_sha256,
            installation_sha256=installation_sha256,
            workspace_root=workspace_root, observe_source=observe_source,
        )
    _control_issue_roots(issue_policies, workspace_root, observe_source)
    installation = pinned_sha(installation_sha256)

    def read_head(fd, issue_id):
        # Validate before forming a filename. Its scope is supplied by enrolled
        # Control below, never by a caller-controlled path.
        OrdinaryAdmissionCandidate("UIF", issue_id, "0" * 64)
        raw = _read_record_at(fd, issue_id + ".json", 0)
        if raw is None:
            return None
        head = decode(raw)
        require(type(head) is dict and set(head) == {
            "schema", "installation_sha256", "issue_id", "scope_sha256",
            "policy_path", "policy_sha256",
        } and head["schema"] == _CONTROL_HEAD and head["installation_sha256"] == installation
                and head["issue_id"] == issue_id, "foo_writable_issue_policy_head")
        hint = OrdinaryAdmissionCandidate("UIF", issue_id, pinned_sha(head["scope_sha256"]))
        pin = pinned_sha(head["policy_sha256"])
        path = issue_policies.policies / ("policy-" + pin + ".json")
        require(head["policy_path"] == str(path), "foo_writable_issue_policy_location")
        policy = bind_foo_writable_policy_reader(
            policy_path=path, policy_sha256=pin, installation_sha256=installation,
            workspace_root=workspace_root, observe_source=observe_source,
        )
        return raw, hint, policy, pin

    def get(project, issue_id, operation, expected_hint=None):
        if project != "UIF":
            return None
        with _protected_directory(issue_policies.heads, 0) as fd:
            entry = read_head(fd, issue_id)
            if entry is None:
                return None
            raw, hint, policy, pin = entry
            require(expected_hint is None or hint == expected_hint,
                    "foo_writable_issue_policy_head")
            value = operation(policy, hint, pin)
            require(_read_record_at(fd, issue_id + ".json", 0) == raw,
                    "foo_writable_issue_policy_changed")
            return value

    def for_hint(hint, operation):
        require(type(hint) is OrdinaryAdmissionCandidate, "foo_writable_policy_hint")
        return get(hint.project, hint.issue_id, operation, expected_hint=hint)

    def discover(project, issue_id):
        # Returns a lookup hint only after checking the complete approved plan
        # and current source. Native still supplies a fresh tracker observation;
        # neither this read nor absence of a head authorizes any side effect.
        return get(project, issue_id, lambda policy, hint, pin:
                   hint if policy.read_plan(hint) is not None else None)

    return WritablePolicyLookup(
        lambda hint: for_hint(hint, lambda policy, key, pin: policy.read_plan(key)),
        lambda hint: for_hint(hint, lambda policy, key, pin: policy.read_pin(key)),
        discover,
        lambda hint: for_hint(hint, lambda policy, key, pin: pin),
    )


@dataclass(frozen=True)
class FooWritableIssueSelection:
    """A projection of the caller's candidates; never an admission queue."""
    ready: tuple[OrdinaryAdmissionCandidate, ...]
    held: tuple[OrdinaryAdmissionCandidate, ...]


def select_foo_writable_candidates(policy, hints):
    """Keep a stale or absent per-issue plan from stopping a valid peer.

    Callers supply the current Native candidates in scheduler order. This
    performs no source refresh, grant, workspace preparation, or dispatch.
    Retained attempts use their recorded original and never enter this path.
    """
    from .stokowski_cloudflare.ordinary_owner_transport import ADMISSION_BATCH_LIMIT

    require(type(policy) is WritablePolicyLookup and type(hints) is tuple
            and len(hints) <= ADMISSION_BATCH_LIMIT
            and all(type(hint) is OrdinaryAdmissionCandidate for hint in hints)
            and len({(hint.project, hint.issue_id) for hint in hints}) == len(hints),
            "foo_writable_candidate_batch")
    ready, held = [], []
    for hint in hints:
        if hint.project != "UIF":
            continue
        try:
            present = policy.read_pin(hint) is not None
        except (Hold, OSError):
            present = False
        (ready if present else held).append(hint)
    return FooWritableIssueSelection(tuple(ready), tuple(held))


def bind_retained_foo_writable_policy_reader(*, policy_path, policy_sha256, installation_sha256,
                                             workspace_root, observe_retained_source):
    """Observe the pinned original policy against its protected historical source.

    The owner verifies the original SourcePin and bundle independently. A newer
    develop ref may coexist with that original; this reader grants no new write,
    advance, publication, or replacement admission. The source observer may
    supply current_develop=None when it does not reobserve the current ref.
    """
    return _bind_foo_writable_policy_reader(
        policy_path=policy_path, policy_sha256=policy_sha256, installation_sha256=installation_sha256,
        workspace_root=workspace_root, observe_source=observe_retained_source, retained=True,
    )


def bind_retained_foo_issue_policy_reader(*, admission_root, issue_policies, installation_sha256,
                                          workspace_root, observe_retained_source):
    """Select the original envelope from Publisher's immutable admission record.

    Recovery can read an admitted envelope after the fresh head has moved.
    This reader only selects its original approval; the separate admission
    reader still verifies exact bytes, workspace observation and claim custody.
    """
    _control_issue_roots(issue_policies, workspace_root, observe_retained_source)
    validate_foo_writable_output_root(issue_policies, admission_root)
    installation = pinned_sha(installation_sha256)

    def original(hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "foo_writable_retained_issue_hint")
        with _protected_directory(admission_root, 0) as fd:
            raw = _read_record_at(fd, hint.issue_id + ".json", 0)
            if raw is None:
                return None
            row = decode(raw)
            require(type(row) is dict and set(row) == {"schema", "installation_sha256",
                    "decision_sha256", "admission", "policy_sha256"}
                    and row["schema"] == _PINNED_LEAF
                    and row["installation_sha256"] == installation, "foo_writable_retained_issue_leaf")
            envelope_pin = pinned_sha(row["policy_sha256"])
            path = issue_policies.policies / ("policy-" + envelope_pin + ".json")
            found = _approved_foo_plan_from_envelope(
                envelope=protected_record(path), hint=hint, policy_pin=envelope_pin,
                installation=installation, workspace_root=workspace_root,
                observe_source=observe_retained_source, retained=True)
            require(found is not None and found[1] == pinned_sha(row["decision_sha256"])
                    and _read_record_at(fd, hint.issue_id + ".json", 0) == raw,
                    "foo_writable_retained_issue_original")
            return (*found, envelope_pin)

    def member(hint, index):
        row = original(hint)
        return None if row is None else row[index]

    return RetainedWritablePolicyLookup(lambda hint: member(hint, 0),
        lambda hint: member(hint, 1), lambda hint: member(hint, 2))


def _approved_foo_plan_from_envelope(*, envelope, hint, policy_pin, installation,
                                     workspace_root, observe_source, retained=False):
    require(type(envelope) is dict and envelope.keys() == {"schema", "installation_sha256", "entries"}
            and envelope["schema"] == _POLICY and envelope["installation_sha256"] == installation
            and type(envelope["entries"]) is list and digest(envelope) == policy_pin,
            "foo_writable_policy_pin")
    selected = {}
    for row in envelope["entries"]:
        require(type(row) is dict and row.keys() == {"ordinary", "approved_paths", "decision_sha256"}
                and type(row["approved_paths"]) is list
                and all(type(path) is str for path in row["approved_paths"]),
                "foo_writable_policy_entry")
        entry = _plan(row["ordinary"])
        attempt = entry.plan.attempt
        key = attempt.scope.key.issue_id
        require(key not in selected and entry.plan.project == "UIF" and entry.plan.stage == "investigate"
                and attempt.scope.key.project_id == _PROJECT and attempt.scope.repository_id == _REPOSITORY
                and attempt.source.repository == "maldous/uif" and attempt.source.branch == "develop"
                and entry.workspace_root == workspace_root and entry.installation_sha256 == installation,
                "foo_writable_policy_scope")
        pinned_sha(row["decision_sha256"])
        selected[key] = (entry, _approved_paths(row["approved_paths"]), row["decision_sha256"])
    item = selected.get(hint.issue_id)
    if item is None:
        return None
    entry, paths, decision_sha = item
    source = entry.plan.attempt.source
    require(hint.scope_sha256 == entry.plan.attempt.scope_sha256, "foo_writable_policy_scope")
    observed = observe_source(source)
    require(type(observed) is CurrentOrdinarySource and type(observed.source) is SourcePin
            and observed.source == source
            and (retained or observed.current_develop == source.base),
            "foo_writable_policy_source")
    checkout = ReviewedOrdinaryWorkspace(entry.plan, observed.bundle, observed.bundle_sha256,
                                        entry.approved_workspace_sha256)
    plan = ReviewedWritableControlPlan(checkout, entry.grant, paths)
    require(digest(checkout.preimage()) == entry.approved_workspace_sha256
            and digest(plan.proof()) == decision_sha, "foo_writable_policy_decision")
    return plan, decision_sha


def _bind_foo_writable_policy_reader(*, policy_path, policy_sha256, installation_sha256,
                                     workspace_root, observe_source, retained):
    require(isinstance(policy_path, Path) and isinstance(workspace_root, Path)
            and callable(observe_source), "foo_writable_policy_bind")
    path = _absolute(str(policy_path))
    _absolute(str(workspace_root))
    policy_pin, installation = pinned_sha(policy_sha256), pinned_sha(installation_sha256)

    def get(hint):
        require(type(hint) is OrdinaryAdmissionCandidate, "foo_writable_policy_hint")
        if hint.project != "UIF":
            return None
        return _approved_foo_plan_from_envelope(
            envelope=protected_record(path), hint=hint, policy_pin=policy_pin,
            installation=installation, workspace_root=workspace_root,
            observe_source=observe_source, retained=retained)

    def read_plan(hint):
        found = get(hint)
        return None if found is None else found[0]

    def read_pin(hint):
        found = get(hint)
        return None if found is None else found[1]

    lookup = RetainedWritablePolicyLookup if retained else WritablePolicyLookup
    return lookup(read_plan, read_pin)


@dataclass(frozen=True)
class WritableAdmissionLeaves:
    read: object
    publish: object


def bind_foo_writable_admission_leaves(*, root, installation_sha256, workspace_root, native_uid,
                                       policy, read_control_original=None, observe_native_placement=None,
                                       read_only=False):
    """The authorized root writer publishes; Native only reads the immutable leaf.

    read_control_original must independently authenticate the post-grant
    Control observation for this hint; it must not echo the caller's proposed
    admission or read an unverified file. observe_native_placement must use
    the enrolled exact workspace readback. Native's existing admission
    adapter independently checks the live authority grant before dispatch.
    """
    return _bind_foo_writable_admission_leaves(
        root=root, installation_sha256=installation_sha256, workspace_root=workspace_root,
        native_uid=native_uid, policy=policy, read_control_original=read_control_original,
        observe_native_placement=observe_native_placement, read_only=read_only, retained=False,
    )


def _bind_foo_writable_admission_leaves(*, root, installation_sha256, workspace_root, native_uid,
                                       policy, read_control_original=None, observe_native_placement=None,
                                       read_only=False, retained=False):
    require(isinstance(root, Path) and isinstance(workspace_root, Path)
            and type(native_uid) is int and native_uid > 0
            and type(policy) is (RetainedWritablePolicyLookup if retained else WritablePolicyLookup)
            and type(read_only) is bool and (not retained or read_only)
            and all(callable(port) for port in (policy.read_plan, policy.read_pin))
            and (read_only or all(callable(port) for port in (
                read_control_original, observe_native_placement))),
            "foo_writable_leaf_bind")
    _absolute(str(root))
    _absolute(str(workspace_root))
    installation = pinned_sha(installation_sha256)

    def render(hint, approved, pin, placement_sha, directory, envelope_pin):
        attempt = approved.checkout.plan.attempt
        plan = approved.checkout.plan
        grant_sha = digest(approved.grant.body()["grant"])
        target = workspace_root / plan.issue_identifier
        require(approved is not None and type(directory) is tuple and len(directory) == 2
                and all(type(part) is int and part > 0 for part in directory)
                and plan.project == hint.project and attempt.scope.key.issue_id == hint.issue_id
                and attempt.scope_sha256 == hint.scope_sha256
                and digest(approved.proof()) == pinned_sha(pin), "foo_writable_leaf_scope")
        admission = WritableNativeAuthorAdmission(
            hint.project, plan.issue_identifier, replace(attempt, expected_grant_sha256=grant_sha),
            target, directory, approved.approved_paths, pinned_sha(placement_sha))
        row = {
            "schema": _LEAF, "installation_sha256": installation, "decision_sha256": pin,
            "admission": asdict(admission) | {"workspace": str(target)},
        }
        if envelope_pin is not None:
            row.update(schema=_PINNED_LEAF, policy_sha256=pinned_sha(envelope_pin))
        return admission, wire(row)

    def envelope(hint):
        port = policy.read_envelope_pin
        return None if port is None else pinned_sha(port(hint))

    def publish(hint):
        require(os.getresuid() == (0, 0, 0) and type(hint) is OrdinaryAdmissionCandidate
                and hint.project == "UIF", "foo_writable_leaf_writer")
        approved, pin = policy.read_plan(hint), policy.read_pin(hint)
        require(type(approved) is ReviewedWritableControlPlan, "foo_writable_leaf_plan_absent")
        original = read_control_original(hint, approved)
        require(type(original) is WritableNativeAuthorAdmission, "foo_writable_leaf_control_original")
        envelope_pin = envelope(hint)
        expected, raw = render(hint, approved, pin, original.placement_sha256, original.workspace_directory,
                               envelope_pin)
        require(original == expected, "foo_writable_leaf_control_scope")
        placement = observe_native_placement(hint, approved, expected)
        _placement(expected, workspace_root, native_uid, placement)
        with _protected_directory(root, 0) as fd:
            require(policy.read_pin(hint) == pin and envelope(hint) == envelope_pin
                    and read_control_original(hint, approved) == expected,
                    "foo_writable_leaf_control_changed")
            _publish_at(fd, hint.issue_id + ".json", raw, 0)
        return expected

    def read(project, issue_id, scope_sha):
        if project != "UIF":
            return None
        try:
            hint = OrdinaryAdmissionCandidate(project, issue_id, scope_sha)
            with _protected_directory(root, 0) as fd:
                raw = _read_record_at(fd, hint.issue_id + ".json", 0)
            if raw is None:
                return None
            row = decode(raw)
            envelope_pin = envelope(hint)
            fields = {"schema", "installation_sha256", "decision_sha256", "admission"}
            if envelope_pin is not None:
                fields.add("policy_sha256")
            require(type(row) is dict and row.keys() == fields, "foo_writable_leaf_shape")
            record = row["admission"]
            require(type(record) is dict and type(record.get("workspace_directory")) is list,
                    "foo_writable_leaf_shape")
            approved, pin = policy.read_plan(hint), policy.read_pin(hint)
            require(type(approved) is ReviewedWritableControlPlan, "foo_writable_leaf_plan_absent")
            admission, expected = render(hint, approved, pin, record["placement_sha256"],
                                         tuple(record["workspace_directory"]), envelope_pin)
            require(expected == raw and policy.read_pin(hint) == pin and envelope(hint) == envelope_pin,
                    "foo_writable_leaf_changed")
            if retained:
                observed = observe_native_placement(admission)
                _placement(admission, workspace_root, native_uid, observed)
                require(policy.read_pin(hint) == pin, "foo_writable_leaf_changed")
                with _protected_directory(root, 0) as fd:
                    require(_read_record_at(fd, hint.issue_id + ".json", 0) == raw,
                            "foo_writable_leaf_changed")
            return admission
        except (OSError, ValueError, TypeError, KeyError):
            return None

    return read if read_only else WritableAdmissionLeaves(read, publish)


def bind_foo_writable_admission_reader(*, root, installation_sha256, workspace_root, native_uid, policy):
    """Expose only Native's read of the root-published immutable admission.

    Unlike the installer binder this needs no privileged publishing callbacks
    and returns no writer. Live assignment and exact placement still require
    independent revalidation by bind_native_author_admission at dispatch.
    """
    return bind_foo_writable_admission_leaves(
        root=root, installation_sha256=installation_sha256, workspace_root=workspace_root,
        native_uid=native_uid, policy=policy, read_only=True,
    )


def bind_retained_foo_writable_admission_reader(*, root, installation_sha256, workspace_root,
                                                native_uid, policy, observe_retained_workspace):
    """Read only an unchanged historical leaf and its retained prepared identity.

    The caller must still reconcile the existing claim/effect original before
    recovery. This read supplies neither fresh grant admission nor a publisher.
    """
    require(callable(observe_retained_workspace), "foo_writable_retained_workspace_reader")
    return _bind_foo_writable_admission_leaves(
        root=root, installation_sha256=installation_sha256, workspace_root=workspace_root,
        native_uid=native_uid, policy=policy, observe_native_placement=observe_retained_workspace,
        read_only=True, retained=True,
    )
