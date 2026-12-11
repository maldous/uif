"""Control-owned exact-source continuation of an ordinary delivery original."""
from dataclasses import asdict, dataclass, replace
import os
from pathlib import Path

from .effect_authority import AuthorityIdentity, Lease, pinned_sha
from .handoff_store import decode, digest, require, wire
from .quota_handoff import token
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant, FixedOrdinaryGrantCaller, _NAME, _LIMIT
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.remote_authority import NativeAssignment, _lease
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_native_git_publisher import GitPublicationBinding, validated_git_publication_binding
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission

STATES = ("investigate", "independent-review", "publish")


def bind_normal_delivery_plan_reader(*, policy_path, policy_sha256, installation_sha256,
                                     read_writable_plan, read_admission):
    """Read stage permissions from a separately pinned protected owner policy."""
    from .stokowski_cloudflare.remote_authority import protected_record
    from .stokowski_control_writable_provision import ReviewedWritableControlPlan
    pin, installation = pinned_sha(policy_sha256), pinned_sha(installation_sha256)
    require(isinstance(policy_path, Path) and policy_path.is_absolute()
            and ".." not in policy_path.parts and callable(read_writable_plan)
            and callable(read_admission), "normal_delivery_policy_binding")

    def read(hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "normal_delivery_policy_hint")
        document = protected_record(policy_path)
        require(type(document) is dict and set(document) == {"schema", "installation_sha256", "entries"}
                and document["schema"] == "uif.normal-delivery-policy/1"
                and document["installation_sha256"] == installation and digest(document) == pin
                and type(document["entries"]) is list, "normal_delivery_policy_pin")
        selected, seen = None, set()
        for entry in document["entries"]:
            require(type(entry) is dict and set(entry) == {"issue_id", "scope_sha256",
                "author_grant_sha256", "request_id", "stage_attempts", "allow_comments", "allow_uploads"}
                and type(entry["issue_id"]) is str and entry["issue_id"] not in seen,
                "normal_delivery_policy_entry")
            seen.add(entry["issue_id"])
            if entry["issue_id"] == hint.issue_id:
                selected = entry
        if selected is None:
            return None
        require(selected["scope_sha256"] == hint.scope_sha256, "normal_delivery_policy_scope")
        admission = read_admission(hint.project, hint.issue_id, hint.scope_sha256)
        writable = read_writable_plan(hint)
        require(type(writable) is ReviewedWritableControlPlan
                and type(admission) is WritableNativeAuthorAdmission
                and writable.approved_paths == admission.approved_paths
                and selected["author_grant_sha256"] == digest(writable.grant.body()["grant"])
                and type(selected["stage_attempts"]) is list,
                "normal_delivery_policy_original")
        grant = NormalDeliveryGrant(writable.grant, selected["request_id"],
            tuple(tuple(row) for row in selected["stage_attempts"]),
            selected["allow_comments"], selected["allow_uploads"])
        result = ApprovedNormalDeliveryPlan(admission, grant)
        result.assignment()
        return result

    def approved_pin(hint):
        plan = read(hint)
        return None if plan is None else digest(plan.proof())

    return read, approved_pin


def bind_per_issue_normal_delivery_plan_reader(*, policy_root, resolve_policy_pin, installation_sha256,
                                               read_writable_plan, read_admission):
    """Read separate stage permissions selected by an enrolled owner.

    A fresh resolver can select independently approved metadata at issue
    discovery. For recovery, bind a separate instance to the retained
    original's pin, plan, and admission. No caller path selects the file.
    """
    from .stokowski_cloudflare.ordinary_control_inputs import _absolute

    require(isinstance(policy_root, Path) and callable(resolve_policy_pin),
            "normal_delivery_policy_binding")
    _absolute(str(policy_root))
    installation = pinned_sha(installation_sha256)

    def read(hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "normal_delivery_policy_hint")
        pin = resolve_policy_pin(hint)
        if pin is None:
            return None
        pin = pinned_sha(pin)
        read_plan, _ = bind_normal_delivery_plan_reader(
            policy_path=policy_root / ("policy-" + pin + ".json"), policy_sha256=pin,
            installation_sha256=installation, read_writable_plan=read_writable_plan,
            read_admission=read_admission,
        )
        plan = read_plan(hint)
        require(resolve_policy_pin(hint) == pin, "normal_delivery_policy_selection_changed")
        return plan

    def read_pin(hint):
        plan = read(hint)
        return None if plan is None else digest(plan.proof())

    return read, read_pin


