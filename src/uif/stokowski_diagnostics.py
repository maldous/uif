"""Redacted observations only. No ownership or admission decisions."""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
import logging
import threading
import re
import json
import time
import secrets
from hashlib import sha256

_ROLES=frozenset({"native","review","author","assess","installer","control","publisher",
                  "ordinary","native-linear-owner"})
# Only closed, bounded diagnostics. Never use this projection for admission.

_CORRELATION = ContextVar("native_diagnostic_correlation", default=(None, None))
_REFRESH_CORRELATION = ContextVar("native_refresh_correlation", default=None)
_SEEN = OrderedDict()
_SEEN_LOCK = threading.Lock()
_LOG = logging.getLogger("uif.native.observation")
_STAGES = frozenset({"observer", "catalogue", "qualification", "refresh", "author_admission"})
_OUTCOMES = frozenset({"hold","timeout","eof","invalid_response","unavailable",
                       "authenticated","observed","empty","cancelled"})
_REASONS = frozenset({
    "reader_timeout", "reader_throttled", "reader_quarantined", "reader_unavailable",
    "evidence_missing", "reader_observed", "empty_qualification", "author_opened",
    "admission_refused", "admission_unavailable", "writable_author_already_claimed",
    "writable_author_claim_changed", "writable_author_retained_admission_exists",
    "writable_author_admission_changed", "invalid_json", "ordinary_owner_transport_timeout",
    "foo_isolation_observer_response",
    "writable_author_existing_native_original", "writable_author_retained_decision_changed",
    "reader_unmounted", "not_observed", "peer_binding_precheck",
    "account_precheck_unavailable", "account_postcheck_unavailable", "peer_binding_changed",
    "clock_invalid", "ordinary_usage_inactive", "catalogue_empty", "catalogue_complete",
    "catalogue_cancelled", "catalogue_deadline", "catalogue_eof", "catalogue_hold",
    "catalogue_response", "catalogue_transport", "empty_response", "socket_deadline",
    "socket_unavailable", "unexpected_local_failure", "transport_deadline", "response_encoding",
    "peer_identity_mismatch", "response_authentication_refused", "typed_response_refused",
    "local_identity_refused", "authenticated_refusal", "response_verified",
    "catalogue_not_fresh", "catalogue_no_matching_offer", "catalogue_ambiguous_offer",
    "qualification_observed", "account_unavailable", "account_response_invalid",
})
_STAGES |= frozenset({"handoff","eligibility","lineage","intake","admission","owner_transport",
                       "settlement","refill","publication","deployment","terminal","linear-done",
                       "preflight","apply","rollback","reconcile_apply","reconcile_rollback","resume","reconcile_resume"})
_OUTCOMES |= frozenset({"verified"})
_REASONS |= frozenset({
    "ordinary_listener_hold", "ordinary_listener_unavailable", "ordinary_recovery_hold",
    "ordinary_recovery_unavailable", "batch_candidate_not_ready", "batch_action_held",
    "batch_action_unavailable", "review_qualification_expired","review_lineage_unresolved",
    "review_sender_unenrolled", "review_input_verified", "review_custody_refused",
    "review_input_deadline", "review_input_unavailable", "review_input_invalid",
    "review_input_cancelled", "scheduler_author_pickup", "recipient_entry_verified", "worker_entered",
    "release_verified", "release_pending", "release_notice_written", "refill_wake_accepted",
    "stable-publication-deployment-probe", "stable-canonical-deployment-probe",
    "owner-attributed-destination-readback", "terminal_unresolved", "terminal_refused",
    "terminal_receipt_verified", "held_state_verified", "installer_unresolved", "installer_held",
    "foo_held_installer_admission_entered", "foo_held_cutover_custody",
    "foo_held_installer_replay", "foo_held_installer_coverage_changed",
    "settlement_guard_invalid_json", "settlement_guard_held"
})
_REASONS |= frozenset({
    "activity_type", "activity_installation", "activity_release", "activity_invocation",
    "activity_workers", "activity_writes", "activity_model_calls", "activity_effects",
    "activity_epoch", "activity_baseline", "activity_projection", "activity_settlements",
    "activity_reservations", "activity_custody",
})
_STAGES |= frozenset({"reconcile"})
_REASONS |= frozenset({
    "metadata_inbox_unreadable", "metadata_inbox_incomplete", "metadata_release_pending",
    "metadata_release_verified", "metadata_inbox_empty", "metadata_release_changed",
    "metadata_approval_refused", "metadata_heads_match", "metadata_adoption_refused",
    "metadata_plan_unreadable", "metadata_plan_selected", "metadata_source_unmatched",
    "metadata_reconcile_refused", "metadata_release_refused", "metadata_initial_refused",
    "metadata_retirement_refused", "metadata_first_refused",
    "foo_metadata_owner_stale_head", "foo_metadata_owner_stale_policy",
    "foo_metadata_owner_approval", "foo_metadata_owner_refresh_source",
    "foo_plan_adoption_source_grant", "foo_plan_adoption_stage_binding",
    "foo_plan_adoption_stage_head_conflict", "foo_plan_adoption_changed",
    "foo_writable_policy_source", "foo_writable_policy_scope",
    "workspace_absent", "workspace_peer_refused", "workspace_client_refused", "workspace_connect_pending", "workspace_eof",
    "workspace_invalid_json", "workspace_invalid_request", "workspace_local_refused",
    "workspace_read_refused", "workspace_resolve_refused", "workspace_retained",
    "workspace_scope_refused", "workspace_server_refused", "workspace_socket_error",
    "workspace_socket_timeout", "workspace_unknown",
})
_STAGES |= frozenset({"held_read", "probe_status", "install_attestation", "install_original",
                     "restart_read", "source_release", "publisher_evidence"})
