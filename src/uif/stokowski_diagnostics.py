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
                  "ordinary","native-linear-owner", "probe", "accounting", "feed"})
# Only closed, bounded diagnostics. Never use this projection for admission.

_CORRELATION = ContextVar("native_diagnostic_correlation", default=(None, None))
_REFRESH_CORRELATION = ContextVar("native_refresh_correlation", default=None)
_HELD_READ_PARENT = ContextVar("held_read_parent", default=None)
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
_STAGES |= frozenset({"grant", "preservation"})
_OUTCOMES |= frozenset({"absent"})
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
    "grant_control_status_verified", "grant_control_status_refused", "grant_control_status_unavailable",
    "grant_project_verified", "grant_project_refused", "grant_project_unavailable",
    "grant_initial_original_verified", "grant_initial_original_absent", "grant_initial_original_unknown",
    "grant_original_prepublish", "grant_original_published", "grant_original_retained",
    "grant_submit", "grant_acknowledged", "grant_acknowledgement_unknown", "grant_receipt_refused",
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
_HELD_READ_REFUSALS = frozenset({
    # Closed contract-code projection for the Native/Probe held-read chain.
    # This is telemetry only: unknown Hold text remains redacted below.
    "foo_held_activity_accounting", "foo_held_activity_binding",
    "foo_held_activity_binding_changed", "foo_held_activity_changed",
    "foo_held_activity_coverage", "foo_held_activity_exclusion",
    "foo_held_activity_future", "foo_held_activity_multiple_samples", "foo_held_activity_sample",
    "foo_held_native_binding", "foo_held_native_changed",
    "foo_held_native_isolated_hold", "foo_held_native_isolated_mode",
    "foo_held_native_manager", "foo_held_native_reporter",
    "foo_held_native_retained_retries", "foo_held_native_retained_retry_row",
    "foo_held_native_retained_row", "foo_held_native_retained_slots",
    "foo_held_native_roles", "foo_held_native_roster",
    "foo_held_native_selection", "foo_held_native_unpaused", "foo_held_native_workers",
    "foo_held_probe_binding", "foo_held_probe_native",
    "foo_held_transport_activity", "foo_held_transport_capture",
    "foo_held_transport_delivery_installer", "foo_held_transport_destination",
    "foo_held_transport_enrollment", "foo_held_transport_identity",
    "foo_held_transport_native", "foo_held_transport_overlap",
    "foo_held_transport_owner", "foo_held_transport_request",
    "foo_held_transport_path", "foo_held_transport_release_scope",
    "foo_held_transport_response", "foo_held_transport_reservations", "foo_held_transport_retries",
    "foo_held_transport_roles", "foo_held_transport_size", "foo_held_transport_unresolved",
    "foo_held_capture_activity", "foo_held_capture_binding", "foo_held_capture_changed", "foo_held_capture_exclusion",
    "foo_held_capture_intent", "foo_held_capture_invocation", "foo_held_capture_operation",
    "foo_held_capture_original", "foo_held_capture_replay", "foo_held_capture_selection",
    "foo_held_capture_type", "foo_held_cutover_custody", "foo_held_cutover_original",
    "foo_held_startup_changed", "foo_held_startup_custody", "foo_held_startup_enrollment",
    "foo_held_startup_exclusion", "foo_held_startup_identity", "foo_held_startup_native",
    "foo_held_startup_operation", "foo_held_startup_original", "foo_held_startup_overlap",
    "foo_held_startup_profile", "foo_held_startup_projection", "foo_held_startup_request",
    "foo_held_startup_server", "foo_held_startup_settlements", "foo_held_startup_unverified",
    "foo_held_startup_unverified_eof",
    "foo_held_installer_activity_binding", "foo_held_installer_admission_entered",
    "foo_held_installer_artifacts", "foo_held_installer_capture",
    "foo_held_installer_binding", "foo_held_installer_capture_changed", "foo_held_installer_control",
    "foo_held_installer_coverage_changed", "foo_held_installer_epoch",
    "foo_held_installer_exclusion", "foo_held_installer_intent",
    "foo_held_installer_journal_binding", "foo_held_installer_missing_seal",
    "foo_held_installer_operation", "foo_held_installer_original",
    "foo_held_installer_overlay_journal_owners", "foo_held_installer_read_binding",
    "foo_held_installer_read_changed", "foo_held_installer_replay",
    "foo_held_installer_return", "foo_held_installer_return_activity",
    "foo_held_installer_return_changed", "foo_held_installer_return_missing",
    "foo_held_installer_return_original", "foo_held_installer_return_projection",
    "foo_held_installer_return_stale", "foo_held_installer_return_unverified",
    "foo_held_installer_startup_activity", "foo_held_installer_startup_owners",
    "foo_held_installer_stop_barrier", "foo_held_measured_directions",
    "foo_held_measured_operation", "foo_held_measured_original", "foo_held_measured_selection",
    "foo_isolated_hold_changed", "foo_isolated_hold_cold", "foo_isolated_hold_direction",
    "foo_isolated_hold_original", "foo_isolated_hold_pool", "foo_isolated_hold_pool_occupancy",
    "foo_isolated_hold_resume_scope", "foo_isolated_hold_retained_slots",
    "foo_isolated_hold_scope", "foo_isolated_hold_scoped_identity",
    "foo_isolated_hold_scoped_slots", "foo_isolated_hold_unavailable", "foo_isolated_hold_unverified",
    "foo_isolated_installer_binding", "foo_isolated_installer_changed",
    "foo_isolated_installer_direction", "foo_isolated_installer_entry",
    "foo_isolated_installer_exclusion", "foo_isolated_installer_history",
    "foo_isolated_installer_missing", "foo_isolated_installer_operation",
    "foo_isolated_startup_active", "foo_isolated_startup_binding",
    "foo_isolated_startup_changed", "foo_isolated_startup_cold",
    "foo_isolated_startup_custody", "foo_isolated_startup_native",
    "foo_isolated_startup_original", "foo_isolated_startup_overlap",
    "foo_isolated_startup_pauses", "foo_isolated_startup_profile",
    "foo_isolated_startup_readback", "foo_isolated_startup_roster",
    "foo_isolated_startup_scoped_slot", "foo_isolated_startup_selection",
    "foo_isolated_startup_settlement", "foo_isolated_startup_settlements_cold",
    "foo_held_resume_enrollment", "foo_resume_native_roster", "foo_resume_native_unpaused",
    # Feed-side contract codes that can refuse the same held evidence chain.
    "effect_reader_accounting_changed", "effect_reader_closed", "effect_reader_code",
    "effect_reader_disconnected", "effect_reader_gap", "effect_reader_ingest_accounting_unavailable",
    "effect_reader_ingest_cancelled", "effect_reader_ingest_eof",
    "effect_reader_ingest_lost_reply", "effect_reader_ingest_malformed",
    "effect_reader_ingest_unavailable", "effect_reader_ingest_unknown",
    "effect_reader_manager_unavailable", "effect_reader_restarted", "effect_reader_startup",
    "effect_reader_subject", "effect_reader_unmatched_end",
})
_WORKSPACE_REFUSALS |= _HELD_READ_REFUSALS
_REASONS |= _WORKSPACE_REFUSALS
_HELD_READ_OUTCOMES = frozenset({"observed", "eof", "timeout", "invalid_response", "hold",
                                 "authenticated", "unavailable"})
