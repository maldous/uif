"""Checkpoint-aware planned-stop transaction for the enrolled Foo installer.

The owner supplies its existing exclusive installer lock, independently pinned
selection, and fixed unit operations. This module exposes no root CLI, accepts
no remote commands, and does not treat a checkpoint as authorization.
"""
from hashlib import sha256
import json

try:
    from .verify_retained_cutover_checkpoint import (
        CheckpointMismatch, retained_installer_preflight, retained_rows, verify_checkpoint,
    )
except ImportError:  # isolated protected receiver loads pinned sibling modules
    from verify_retained_cutover_checkpoint import (
        CheckpointMismatch, retained_installer_preflight, retained_rows, verify_checkpoint,
    )


UNIT = "stokowski-foo.service"
# Do not reuse operation IDs from the zero-row installer.
SCHEMA = "uif.foo-retained-cutover-intent/1"


def _require(condition, message):
    if not condition:
        raise CheckpointMismatch(message)


def _digest(value):
    return sha256(value).hexdigest()


def commit_retained_cutover(owner, *, selection, protected_selection_pin):
    """Select using a frozen running preimage and distinct stopped readback.

    The protected adapter owns all systemd and filesystem effects. Its
    per-original journal is create-only, and restart after an unknown intent
    requires reconciliation, not replay. Each unit plan is a full ordered
    configuration closure, including the prior late overrides. A closure
    readback is not implied by a successful reload or start.
    """
    with owner.selector_lock(UNIT):
        _require(owner.verify_selection(selection, protected_selection_pin) is True,
                 "enrolled installer selection unavailable")
        _require(_digest(selection) == protected_selection_pin, "selection pin differs")
        chosen = json.loads(selection)
        _require(type(chosen) is dict and chosen.get("schema") == "uif.retained-cutover-selection/4",
                 "checkpoint-aware installer requires protected effective configuration pins")
        original = protected_selection_pin
        _require(owner.read_intent(original) is None,
                 "original cutover already exists; reconcile instead of replay")
        before = owner.running_predecessor()
        checkpoint = owner.read_checkpoint(chosen["checkpoint_sha256"])
        state = owner.scheduler_snapshot()
        proof = retained_installer_preflight(
            checkpoint=checkpoint, checkpoint_pin=chosen["checkpoint_sha256"],
            live_before=state, manager_before=before,
            original_read=owner.read_original, guard_pool=owner.guard_pool(),
            selection=selection, expected_selection_pin=protected_selection_pin,
        )
        # Verify protected exact runtime/launcher/startup bytes and both
        # independently reviewed effective configuration closures together.
        predecessor, candidate, rollback = owner.verify_plan(chosen, before)
        _require((predecessor, candidate, rollback) == (chosen["prior_configuration_sha256"],
                  chosen["target_configuration_sha256"], chosen["rollback_configuration_sha256"])
                 and owner.effective_configuration() == predecessor,
                 "effective predecessor configuration differs")
        intent = dict(schema=SCHEMA, selection_sha256=original,
                      predecessor_invocation=before["InvocationID"],
                      checkpoint_sha256=proof["checkpoint_sha256"],
                      prior_configuration_sha256=predecessor,
                      target_configuration_sha256=candidate,
                      rollback_configuration_sha256=rollback,
                      prior_selector_sha256=chosen["prior_selector_sha256"],
                      target_selector_sha256=chosen["target_selector_sha256"],
                      stopped_timeline=owner.predecessor_timeline(),
                      retained_rows=retained_rows(state),
                      paused_projects=sorted(p["name"] for p in state["pool"]["projects"]))

        def originals_snapshot():
            verify_checkpoint(checkpoint, expected_sha256=proof["checkpoint_sha256"],
                              manager=before, live_state=state,
                              read_live_original=owner.read_original)
            pool = owner.guard_pool()
            _require(pool == {"occupied": 0, "queued": 0},
                     "Guard Pool changed during cutover")

        owner.prepare_control_activation(chosen)
        originals_snapshot()
        _require(owner.running_predecessor() == before
                 and retained_rows(owner.scheduler_snapshot()) == retained_rows(state),
                 "predecessor changed before planned stop")
        owner.create_intent(original, intent)

        try:
            owner.stop_predecessor(before["InvocationID"])
            _require(owner.stopped_predecessor(before["InvocationID"]) is True,
                     "stopped predecessor not verified")
            # The scheduler is stopped. Re-read the originals from their
            # existing custody, not from the archive or a new scheduler.
            originals_snapshot()
            owner.select_configuration(original, predecessor, candidate)
            _require(owner.effective_configuration() == candidate,
                     "candidate shadowed or manager readback differs")
            owner.activate_control_startup(original, chosen)
            owner.start_candidate(original, candidate)
            live = owner.verify_paused_candidate(original, chosen)
            _require(type(live) is str and live and live != before["InvocationID"],
                     "candidate startup not verified")
            originals_snapshot()
            _require(owner.effective_configuration() == candidate,
                     "effective candidate changed after startup")
        except Exception as failure:
            # Must reconcile reality before any stop/start. If a foreign
            # invocation or unexplained file is found, leave the intent open.
            if owner.reconcile_for_rollback(original, intent) is not True:
                raise CheckpointMismatch("original cutover effects uncertain; reconcile") from failure
            owner.rollback_configuration(original, candidate, predecessor, rollback)
            originals_snapshot()
            _require(owner.effective_configuration() == rollback
                     and owner.verify_paused_rollback(original, chosen) is True,
                     "rollback not verified; original remains open")
            disposition = owner.rollback_disposition()
            _require(disposition in {"rolled_back", "local_parked_control_retained"},
                     "rollback outcome unverified")
            owner.record_terminal(original, disposition)
            if disposition == "local_parked_control_retained":
                raise CheckpointMismatch("candidate failed; local paused rollback, Control retained replacement") from failure
            raise CheckpointMismatch("candidate failed; exact paused rollback verified") from failure

        owner.record_terminal(original, "installed_paused")
        return {"disposition": "installed_paused", "invocation": live,
                "selection_sha256": original, "checkpoint_sha256": proof["checkpoint_sha256"],
                "settling": proof["settling"], "held_retries": proof["held_retries"]}