_WORKSPACE_REFUSALS = frozenset({
    "foo_held_native_changed", "foo_held_transport_identity", "foo_held_transport_owner",
    "foo_held_transport_request", "foo_held_transport_exclusion", "foo_held_activity_stale",
    "foo_isolation_pause_changed", "foo_isolation_pause_owner", "foo_isolation_resume_activity",
    "foo_isolation_resume_user_stop", "foo_isolation_resume_changed", "foo_isolation_resume_entry",
    "foo_isolation_resume_replay", "foo_isolation_resume_disconnected",
    "foo_normal_source_release_original", "foo_normal_source_release_owner_changed",
    "foo_normal_source_release_request", "foo_normal_source_release_scope",
    "foo_publisher_workspace_approved_plan", "writable_foo_workspace_approved_plan",
    "writable_foo_workspace_original_scope", "ordinary_owner_transport_peer",
})
_REASONS |= _WORKSPACE_REFUSALS
_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_SHA = re.compile(r"[0-9a-f]{64}")


@contextmanager
def diagnostic_scope(issue, attempt=None, *, assignment=False):
    # Only the canonical issue UUID and the original attempt pin can cross the
    # read boundary. Never retain owner objects, bodies, arguments or credentials.
    try:
        issue_id = getattr(issue, "id", None)
        attempt_id = (attempt.assignment.attempts[0] if assignment
                      else getattr(attempt, "session_id", None))
        if type(issue_id) is not str or not _UUID.fullmatch(issue_id):
            issue_id = None
        if type(attempt_id) is not str or not _SHA.fullmatch(attempt_id):
            attempt_id = None
    except Exception:
        issue_id = attempt_id = None
    ctx = _CORRELATION.set((issue_id, attempt_id))
    try:
        yield
    finally:
        _CORRELATION.reset(ctx)


def begin_refresh_correlation():
    """Bind one opaque, local observation ID to a provider refresh attempt."""
    try:
        value = sha256(secrets.token_bytes(32)).hexdigest()
    except Exception:
        value = None
    return _REFRESH_CORRELATION.set(value)


def end_refresh_correlation(token):
    try:
        _REFRESH_CORRELATION.reset(token)
    except Exception:
        pass


def record_diagnostic(role, stage, outcome, reason, started, *, operation=None):
    """Bounded local observation only. Failure here never changes an owner result."""
    try:
        if not (all(type(v) is str for v in (role,stage,outcome,reason))
                and role in _ROLES and stage in _STAGES
                and outcome in _OUTCOMES and reason in _REASONS):
            return
        issue, attempt = (_CORRELATION.get() if stage in ("observer","author_admission","handoff","owner_transport","settlement","terminal","publication","deployment","linear-done","refill")
                          else (None,None))
        refresh = _REFRESH_CORRELATION.get() if stage in ("refresh", "catalogue") else None
        op = (operation if type(operation) is str and _SHA.fullmatch(operation)
              else refresh if type(refresh) is str and _SHA.fullmatch(refresh) else None)
        elapsed = min(2147483647, max(0, round((time.monotonic()-started)*1000)))
        key = (role,stage,op,issue,attempt)
        # Repeated reads for one original emit only state transitions. Successful
        # provider refreshes retain their own lifecycle event, even if empty.
        with _SEEN_LOCK:
            if stage not in ("refresh", "terminal", "publication", "deployment", "linear-done", "settlement", "refill", "handoff") and _SEEN.get(key) == (outcome,reason):
                return
            _SEEN[key] = (outcome,reason)
            _SEEN.move_to_end(key)
            if len(_SEEN)>128:
                _SEEN.popitem(last=False)
        event = {"event":"native_observation","role":role,"stage":stage,
                 "outcome":outcome,"reason":reason,"elapsed_ms":elapsed}
        for k,v in (("operation",op),("issue",issue),("attempt",attempt)):
            if v is not None:
                event[k]=v
        _LOG.info("%s", json.dumps(event,sort_keys=True,separators=(",",":")))
    except Exception:
        return
