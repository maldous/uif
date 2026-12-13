"""Control disposition for a retained, expired first Author reservation.

No live inlet. The local receiver still needs an enrolled expired-original
reader and a scoped atomic stop action. A live Author result cannot enter here.
"""
from dataclasses import asdict, dataclass, replace

from .effect_authority import Completion, Lease, ObserverIdentity, _lease_reply, pinned_sha, wire_seconds
from .handoff_store import decode, digest, require, wire
from .quota_handoff import token
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_cloudflare.ordinary_control_launch import ControlLaunchBinding, verify_control_authority
from .stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
from .stokowski_cloudflare.remote_authority import AuthorityUnavailable, UnixAuthorityTransport, _lease, _receipt
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_control_normal_delivery import ApprovedNormalDeliveryPlan
from .stokowski_foo_enrolled_workspace_freeze import EnrolledWriterWorkspace, enrolled_writer_record
from .stokowski_writable_author_runtime import author_admission_record, author_no_start_record


@dataclass(frozen=True)
class RetainedAuthorReservation:
    """Authority's current row joined to its immutable generation and grant."""
    claim: NativeClaim
    state: str
    claim_request_id: str
    grant_sha256: str


@dataclass(frozen=True)
class NativeAuthorNoStart:
    """Native's exact retained bytes and positive provider-owner observation."""
    claim_request_id: str
    admission_original: bytes
    no_start_original: bytes
    provider_sent: bool
    launch_count: int


@dataclass(frozen=True)
class AuthorWorkspaceQuiescence:
    observer: ObserverIdentity
    writer: EnrolledWriterWorkspace
    workspace_sha256: str


def _original_lease(binding, first, request, grant_sha):
    transport = binding.transport
    grant = transport.request("/v1/ordinary/delivery/initial-original",
                              {"original": first.body()}, allow_absent=True)
    require(grant == {"grant_sha256": grant_sha}, "stopped_author_grant_original")
    raw = transport.request("/v1/transition/original", {
        "installation_sha256": binding.installation_sha256,
        "session_id": binding.identity.session_id, "request_id": request.request_id})
    try:
        receipt = _lease_reply(request, _receipt(raw))
    except (TypeError, KeyError):
        require(False, "stopped_author_claim_original")
    require(wire(raw) == wire(asdict(receipt)), "stopped_author_claim_original")
    return receipt.lease


def _no_start(admission, fence, request_id, admission_pin, native, quiet, observer):
    require(type(native) is NativeAuthorNoStart and native.claim_request_id == request_id
            and native.provider_sent is False and type(native.launch_count) is int
            and native.launch_count == 0, "stopped_author_no_start")
    saved = decode(native.admission_original)
    baseline = pinned_sha(saved.get("baseline_sha256"))
    require(native.admission_original == wire(author_admission_record(admission, fence, baseline))
            and digest(saved) == admission_pin, "stopped_author_admission_original")
    proof = decode(native.no_start_original)
    require(native.no_start_original == wire(author_no_start_record(
        admission, fence, baseline, proof.get("no_start"))), "stopped_author_no_start_original")
    require(type(quiet) is AuthorWorkspaceQuiescence and quiet.observer == observer
            and quiet.workspace_sha256 == baseline, "stopped_author_workspace_observer")
    writer = enrolled_writer_record(quiet.writer, admission.workspace,
                                    admission.workspace_directory, admission_pin)
    require(quiet.writer.quiescent is True, "stopped_author_workspace_busy")
    return digest(proof), digest({"observer": asdict(observer), "writer": writer,
                                  "workspace_sha256": baseline, "quiescent": True})