_HELD_READ_REASONS = _HELD_READ_REFUSALS | frozenset({
    "reader_refresh",
    "reader_timeout", "reader_unavailable", "evidence_missing", "response_encoding",
    "response_authentication_refused", "response_verified", "workspace_server_refused",
    "foo_accounting_owner_changed", "foo_accounting_snapshot_unavailable",
    "accounting_unix_socket", "accounting_snapshot_request", "accounting_probe_peer",
    "accounting_snapshot_cancel", "accounting_missing_coverage",
    "accounting_incomplete_coverage", "accounting_startup_pair", "accounting_bracket",
    "accounting_identity_changed", "accounting_canonical_packet",
})
_REASONS |= _HELD_READ_REASONS
_REASONS |= frozenset({
    "resume_pause_original_mismatch", "resume_pause_terminal_mismatch",
    "resume_pause_changed_mid_read", "resume_pause_expected_successor_all_paused",
    "resume_pause_roster_discrepancy", "resume_pause_eof",
    "resume_pause_invalid_response", "resume_pause_timeout",
    "resume_pause_transport", "resume_pause_overflow",
    "resume_pause_journal_unreadable",
})
_REASONS |= frozenset({
    "author_exit_no_route", "author_exit_not_invoked", "author_exit_failed",
    "author_exit_stage_hook", "author_exit_before_run", "author_exit_input_changed",
    "author_exit_input_held", "author_exit_cancelled", "author_exit_succeeded",
    "author_settlement_not_bound", "author_no_start_routing_invalid",
    "author_no_start_observation", "author_continuation_entered",
    "author_terminal_entered", "author_settlement_pending", "author_settlement_returned",
    "author_settlement_exception", "author_settlement_cancelled", "author_release_wake",
    "author_terminal_record_missing", "author_control_completion_pending",
    "author_terminal_unavailable", "author_terminal_verified", "author_release_verified",
    "author_terminal_timeout", "author_terminal_eof", "author_terminal_malformed",
    "writable_author_native_context", "writable_author_claim_changed",
    "writable_author_retained_scope", "writable_author_retained_decision",
    "writable_author_retained_admission", "writable_author_retained_fence",
    "writable_author_terminal_owner", "writable_author_terminal_not_retained",
    "writable_author_unproven_no_start", "writable_author_no_start_workspace_changed",
    "writable_author_terminal_receipt", "writable_author_terminal_scope",
    "writable_author_terminal_route", "writable_author_original_binding",
    "writable_author_release_intent", "writable_author_missing_claim",
    "writable_author_terminal_readback", "writable_author_completion_binding",
    "writable_author_terminal_owner_changed", "writable_author_shared_completion",
    "writable_author_proof_changed_before_release", "writable_author_release_realm",
    "writable_author_release_receipt", "author_terminal_no_start_binding",
    "author_terminal_no_start_changed",
})
_REASONS |= frozenset({
    "author_original_failed",
    "author_terminal_authority",
    "author_terminal_checkout_head",
    "author_terminal_checkout_moved",
    "author_terminal_claim_request",
    "author_terminal_current_fence",
    "author_terminal_index_flags",
    "author_terminal_original_binding",
    "author_terminal_original_changed",
    "author_terminal_original_custody",
    "author_terminal_original_directory",
    "author_terminal_postimage_changed",
    "author_terminal_proof_changed",
    "author_terminal_receipt_scope",
    "author_terminal_route",
    "author_terminal_staged_changes",
    "author_terminal_unapproved_diffs",
    "author_terminal_workspace_path",
    "author_terminal_workspace_receipt",
    "linear_state_compare_and_set_unavailable",
    "writable_author_bootstrap_checkout",
    "writable_author_bootstrap_claim",
    "writable_author_bootstrap_owner",
    "writable_author_original_wire",
})
_STAGES |= frozenset({"provider"})
_REASONS |= frozenset({"author_refresh_joined", "author_refresh_finished",
                       "author_refresh_absent", "author_refresh_expired"})