@dataclass(frozen=True)
class NormalDeliveryGrant:
    first: FirstOrdinaryGrant
    request_id: str
    stage_attempts: tuple
    allow_comments: bool
    allow_uploads: bool
    candidate_sha256: str | None = None
    current: Lease | None = None
    approval_sha256: str | None = None
    author_terminal_sha256: str | None = None
    candidate: object | None = None

    def __post_init__(self):
        token(self.request_id)
        require(type(self.first) is FirstOrdinaryGrant and type(self.stage_attempts) is tuple
                and len(self.stage_attempts) == 3
                and all(type(row) is tuple and len(row) == 2 for row in self.stage_attempts)
                and tuple(row[0] for row in self.stage_attempts) == STATES
                and self.stage_attempts[0][1] == self.first.attempt_id
                and len({row[1] for row in self.stage_attempts}) == 3
                and self.allow_comments is True and type(self.allow_uploads) is bool,
                "normal_delivery_grant")
        for _, attempt in self.stage_attempts:
            token(attempt)
        if self.candidate_sha256 is not None:
            pinned_sha(self.candidate_sha256)

    @property
    def worker_session(self):
        return self.first.worker_session

    def body(self):
        initial = self.first.body()["grant"]
        attempts = tuple(row[1] for row in self.stage_attempts)
        body = {"request_id": self.request_id, "previous_sha256": digest(initial), "grant": {
            **initial, "attempt_ids": list(attempts), "allow_comments": self.allow_comments,
            "allow_uploads": self.allow_uploads, "review_of": {attempts[1]: attempts[0]},
            "result_retention": {**initial["result_retention"], "max_retained_results": 3,
                "evidence_sha256": digest({"original_evidence": self.first.retention_evidence_sha256,
                    "candidate_sha256": self.candidate_sha256})}}}
        if self.candidate_sha256 is not None:
            require(type(self.current) is Lease, "normal_delivery_initial_lease")
            require(type(self.candidate) is NativeNormalDeliveryCandidate
                    and digest(asdict(self.candidate)) == self.candidate_sha256, "normal_delivery_candidate_capture")
            body.update(candidate=asdict(self.candidate), current=asdict(self.current), expected_attempt_id=self.first.attempt_id,
                candidate_sha256=self.candidate_sha256, approval_sha256=pinned_sha(self.approval_sha256),
                author_terminal_sha256=pinned_sha(self.author_terminal_sha256),
                stage_attempts=self.stage_attempts)
        return body


@dataclass(frozen=True)
class ApprovedNormalDeliveryPlan:
    admission: WritableNativeAuthorAdmission
    grant: NormalDeliveryGrant

    def proof(self):
        return {"schema": "uif.approved-normal-delivery/1",
                "admission": asdict(self.admission) | {"workspace": str(self.admission.workspace)},
                "grant": self.grant.body()}

    def assignment(self):
        require(type(self.admission) is WritableNativeAuthorAdmission
                and type(self.grant) is NormalDeliveryGrant, "normal_delivery_plan")
        old, first = self.admission.assignment, self.grant.first
        require(type(old) is NativeAssignment and self.admission.project == "UIF"
                and old.attempts == (first.attempt_id,)
                and old.previous is None and old.previous_completion_sha256 is None
                and old.first_intent_sha256 is None
                and old.expected_grant_sha256 == digest(first.body()["grant"])
                and (old.scope, old.source, old.reconstruction_sha256)
                == (first.scope, first.source, first.reconstruction_sha256)
                and old.source.repository == "maldous/uif" and old.source.branch == "develop",
                "normal_delivery_original_changed")
        return replace(old, attempts=tuple(row[1] for row in self.grant.stage_attempts),
                       expected_grant_sha256=None)