def bind_stopped_author_control(*, binding, read_retained_plan, read_current_original,
                                read_native_no_start, workspace_observer, read_quiescence,
                                submit_stopped, clock, expected_fence_sha256=None):
    """Bind authenticated owner ports once. Callers provide only original locators.

    The authority must recheck the current lease, grant, originals, independent
    evidence and effect exclusions atomically at submit_stopped. Only its
    original transition readback can confirm completion. Control never releases.
    """
    require(type(binding) is ControlLaunchBinding and type(binding.transport) is UnixAuthorityTransport
            and type(workspace_observer) is ObserverIdentity
            and len({binding.identity.session_id, binding.control_identity.session_id,
                     workspace_observer.session_id}) == 3
            and replace(binding.identity, session_id=binding.control_identity.session_id)
            == binding.control_identity
            and all(callable(fn) for fn in (read_retained_plan, read_current_original,
                read_native_no_start, read_quiescence, submit_stopped, clock))
            and read_native_no_start is not read_quiescence, "stopped_author_binding")

    fence_pin = None if expected_fence_sha256 is None else pinned_sha(expected_fence_sha256)

    def capture(hint, attempt, request_id, admission_pin):
        verify_control_authority(binding)
        plan = read_retained_plan(hint)
        require(type(plan) is ApprovedNormalDeliveryPlan, "stopped_author_plan")
        plan.assignment()
        admission, first = plan.admission, plan.grant.first
        assignment = admission.assignment
        request = assignment.claim(binding.identity)
        require(type(first) is FirstOrdinaryGrant and plan.grant.candidate_sha256 is None
                and (assignment.scope.key.issue_id, assignment.scope_sha256) == (hint.issue_id, hint.scope_sha256)
                and admission.workspace == binding.workspace_roots[hint.project] / admission.issue_identifier
                and first.worker_session == binding.identity.session_id and first.attempt_id == attempt
                and request.request_id == request_id
                and request.expected_coordinator_epoch == binding.expected_coordinator_epoch,
                "stopped_author_scope")
        grant_sha = pinned_sha(assignment.expected_grant_sha256)
        original = _original_lease(binding, first, request, grant_sha)
        require(fence_pin is None or digest(asdict(original.fence)) == fence_pin,
                "stopped_author_original_fence")
        native = read_native_no_start(attempt, request_id)
        quiet = read_quiescence(admission_pin)
        before, workspace = _no_start(admission, original.fence, request_id, admission_pin,
                                      native, quiet, workspace_observer)
        held = read_current_original(hint)
        require(type(held) is RetainedAuthorReservation and held.state == "active"
                and (held.claim_request_id, held.grant_sha256) == (request_id, grant_sha)
                and type(held.claim) is NativeClaim and type(held.claim.lease) is Lease
                and (held.claim.project, held.claim.attempt_id) == (hint.project, attempt)
                and held.claim.lease.fence == original.fence
                and 0 < original.expires_at <= held.claim.lease.expires_at <= first.valid_until
                and held.claim.lease.expires_at <= wire_seconds(clock()), "stopped_author_current_original")
        return held.claim.lease, {
            "schema": "uif.claimed-author-stopped-completion/1", "disposition": "stopped-before-author",
            "fence": asdict(original.fence), "attempt_id": attempt, "claim_request_id": request_id,
            "grant_sha256": grant_sha, "admission_original_sha256": admission_pin,
            "before_author_evidence_sha256": before, "workspace_quiescence_sha256": workspace,
        }

    def process(hint, attempt_id, claim_request_id, admission_original_sha256):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project in binding.projects,
                "stopped_author_hint")
        locator = hint, token(attempt_id), pinned_sha(claim_request_id), pinned_sha(admission_original_sha256)
        lease, stopped = capture(*locator)
        # A change in evidence cannot select another operation for this fence.
        operation = digest({"schema": stopped["schema"], "fence": stopped["fence"]})
        lookup = {"installation_sha256": binding.installation_sha256,
                  "session_id": binding.control_identity.session_id, "request_id": operation}

        def observe():
            return binding.transport.request("/v1/transition/original", lookup, allow_absent=True)

        observed = observe()
        require(capture(*locator) == (lease, stopped), "stopped_author_evidence_changed")
        if observed is None:
            intent = wire({**lookup, "lease": asdict(lease), "stopped_predecessor": stopped})
            reserved = _retain_handoff_original(binding.decision_root, operation + ".completion", intent, 16384)
            if reserved.created:
                try:
                    submit_stopped(operation, lease, wire(stopped))
                except (AuthorityUnavailable, OSError):
                    pass  # Reconcile the one retained intent, never repeat it.
            observed = observe()
        expected = {"fence": stopped["fence"], "accepted": False, "receipt_sha256": digest(stopped)}
        require(wire(observed) == wire({"completion": expected}), "stopped_author_receipt_unconfirmed")
        require(capture(*locator) == (lease, stopped), "stopped_author_evidence_changed")
        row = observed["completion"]
        return stopped, Completion(lease.fence, row["accepted"], row["receipt_sha256"])

    return process

def bind_enrolled_stopped_author_control(*, binding, read_retained_plan, read_native_no_start,
                                         workspace_observer, read_quiescence, clock, expected_fence_sha256=None):
    """Use the enrolled Control Unix transport for both scoped Authority actions."""
    transport = binding.transport

    def read_current(hint):
        raw = transport.request("/v1/ordinary/delivery/stopped-author/read", asdict(hint))
        require(type(raw) is dict and set(raw) == {"claim", "state", "claim_request_id", "grant_sha256"}
                and type(raw["claim"]) is dict and set(raw["claim"]) == {"project", "attempt_id", "lease"},
                "stopped_author_current_reply")
        claim = raw["claim"]
        try:
            value = RetainedAuthorReservation(NativeClaim(token(claim["project"]), token(claim["attempt_id"]),
                _lease(claim["lease"])), raw["state"], pinned_sha(raw["claim_request_id"]),
                pinned_sha(raw["grant_sha256"]))
        except (KeyError, TypeError):
            require(False, "stopped_author_current_reply")
        require(value.state == "active" and wire(asdict(value)) == wire(raw), "stopped_author_current_reply")
        return value

    def submit(operation, lease, stopped):
        transport.request("/v1/ordinary/delivery/stopped-author/attest", {
            "installation_sha256": binding.installation_sha256,
            "session_id": binding.control_identity.session_id,
            "request_id": operation, "lease": asdict(lease),
            "stopped_predecessor": decode(stopped),
        })

    return bind_stopped_author_control(binding=binding, read_retained_plan=read_retained_plan,
        read_current_original=read_current, read_native_no_start=read_native_no_start,
        workspace_observer=workspace_observer, read_quiescence=read_quiescence,
        submit_stopped=submit, clock=clock, expected_fence_sha256=expected_fence_sha256)