_REASONS |= frozenset("evidence_" + check for check in {
    "identity", "peer", "kind", "release", "request", "connect", "send", "receive",
    "empty", "decode", "schema", "request_digest", "reply_kind", "shape", "result",
    "observe", "canonical", "tracker_identity", "tracker_eligibility", "tracker_wait",
    "tracker_read", "verified",
})

_POOL_REASONS = frozenset({
    "allocation-position-conflicts-with-route-order",
    "allocation-position-invalid",
    "capacity-unproved",
    "capped-responses-assess-only",
    "capped-responses-budget-out-of-scope",
    "capped-responses-owner-budget-unconfirmed",
    "evidence-ambiguous",
    "evidence-binding-mismatch",
    "evidence-invalid",
    "evidence-missing",
    "evidence-stale",
    "exact-openrouter-offer-unproved",
    "included-only-routing-unproved",
    "independent-review-required",
    "no-admitted-route",
    "openrouter-free-model-required",
    "original-operation-reconciliation-required",
    "original-route-drift",
    "owner-paused-or-unknown",
    "pool-input-unavailable",
    "provider-not-allowlisted",
    "request-not-admitted",
    "responses-adapter-unavailable",
    "responses-explicit-included-request-required",
    "responses-grant-binding-mismatch",
    "responses-included-grant-unproved",
    "responses-typed-grant-required",
    "route-ambiguous",
    "route-invalid",
    "route-order-invalid",
    "route-out-of-scope",
    "route-unregistered",
    "sender-registry-invalid",
    "sender-unregistered",
})
_REASONS |= frozenset("provider_selection_" + r.replace("-", "_") for r in _POOL_REASONS)
_REASONS |= frozenset({
    "provider_intent_retained",
    "provider_invocation_entered",
    "provider_invocation_exception",
    "provider_invocation_refused",
    "provider_invocation_succeeded",
    "provider_invocation_unconfirmed",
    "provider_no_eligible_route",
    "provider_preparation_refused",
    "provider_receipt_retained",
    "provider_receipt_unretained",
    "provider_reservation_declined",
    "provider_reservation_exception",
    "provider_reservation_selected",
    "provider_reservations_exhausted",
    "provider_scoped_entry", "provider_capability_missing", "provider_custody_changed",
    "provider_sender_binding_mismatch",
    "provider_selection_unknown",
    "provider_snapshot_absent",
    "scan_core_ineligible",
    "scan_native_unavailable",
    "scan_project",
    "scan_reservation",
    "scan_stage",
    "scan_wrapper",
    "stock_capacity_invalid",
    "stock_class_not_current",
    "stock_no_qualified_model",
    "stock_qualification_observed",
    "stock_qualified_empty",
    "stock_refresh_invalid",
    "stock_reservation_busy",
    "stock_reservation_context_invalid",
    "stock_reservation_evidence_changed",
    "stock_reservation_refused",
    "stock_retained_selector_unavailable",
    "stock_route_collision",
    "stock_snapshot_identity_changed",
    "stock_snapshot_invalid",
    "stock_snapshot_stale",
    "stock_usage_inactive",
})