_PLAN_ORIGINAL = 'normal-delivery-plan.original'


def _plan_original_document(plan, identity, installation):
    return {"schema": "uif.normal-delivery-plan-original/1",
            "control": asdict(identity), "installation_sha256": installation,
            "admission": asdict(plan.admission) | {"workspace": str(plan.admission.workspace)},
            "grant": asdict(plan.grant)}


def _read_plan_original(directory, hint, identity, installation):
    from .effect_authority import SourcePin
    from .stokowski_cloudflare.ordinary_control_inputs import _scope
    from .stokowski_foo_admission_publication_transport import _parse as parse_admission

    try:
        with _handoff_directory(Path(directory)) as fd:
            raw = _retained_handoff_bytes(fd, _PLAN_ORIGINAL, _LIMIT)
    except FileNotFoundError:
        return None
    document = decode(raw, limit=_LIMIT)
    require(type(document) is dict and document.get("control") == asdict(identity)
            and document.get("installation_sha256") == installation,
            "normal_delivery_plan_original_owner")
    try:
        admission = parse_admission(document["admission"], hint)
        row = dict(document["grant"])
        first = dict(row["first"])
        first.update(scope=_scope(first["scope"]), source=SourcePin(**first["source"]))
        row.update(first=FirstOrdinaryGrant(**first),
                   stage_attempts=tuple(tuple(item) for item in row["stage_attempts"]))
        grant = NormalDeliveryGrant(**row)
        plan = ApprovedNormalDeliveryPlan(admission, grant)
        plan.assignment()
    except (KeyError, TypeError, ValueError):
        require(False, "normal_delivery_plan_original_shape")
    require(all(getattr(grant, name) is None for name in (
                "candidate_sha256", "current", "approval_sha256", "author_terminal_sha256", "candidate"))
            and raw == wire(_plan_original_document(plan, identity, installation)),
            "normal_delivery_plan_original_changed")
    return plan


def _retain_plan_original(directory, plan, identity, installation):
    raw = wire(_plan_original_document(plan, identity, installation))
    require(len(raw) <= _LIMIT, "normal_delivery_plan_original_size")
    with _handoff_directory(Path(directory)) as fd:
        try:
            _publish_private_original(fd, _PLAN_ORIGINAL, raw, prefix='.normal-plan-')
        except FileExistsError:
            pass
        require(_retained_handoff_bytes(fd, _PLAN_ORIGINAL, _LIMIT) == raw,
                "normal_delivery_plan_original_changed")


@dataclass(frozen=True)
class NativeNormalDeliveryCandidate:
    binding: GitPublicationBinding
    candidate_tree: str
    author_attempt_id: str
    author_terminal_sha256: str
    workspace_directory: tuple


@dataclass(frozen=True)
class NormalDeliveryContinuation:
    installation_sha256: str
    control_identity: AuthorityIdentity
    assignment: NativeAssignment
    claim: NativeClaim
    workspace: Path
    workspace_directory: tuple
    approved_paths: tuple
    stage_attempts: tuple
    candidate: NativeNormalDeliveryCandidate
    candidate_sha256: str
    grant_sha256: str
    control_request_id: str
    predecessor_grant_sha256: str
    receipt_sha256: str
    grant: NormalDeliveryGrant | None = None


