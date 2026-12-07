"""Bind the retained transaction to Foo's enrolled installer owner seam."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os


if __package__:
    from . import guarded_service_upgrade as guard
    from .apply_retained_unit_configuration import UnitDiskCustody
    from .commit_retained_cutover import SCHEMA, UNIT, commit_retained_cutover
    from .foo_retained_manager import RetainedFooManager
    from .plan_retained_unit_configuration import NORMAL, _pin
    from .verify_retained_cutover_checkpoint import verify_checkpoint
else:
    import guarded_service_upgrade as guard
    from apply_retained_unit_configuration import UnitDiskCustody
    from commit_retained_cutover import SCHEMA, UNIT, commit_retained_cutover
    from foo_retained_manager import RetainedFooManager
    from plan_retained_unit_configuration import NORMAL, _pin
    from verify_retained_cutover_checkpoint import verify_checkpoint


class InstalledRetainedOwner:
    """Compose fixed Foo effects with the independently selected owner inputs.

    The protected resolver supplies read-only checkpoint/original reads, durable
    journal with create-only semantics, exact release closure verification and
    the enrolled guard probe. Request arguments cannot choose any of them.
    """

    def __init__(self, protection):
        self.protection = protection
        self._locked = False
        self.disk = UnitDiskCustody(lambda: self._locked)
        self.manager = RetainedFooManager(self.disk, custody_held=lambda: self._locked)
        self.prior = self.stage = self.recovered = None
        self.before = self.started = self.rollback_started = None
        self.requested_start = False
        self.failed_stage = None
        self.control_outcome = "not_attempted"

    @contextmanager
    def selector_lock(self, unit):
        guard.require(unit == UNIT and not self._locked, "retained unit lock scope")
        with guard.selector_lock(shared=False):
            self._locked = True
            try:
                yield
            finally:
                self._locked = False

    def verify_selection(self, selection, pin):
        return self._locked and self.protection.verify_independent_selection(selection, pin) is True

    def read_intent(self, original):
        return self.protection.read_intent(original)

    def create_intent(self, original, intent):
        return self.protection.create_intent_once(original, intent)

    def record_terminal(self, original, disposition):
        return self.protection.record_terminal_once(original, disposition)

    def read_checkpoint(self, pin):
        return self.protection.read_checkpoint(pin)

    def read_original(self, leaf):
        return self.protection.read_held_original(leaf)

    def guard_pool(self):
        return self.protection.read_independent_guard_pool()

    def scheduler_snapshot(self):
        return self.protection.read_scheduler()

    def running_predecessor(self):
        now = self.manager._current()
        guard.require((now["ActiveState"], now["SubState"]) == ("active", "running"),
                      "incumbent not running")
        if self.before is None:
            self.before = now
        guard.require(now == self.before, "incumbent changed")
        return {"MainPID": str(now["MainPID"]), "InvocationID": now["InvocationID"],
                "ActiveState": now["ActiveState"]}

    def predecessor_timeline(self):
        return {k: self.before[k] for k in ("InvocationID", "MainPID", "BootID", "ControlGroup",
                                            "ExecMainStartTimestampMonotonic", "NRestarts")}

    def _bind_plans(self, plans):
        forward, reverse, old_argv, new_argv, rollback_argv = plans
        self.forward, self.reverse = forward, reverse
        self.prior = (_pin(forward["rollback"])[1], old_argv)
        self.stage = (_pin(forward["candidate"])[1], new_argv)
        self.recovered = (_pin(reverse["candidate"])[1], rollback_argv)
        self.expected = self.prior
        return self.prior[0], self.stage[0], self.recovered[0]

    def verify_plan(self, chosen, before):
        disk = self.disk.snapshot()
        plans = self.protection.verify_release_closure(chosen, disk)
        forward, reverse, *_ = plans
        guard.require(self.before["InvocationID"] == before["InvocationID"]
                      and forward["rollback"] == reverse["rollback"] == disk,
                      "retained rollback preimage differs")
        return self._bind_plans(plans)

    def effective_configuration(self):
        return self.manager.effective_pin(self.expected[1])

    def stop_predecessor(self, invocation):
        guard.require(self.before["InvocationID"] == invocation
                      and self.effective_configuration() == self.prior[0],
                      "retained predecessor differs before stop")
        self.manager.stop_exact(self.before)

    def stopped_predecessor(self, invocation):
        return (invocation == self.before["InvocationID"]
                and bool(self.manager.stopped_original(self.before)))

    def select_configuration(self, original, prior, candidate):
        guard.require((prior, candidate) == (self.prior[0], self.stage[0])
                      and self.protection.read_intent(original) is not None,
                      "retained selection has no matching intent")
        self.manager.stopped_original(self.before)
        self.disk.apply(self.forward, prior_pin=prior, target_pin=candidate)
        self.protection.select_commissioned_selector(rollback=False)
        self.manager.reload_stopped(self.before, argv=self.stage[1], expected_pin=candidate)
        self.expected = self.stage

    def prepare_control_activation(self, selected):
        self.protection.verify_control_mount(selected)

    def activate_control_startup(self, original, selected):
        stopped = self.manager.stopped_original(self.before)
        guard.require(self.effective_configuration() == self.stage[0],
                      "Control handoff manager selection differs")
        self.protection.activate_selected(original, stopped, selected)
        guard.require(self.manager._current() == stopped
                      and self.effective_configuration() == self.stage[0],
                      "Control handoff changed paused manager")

    def start_candidate(self, original, candidate):
        guard.require(candidate == self.stage[0] and self.protection.read_intent(original) is not None,
                      "retained candidate has no matching intent")
        self.protection.verify_commissioned_selector(rollback=False)
        guard.require(self.protection.control_disposition()["outcome"] == "replacement_bound",
                      "new stage not authenticated for Native startup")
        self.protection.record_phase_once("candidate-start")
        self.requested_start = True
        self.started = self.manager.start_exact(self.before, argv=self.stage[1], expected_pin=candidate)

    def _read_paused(self, manager, selected):
        guard.require(self.manager._current() == manager, "manager moved during paused startup")
        guard.require(self.protection.verify_paused_scheduler(selected) is True,
                      "retained scheduler holds not verified")
        guard.require(self.manager._current() == manager, "manager moved during paused startup")

    def verify_paused_candidate(self, original, selected):
        self.protection.wait_for_application(lambda: self.manager._current() == self.started, selected,
                                             require_listeners=True)
        self._read_paused(self.started, selected)
        result = self.protection.read_enrolled_native_listeners(self.started["MainPID"], selected)
        guard.require(type(result) is dict and result["native_pid"] == self.started["MainPID"]
                      and result["guard_source"] in ("result", "exact_absent")
                      and result["review_pool"] == "exact_retained_preparation"
                      and result["request_sha256"] == selected["native_read_request_sha256"],
                      "enrolled Native listeners unverified")
        self._read_paused(self.started, selected)
        return self.started["InvocationID"]

    def reconcile_for_rollback(self, original, intent):
        if self.protection.read_intent(original) != intent:
            return False
        verdict = self.protection.control_disposition()
        self.control_outcome = verdict["outcome"]
        if self.control_outcome not in ("not_attempted", "prior_without_submission_record", "replacement_bound"):
            return False
        now = self.manager._current()
        if self.started is None and self.requested_start and now["ActiveState"] == "active":
            try:
                self.started = self.manager.observe_started(self.before, argv=self.stage[1],
                                                            expected_pin=self.stage[0])
            except (ValueError, OSError):
                return False
        if self.started is not None:
            return now == self.started and self.effective_configuration() == self.stage[0]
        try:
            self.manager.stopped_original(self.before)
        except (ValueError, OSError):
            if not self.requested_start:
                return False
            try:
                self.failed_stage = self.manager.observe_failed_start(self.before, argv=self.stage[1],
                                                                      expected_pin=self.stage[0])
            except (ValueError, OSError):
                return False
        return True

    def rollback_configuration(self, original, candidate, prior, recovery):
        guard.require((candidate, prior, recovery) == (self.stage[0], self.prior[0], self.recovered[0])
                      and self.protection.read_intent(original) is not None,
                      "retained rollback original differs")
        stopped_from = self.started or self.failed_stage or self.before
        if self.started is not None:
            self.manager.stop_exact(self.started)
        self.manager.stopped_original(stopped_from)
        disk = self.disk.snapshot()
        before = self.forward["rollback"]
        intermediate = {**before, NORMAL: self.forward["candidate"][NORMAL]}
        guard.require(disk in (before, intermediate, self.forward["candidate"], self.reverse["candidate"]),
                      "foreign unit files; do not reverse selector")
        self.protection.select_commissioned_selector(rollback=True)
        if disk != self.reverse["candidate"]:
            self.disk.apply(self.forward, prior_pin=prior, target_pin=candidate, rollback=True)
            self.disk.apply(self.reverse, prior_pin=prior, target_pin=recovery)
        self.manager.reload_stopped(stopped_from, argv=self.recovered[1], expected_pin=recovery)
        self.expected = self.recovered
        self.protection.verify_commissioned_selector(rollback=True)
        self.protection.record_phase_once("rollback-start", witness={k: stopped_from[k] for k in (
            "InvocationID", "MainPID", "BootID", "ControlGroup", "ExecMainStartTimestampMonotonic", "NRestarts")})
        self.rollback_started = self.manager.start_exact(stopped_from, argv=self.recovered[1],
                                                         expected_pin=recovery)

    def reconcile_rollback_start(self):
        self.protection.verify_commissioned_selector(rollback=True)
        self.expected = self.recovered
        record = self.protection.phase_record("rollback-start")
        witness = record["witness"]
        now = self.manager._current()
        if now["ActiveState"] == "active":
            self.rollback_started = self.manager.observe_started(
                witness, argv=self.recovered[1], expected_pin=self.recovered[0])
            return
        # No replay after an actual start. Under the exclusive lock require
        # the previous stopped manager history and job-idle witness to match
        # exactly, which also rejects a quick fail-before-observation.
        guard.require(not self.protection.phase("rollback-resume"),
                      "rollback recovery already requested")
        self.manager.stopped_original(witness)
        guard.require(self.effective_configuration() == self.recovered[0], "rollback config differs")
        self.protection.record_phase_once("rollback-resume", witness=witness)
        self.rollback_started = self.manager.start_exact(witness, argv=self.recovered[1],
                                                         expected_pin=self.recovered[0])

    def rollback_disposition(self):
        return ("local_parked_control_retained" if self.control_outcome == "replacement_bound"
                else "rolled_back")

    def verify_paused_rollback(self, original, selected):
        self.protection.wait_for_application(lambda: self.manager._current() == self.rollback_started, selected,
                                             require_listeners=False)
        self._read_paused(self.rollback_started, selected)
        return True


def _commit_from_trusted_owner(resolve_protected_original):
    """Fixed no-request owner seam, like the existing normal upgrade receiver."""
    guard.require(os.getresuid() == (0, 0, 0), "retained installer requires enrolled root carrier")
    protection, raw, pin = resolve_protected_original()
    guard.require(type(raw) is bytes and 0 < len(raw) <= guard.MAX_RECORD
                  and guard.hash_pin(pin) and sha256(raw).hexdigest() == pin,
                  "unselected retained original")
    return commit_retained_cutover(InstalledRetainedOwner(protection), selection=raw,
                                   protected_selection_pin=pin)


def _reconcile_from_trusted_owner(resolve_protected_original):
    """Same-original, rollback-only recovery after a carrier lost its reply."""
    guard.require(os.getresuid() == (0, 0, 0), "retained recovery requires enrolled root carrier")
    protection, raw, pin = resolve_protected_original()
    guard.require(type(raw) is bytes and 0 < len(raw) <= guard.MAX_RECORD
                  and guard.hash_pin(pin) and sha256(raw).hexdigest() == pin,
                  "unselected retained recovery original")
    owner = InstalledRetainedOwner(protection)
    with owner.selector_lock(UNIT):
        guard.require(owner.verify_selection(raw, pin), "retained owner selection not verified")
        completed = protection.terminal()
        if completed is not None:
            guard.require(completed["selection_sha256"] == pin, "different retained terminal")
            return completed
        intent = owner.read_intent(pin)
        plan = json.loads(raw)
        guard.require(type(intent) is dict and intent.get("schema") == SCHEMA
                      and intent.get("selection_sha256") == pin
                      and intent.get("predecessor_invocation") == plan["prior_invocation"]
                      and intent.get("checkpoint_sha256") == plan["checkpoint_sha256"],
                      "no matching retained intent for reconciliation")
        owner.before = intent["stopped_timeline"]
        guard.require(owner.before["InvocationID"] == plan["prior_invocation"], "retained predecessor differs")
        receipts = owner._bind_plans(protection.verify_release_closure(plan, owner.disk.snapshot(), recovering=True))
        guard.require(receipts == (plan["prior_configuration_sha256"], plan["target_configuration_sha256"],
                                  plan["rollback_configuration_sha256"]),
                      "recovery configuration differs from protected original")
        cp = owner.read_checkpoint(plan["checkpoint_sha256"])
        captured = {"ActiveState": "active", "InvocationID": owner.before["InvocationID"],
                    "MainPID": str(owner.before["MainPID"])}
        historic = {**intent["retained_rows"], "pool": {
            "projects": [{"name": name, "paused": True} for name in intent["paused_projects"]],
            "global_running": 0}, "counts": {"queued": 0}, "queued": []}

        def verify_originals():
            verify_checkpoint(cp, expected_sha256=plan["checkpoint_sha256"], manager=captured,
                              live_state=historic, read_live_original=owner.read_original)
            guard.require(owner.guard_pool() == {"occupied": 0, "queued": 0},
                          "Guard Pool not empty during retained recovery")

        verify_originals()
        now = owner.manager._current()
        if protection.phase("rollback-start"):
            # A previous recovery might have started it. Read back only;
            # an uncertain or failed rollback is never started a second time.
            owner.reconcile_rollback_start()
            owner.verify_paused_rollback(pin, plan)
            control = protection.control_disposition()
            owner.control_outcome = control["outcome"]
            guard.require(owner.control_outcome in ("not_attempted", "prior_without_submission_record",
                                                    "replacement_bound"), "Control rollback authority unresolved")
            status = owner.rollback_disposition()
        elif now["ActiveState"] == "active" and now["InvocationID"] == owner.before["InvocationID"]:
            guard.require(owner.effective_configuration() == owner.prior[0], "live predecessor changed")
            owner._read_paused(now, plan)
            status = "incumbent_preserved"
        else:
            owner.requested_start = protection.phase("candidate-start")
            if owner.requested_start:
                owner.expected = owner.stage
            guard.require(owner.reconcile_for_rollback(pin, intent),
                          "same-original effects uncertain; no second start")
            owner.rollback_configuration(pin, owner.stage[0], owner.prior[0], owner.recovered[0])
            owner.verify_paused_rollback(pin, plan)
            status = owner.rollback_disposition()
        verify_originals()
        owner.record_terminal(pin, status)
        return {"selection_sha256": pin, "disposition": status}