def pool_reason(reason):
    if type(reason) is str and reason in _POOL_REASONS:
        return "provider_selection_" + reason.replace("-", "_")
    return "provider_selection_unknown"


_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_SHA = re.compile(r"[0-9a-f]{64}")


@contextmanager
def held_read_parent(parent):
    """Bind one already-verified opaque parent digest to local held-read events.

    This carries no request bytes and does not create a cross-process causal
    assertion.  A receiver that lacks a verified parent simply emits without
    one; it must not guess from a distinct child request nonce.
    """
    value = parent if type(parent) is str and _SHA.fullmatch(parent) else None
    token = _HELD_READ_PARENT.set(value)
    try:
        yield
    finally:
        _HELD_READ_PARENT.reset(token)


def held_read_diagnostic(role, outcome, reason, started, *, operation=None, parent=None,
                         error=None, kind=None):
    """Emit one bounded sender/receiver held-read observation.

    ``operation`` is the SHA-256 of this endpoint's verified frame.  ``parent``
    is optional and only accepted as a SHA-256 of an independently verified
    enclosing frame.  This helper never hashes or retains caller input.
    """
    if (role not in {"native", "installer", "probe", "accounting", "feed"}
            or outcome not in _HELD_READ_OUTCOMES):
        return
    if reason not in _HELD_READ_REASONS:
        reason = "workspace_server_refused"
    if parent is None:
        record_diagnostic(role, "held_read", outcome, reason, started,
                          operation=operation, error=error, kind=kind)
    else:
        with held_read_parent(parent):
            record_diagnostic(role, "held_read", outcome, reason, started,
                              operation=operation, error=error, kind=kind)


def held_read_refusal_reason(reason):
    """Retain only a closed contract refusal in held-read diagnostics."""
    return reason if type(reason) is str and reason in _HELD_READ_REASONS else "workspace_server_refused"


@contextmanager
def diagnostic_scope(issue, attempt=None, *, assignment=False, retained=False):
    # Only the canonical issue UUID and the original attempt pin can cross the
    # read boundary. Never retain owner objects, bodies, arguments or credentials.
    try:
        issue_id = getattr(issue, "id", None)
        attempt_id = (attempt.assignment.attempts[0] if assignment
                      else getattr(attempt, "session_id", None))
        if retained:
            record = attempt.settlement_record
            attempt_id = (record["scoped_author_original"]["attempt_id"]
                          if record["issue_id"] == issue_id else None)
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