def _candidate(plan, candidate):
    admission, first = plan.admission, plan.grant.first
    require(type(candidate) is NativeNormalDeliveryCandidate
            and type(candidate.binding) is GitPublicationBinding, "normal_delivery_candidate_unverified")
    binding = validated_git_publication_binding(asdict(candidate.binding))
    require((binding.issue, binding.issue_id, binding.scope_sha256, binding.repo, binding.base,
             binding.state, binding.integration_baseline)
            == (admission.issue_identifier, first.scope.key.issue_id, admission.assignment.scope_sha256,
                first.source.repository, first.source.branch, "independent-review", first.source.base)
            and candidate.author_attempt_id == first.attempt_id
            and candidate.workspace_directory == admission.workspace_directory,
            "normal_delivery_candidate_changed")
    require(type(candidate.candidate_tree) is str and len(candidate.candidate_tree) == 40
            and all(char in "0123456789abcdef" for char in candidate.candidate_tree),
            "normal_delivery_candidate_tree")
    pinned_sha(candidate.author_terminal_sha256)
    return digest(asdict(candidate))


def _claim(plan, claim, native_identity, now):
    old = plan.admission.assignment
    require(type(claim) is NativeClaim and claim.project == "UIF"
            and claim.attempt_id == plan.grant.first.attempt_id
            and claim.lease.fence.scope == old.scope and claim.lease.fence.source == old.source
            and claim.lease.fence.coordinator_epoch == old.expected_coordinator_epoch
            and (claim.lease.fence.authority_id, claim.lease.fence.deployment_sha256,
                 claim.lease.fence.policy_sha256, claim.lease.fence.owner_session)
            == (native_identity.authority_id, native_identity.deployment_sha256,
                native_identity.policy_sha256, native_identity.session_id)
            and native_identity.session_id == plan.grant.worker_session
            and claim.lease.expires_at > now, "normal_delivery_current_claim")


class NormalDeliveryGrantCaller(FixedOrdinaryGrantCaller):
    def _observe(self, original):
        first=original.first
        reply=self._transport.request('/v1/ordinary/delivery/original', {
            'scope':asdict(first.scope),'source':asdict(first.source),
            'control_request_id':original.request_id,
            'original_grant_sha256':digest(first.body()['grant'])},allow_absent=True)
        return None if reply is None else self._receipt(original,reply)


