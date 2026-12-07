"""Bind the retained transaction to Foo's enrolled installer owner seam."""
from contextlib import contextmanager
from hashlib import sha256
import os

if __package__:
    from . import guarded_service_upgrade as guard
    from .apply_retained_unit_configuration import UnitDiskCustody
    from .commit_retained_cutover import UNIT, commit_retained_cutover
    from .foo_retained_manager import RetainedFooManager
    from .plan_retained_unit_configuration import _pin
else:
    import guarded_service_upgrade as guard
    from apply_retained_unit_configuration import UnitDiskCustody
    from commit_retained_cutover import UNIT, commit_retained_cutover
    from foo_retained_manager import RetainedFooManager
    from plan_retained_unit_configuration import _pin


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

    def verify_plan(self, chosen, before):
        forward, reverse, old_argv, new_argv, rollback_argv = self.protection.verify_release_closure(chosen, self.disk.snapshot())
        guard.require(self.before["InvocationID"] == before["InvocationID"]
                      and forward["rollback"] == reverse["rollback"] == self.disk.snapshot(),
                      "retained rollback preimage differs")
        self.forward, self.reverse = forward, reverse
        self.prior = (_pin(forward["rollback"])[1], old_argv)
        self.stage = (_pin(forward["candidate"])[1], new_argv)
        self.recovered = (_pin(reverse["candidate"])[1], rollback_argv)
        self.expected = self.prior
        return self.prior[0], self.stage[0], self.recovered[0]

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

    def start_candidate(self, original, candidate):
        guard.require(candidate == self.stage[0] and self.protection.read_intent(original) is not None,
                      "retained candidate has no matching intent")
        self.requested_start = True
        self.started = self.manager.start_exact(self.before, argv=self.stage[1], expected_pin=candidate)

    def _read_paused(self, manager, selected):
        guard.require(self.manager._current() == manager, "manager moved during paused startup")
        guard.require(self.protection.verify_paused_scheduler(selected) is True,
                      "retained scheduler holds not verified")
        guard.require(self.manager._current() == manager, "manager moved during paused startup")

    def verify_paused_candidate(self, original, selected):
        self.protection.wait_for_application(lambda: self.manager._current() == self.started,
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
            return False
        return True

    def rollback_configuration(self, original, candidate, prior, recovery):
        guard.require((candidate, prior, recovery) == (self.stage[0], self.prior[0], self.recovered[0])
                      and self.protection.read_intent(original) is not None,
                      "retained rollback original differs")
        stopped_from = self.started or self.before
        if self.started is not None:
            self.manager.stop_exact(self.started)
        self.manager.stopped_original(stopped_from)
        self.protection.select_commissioned_selector(rollback=True)
        self.disk.apply(self.forward, prior_pin=prior, target_pin=candidate, rollback=True)
        self.disk.apply(self.reverse, prior_pin=prior, target_pin=recovery)
        self.manager.reload_stopped(stopped_from, argv=self.recovered[1], expected_pin=recovery)
        self.expected = self.recovered
        self.rollback_started = self.manager.start_exact(stopped_from, argv=self.recovered[1],
                                                         expected_pin=recovery)

    def verify_paused_rollback(self, original, selected):
        self.protection.wait_for_application(lambda: self.manager._current() == self.rollback_started,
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