_SETTLEMENT_CHECKS = frozenset({
    "foo_paired_successor_claim", "foo_paired_successor_exclusion", "foo_paired_successor_rows", "foo_paired_successor_partition",
    "foo_paired_successor_attempt", "foo_paired_successor_admission", "foo_paired_successor_workspace",
    "foo_paired_successor_changed", "foo_bootstrap_capture_scoped_author", "foo_bootstrap_capture_workspace",
    "foo_bootstrap_capture_settlement_file", "foo_held_settlements_scoped_original",
    "foo_held_settlements_scoped_scope", "foo_held_settlements_scoped_record", "foo_held_settlements_row",
    "foo_held_settlements_rows", "foo_held_settlements_original", "foo_held_settlements_originals",
    "foo_held_settlements_reservation", "foo_held_settlements_reservations", "foo_held_settlements_inventory",
    "foo_bootstrap_settlement_directory", "foo_bootstrap_settlement_file", "foo_bootstrap_settlement_changed",
})
_REASONS |= _SETTLEMENT_CHECKS | {"scoped_slot_preserved", "paired_settlement_read_verified", "paired_settlement_read_failed"}


def terminal_refusal(error, started):
    """Map local terminal contract checks only. Never log an exception message."""
    code = error.args[0] if len(error.args) == 1 else None
    outcome, reason = "unavailable", "author_terminal_unavailable"
    if isinstance(error, TimeoutError):
        outcome, reason = "timeout", "author_terminal_timeout"
    elif isinstance(error, EOFError):
        outcome, reason = "eof", "author_terminal_eof"
    elif isinstance(error, json.JSONDecodeError) or (type(code) is str and code == "invalid_json"):
        outcome, reason = "invalid_response", "author_terminal_malformed"
    elif type(code) is str and code.startswith(("writable_author_", "author_terminal_")) and code in _REASONS:
        outcome, reason = "hold", code
    record_diagnostic("author", "terminal", outcome, reason, started, error=error)


def record_diagnostic(role, stage, outcome, reason, started, *, operation=None, parent=None,
                      error=None, kind=None):
    """Bounded local observation only. Failure here never changes an owner result."""
    try:
        if not (all(type(v) is str for v in (role,stage,outcome,reason))
                and role in _ROLES and stage in _STAGES
                and outcome in _OUTCOMES and reason in _REASONS):
            return
        issue, attempt = (_CORRELATION.get() if stage in ("provider","observer","author_admission","handoff","owner_transport","settlement","terminal","publication","deployment","linear-done","refill")
                          else (None,None))
        refresh = _REFRESH_CORRELATION.get() if stage in ("refresh", "catalogue", "author_admission") else None
        op = (operation if type(operation) is str and _SHA.fullmatch(operation)
              else refresh if type(refresh) is str and _SHA.fullmatch(refresh) else None)
        parent = (parent if type(parent) is str and _SHA.fullmatch(parent)
                  else _HELD_READ_PARENT.get() if stage == "held_read" else None)
        elapsed = min(2147483647, max(0, round((time.monotonic()-started)*1000)))
        # Only stable, local exception families. Never include text, traceback or dynamic class names.
        family = None
        if error is not None:
            family = next((label for kind, label in (
                (TimeoutError, "timeout"), (EOFError, "eof"), (json.JSONDecodeError, "malformed"),
                (PermissionError, "permission"), (FileNotFoundError, "missing"),
                (ConnectionError, "connection"), (OSError, "io"), (KeyError, "key"),
                (ValueError, "value"), (TypeError, "type"), (RuntimeError, "runtime"),
            ) if isinstance(error, kind)), "other")
        key = (role,stage,op,parent,issue,attempt,family,kind)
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
        if type(kind) is str and kind in ("scope", "issue", "source", "candidate", "candidates", "unknown"):
            event["request_kind"] = kind
        if family:
            event["exception_class"] = family
        if parent is not None:
            event["parent"] = parent
        for k,v in (("operation",op),("issue",issue),("attempt",attempt)):
            if v is not None:
                event[k]=v
        _LOG.info("%s", json.dumps(event,sort_keys=True,separators=(",",":")))
    except Exception:
        return