def bind_control_normal_delivery(*, control_uid, control_identity, native_identity,
                                 installation_sha256, transport, original_directory,
                                 read_approved_plan, pin_approved_plan, observe_candidate,
                                 observe_source, read_native_claim, verify_native_claim, clock,
                                 read_retained_plan=None, pin_retained_plan=None, observe_retained_source=None):
    """Use the existing /v1/grant CAS only for the protected owner's exact plan.

    Requests carry a locator only. Owner readers independently authenticate
    approval, candidate, source and current original claim. Lost replies use
    the existing private journal and /v1/transition/original; no reissuance.
    """
    installation = pinned_sha(installation_sha256)
    require(type(control_uid) is int and control_uid > 0
            and type(control_identity) is AuthorityIdentity and type(native_identity) is AuthorityIdentity
            and control_identity.session_id != native_identity.session_id
            and all(callable(port) for port in (read_approved_plan, pin_approved_plan, observe_candidate,
                observe_source, read_native_claim, verify_native_claim, clock)), "normal_delivery_binding")
    caller = NormalDeliveryGrantCaller(transport, control_identity=control_identity,
        installation_sha256=installation, original_directory=original_directory)

    def read_inputs(hint, *, progressing=False):
        require(os.geteuid() == control_uid and type(hint) is OrdinaryAdmissionCandidate
                and hint.project == "UIF", "normal_delivery_control_role")
        plan_reader=read_retained_plan if progressing and read_retained_plan is not None else read_approved_plan
        pin_reader=pin_retained_plan if progressing and pin_retained_plan is not None else pin_approved_plan
        source_reader=observe_retained_source if progressing and observe_retained_source is not None else observe_source
        saved = (_read_plan_original(original_directory, hint, control_identity, installation)
                 if progressing else None)
        plan = saved if saved is not None else plan_reader(hint)
        if saved is not None:
            with _handoff_directory(Path(original_directory)) as fd:
                reserved = decode(_retained_handoff_bytes(fd, _NAME, _LIMIT), limit=_LIMIT)
            require(type(reserved) is dict and type(reserved.get("body")) is dict
                    and reserved["body"].get("approval_sha256") == digest(saved.proof()),
                    "normal_delivery_plan_original_reservation")
        require(type(plan) is ApprovedNormalDeliveryPlan
                and plan.grant.candidate_sha256 is None
                and (saved is not None or digest(plan.proof()) == pinned_sha(pin_reader(hint))),
                "normal_delivery_approval")
        assignment = plan.assignment()
        require((assignment.scope.key.issue_id, assignment.scope_sha256)
                == (hint.issue_id, hint.scope_sha256), "normal_delivery_scope")
        source = source_reader(assignment.source)
        require(type(source) is CurrentOrdinarySource and source.source == assignment.source
                and (progressing or source.current_develop == assignment.source.base), "normal_delivery_source_changed")
        candidate = observe_candidate(plan)
        _candidate(plan, candidate)
        claim = (read_native_claim("UIF", hint.issue_id, False) if progressing
                 else read_native_claim("UIF", plan.grant.first.attempt_id, True))
        require(verify_native_claim(native_identity, claim) is True, "normal_delivery_claim_unverified")
        require(type(claim) is NativeClaim and claim.attempt_id in (
            assignment.attempts if progressing else (plan.grant.first.attempt_id,)),
            "normal_delivery_current_stage")
        _claim(plan, replace(claim, attempt_id=plan.grant.first.attempt_id), native_identity, clock())
        return plan, assignment, candidate, claim

    def finish(inputs, receipt, grant):
        plan, assignment, candidate, claim = inputs
        body = grant.body()
        return NormalDeliveryContinuation(installation, control_identity, assignment, claim,
            plan.admission.workspace, plan.admission.workspace_directory, plan.admission.approved_paths,
            plan.grant.stage_attempts, candidate, _candidate(plan, candidate), digest(body["grant"]),
            plan.grant.request_id, body["previous_sha256"], digest(receipt), grant)

    def advance(hint):
        # An already-reserved original is observation-only, not new admission.
        # Fresh source is required below only before the first reservation.
        try:
            with _handoff_directory(Path(original_directory)) as fd:
                _retained_handoff_bytes(fd, _NAME, _LIMIT)
        except FileNotFoundError:
            pass
        else:
            return read_original(hint)
        inputs = read_inputs(hint)
        plan, assignment, candidate, claim = inputs
        require(read_inputs(hint) == inputs, "normal_delivery_inputs_changed")
        caller.verify_enrolled_project("UIF", assignment.scope, assignment.source,
                                        assignment.expected_coordinator_epoch)
        grant = replace(plan.grant, candidate_sha256=_candidate(plan, candidate), current=claim.lease,
                        approval_sha256=digest(plan.proof()),
                        author_terminal_sha256=candidate.author_terminal_sha256, candidate=candidate)
        _retain_plan_original(original_directory, plan, control_identity, installation)
        receipt = caller._call_verified_original(grant, path="/v1/ordinary/delivery/continue")
        require(read_inputs(hint) == inputs, "normal_delivery_inputs_changed")
        return finish(inputs, receipt, grant)

    def read_original(hint):
        inputs = read_inputs(hint, progressing=True)
        plan, assignment, candidate, claim = inputs
        with _handoff_directory(Path(original_directory)) as fd:
            saved = decode(_retained_handoff_bytes(fd, _NAME, _LIMIT))
        grant = replace(plan.grant, candidate_sha256=_candidate(plan, candidate),
            current=_lease(saved["body"]["current"]), approval_sha256=digest(plan.proof()),
            author_terminal_sha256=candidate.author_terminal_sha256, candidate=candidate)
        require(grant.current.fence == claim.lease.fence, "normal_delivery_retained_fence_changed")
        expected = wire({"body": grant.body(), "control": asdict(control_identity),
                         "installation_sha256": installation})
        with _handoff_directory(Path(original_directory)) as fd:
            require(_retained_handoff_bytes(fd, _NAME, _LIMIT) == expected,
                    "normal_delivery_retained_original_changed")
        receipt = caller._observe(grant)
        require(receipt is not None, "normal_delivery_original_unconfirmed")
        require(read_inputs(hint, progressing=True) == inputs, "normal_delivery_inputs_changed")
        return finish(inputs, receipt, grant)

    advance.read_original = read_original
    return advance


def verify_normal_delivery_continuation(proof, *, admission, remote, control_identity,
                                        installation_sha256, allow_stage_progression=False):
    """Read exact Control original/current fence at every consuming boundary."""
    require(type(proof) is NormalDeliveryContinuation
            and type(admission) is WritableNativeAuthorAdmission
            and type(proof.grant) is NormalDeliveryGrant
            and proof.control_identity == control_identity
            and proof.installation_sha256 == pinned_sha(installation_sha256), "normal_delivery_native_proof")
    old, new = admission.assignment, proof.assignment
    plan = ApprovedNormalDeliveryPlan(admission, replace(proof.grant, candidate_sha256=None,
        current=None, approval_sha256=None, author_terminal_sha256=None, candidate=None))
    candidate_sha = _candidate(plan, proof.candidate)
    require(type(new) is NativeAssignment and new == plan.assignment()
            and proof.stage_attempts == tuple(zip(STATES, new.attempts))
            and (proof.workspace, proof.workspace_directory, proof.approved_paths)
            == (admission.workspace, admission.workspace_directory, admission.approved_paths)
            and proof.predecessor_grant_sha256 == old.expected_grant_sha256
            and proof.candidate_sha256 == proof.grant.candidate_sha256 == candidate_sha
            and proof.control_request_id == proof.grant.request_id
            and proof.grant.approval_sha256 == digest(plan.proof())
            and proof.grant.author_terminal_sha256 == proof.candidate.author_terminal_sha256
            and type(proof.grant.current) is Lease
            and proof.grant.current.fence == proof.claim.lease.fence
            and proof.grant_sha256 == digest(proof.grant.body()["grant"]),
            "normal_delivery_native_scope_changed")
    expected = {"grant_sha256": pinned_sha(proof.grant_sha256)}
    require(digest(expected) == proof.receipt_sha256, "normal_delivery_receipt_changed")
    observed = remote.transport.request("/v1/ordinary/delivery/read", {
        "installation_sha256": proof.installation_sha256,
        "issue_id": old.scope.key.issue_id, "control_request_id": proof.control_request_id}, allow_absent=True)
    require(observed == expected, "normal_delivery_original_unconfirmed")
    require(type(allow_stage_progression) is bool, "normal_delivery_progression_flag")
    current = (remote.read_claim("UIF", old.scope.key.issue_id, False) if allow_stage_progression
               else remote.read_claim("UIF", old.attempts[0], True))
    require(type(current) is NativeClaim and remote.verify_claim(remote.identity, current) is True
            and current.project == proof.claim.project
            and current.attempt_id in (new.attempts if allow_stage_progression else (proof.claim.attempt_id,))
            and current.lease.fence == proof.claim.lease.fence
            and current.lease.expires_at > remote.clock().timestamp(), "normal_delivery_native_claim_changed")
    _claim(plan, replace(current, attempt_id=old.attempts[0]), remote.identity, remote.clock().timestamp())
    return proof

def bind_enrolled_foo_normal_delivery_control(*, material, read_approved_plan, pin_approved_plan,
        observe_candidate, observe_source, clock, read_native_claim=None, verify_native_claim=None,
        read_retained_plan=None, pin_retained_plan=None, observe_retained_source=None):
    """Use the actual Control transport and one retained journal per issue.

    Independent approved plans can coexist under the existing Control decision
    root. Read recovery never creates a journal; no per-issue root rewrite or
    alternate issue tracker is introduced by this source.
    """
    from .stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial, _transport
    require(type(material) is FooControlMaterial
            and ((read_retained_plan is None and pin_retained_plan is None)
                 or (callable(read_retained_plan) and callable(pin_retained_plan))),
            'normal_delivery_foo_control_material')
    transport=_transport(material)
    def bind(hint, *, create):
        require(os.geteuid()==material.control_uid and type(hint) is OrdinaryAdmissionCandidate
                and hint.project=='UIF','normal_delivery_foo_control_role')
        # The immutable UUID selects custody; source/approval changes collide
        # with the existing original rather than acquiring a new journal.
        from uuid import UUID
        require(str(UUID(hint.issue_id))==hint.issue_id,'normal_delivery_foo_issue')
        name='normal-delivery-'+hint.issue_id
        directory = material.decision_root / name
        retained = not create
        if create:
            # A previous submission must not depend on a mutable fresh
            # policy head just to read its own existing journal.
            try:
                with _handoff_directory(directory) as fd:
                    _retained_handoff_bytes(fd, _NAME, _LIMIT)
            except FileNotFoundError:
                pass
            else:
                retained = True
        plan_reader = read_retained_plan if retained and read_retained_plan is not None else read_approved_plan
        pin_reader = pin_retained_plan if retained and pin_retained_plan is not None else pin_approved_plan
        saved_plan = (_read_plan_original(directory, hint, material.control_identity,
                                          material.installation_sha256) if retained else None)
        approved = saved_plan if saved_plan is not None else plan_reader(hint)
        require(type(approved) is ApprovedNormalDeliveryPlan
                and (saved_plan is not None or digest(approved.proof()) == pinned_sha(pin_reader(hint))),
                'normal_delivery_foo_approval')
        with _handoff_directory(material.decision_root) as fd:
            if create:
                try: os.mkdir(name,mode=0o700,dir_fd=fd)
                except FileExistsError: pass
                os.fsync(fd)
        observed=[None]
        def authority_current(*_):
            original=approved.admission.assignment
            value=transport.request('/v1/ordinary/delivery/current', {
                'scope':asdict(original.scope),'source':asdict(original.source),
                'original_grant_sha256':original.expected_grant_sha256})
            require(type(value) is dict and set(value)=={'project','attempt_id','lease'},
                    'normal_delivery_control_claim_reply')
            observed[0]=NativeClaim(value['project'],value['attempt_id'],_lease(value['lease']))
            return observed[0]
        def authority_verified(identity,claim):
            return identity==material.identity and claim is observed[0]
        require((read_native_claim is None)==(verify_native_claim is None),
                'normal_delivery_control_claim_binding')
        return bind_control_normal_delivery(control_uid=material.control_uid,
            control_identity=material.control_identity,native_identity=material.identity,
            installation_sha256=material.installation_sha256,transport=transport,
            original_directory=directory,read_approved_plan=read_approved_plan,
            pin_approved_plan=pin_approved_plan,observe_candidate=observe_candidate,
            observe_source=observe_source,read_native_claim=read_native_claim or authority_current,
            verify_native_claim=verify_native_claim or authority_verified,clock=clock,
            read_retained_plan=read_retained_plan,pin_retained_plan=pin_retained_plan,
            observe_retained_source=observe_retained_source)
    def advance(hint): return bind(hint,create=True)(hint)
    def read_original(hint): return bind(hint,create=False).read_original(hint)
    advance.read_original=read_original
    return advance
