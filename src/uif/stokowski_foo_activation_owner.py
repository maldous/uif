"""Concrete protected activation journal/readback for the enrolled installer.

The existing tools/delivery/commit_commissioned_normal_upgrade.py:
commit_normal_upgrade is a stopped-preimage disk transaction, not a running
release activation authority. Its disk receipt alone is never accepted here.
Production must enroll that owner's running selection/activation transaction
and independent original reader; absence holds without issuing a manager action.
"""
from dataclasses import asdict

from .handoff_store import require
from .stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from .stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from .stokowski_foo_normal_install_handoff import Active, Intent, OutcomeUnknown

RELEASE_AUTHORITY_DEPENDENCY = (
    "tools/delivery/commit_commissioned_normal_upgrade.py:commit_normal_upgrade "
    "only commits stopped-preimage disk selection; enrolled running release "
    "selection/activation transaction and its durable original reader are required"
)


class FooActivationOwner:
    """Use under ProtectedInstallOriginals.lock held by the installer.

    release_transaction and read_release_original belong to the enrolled release
    owner, not requests. The transaction must durably bind its selection original
    and exact Intent before effects and retain the actual activated process.
    This adapter writes only a no-replay reservation, never an activation receipt.
    The reader returns the release owner's original with schema
    uif.foo-release-activation-original/1, exact intent, selection_original_sha256
    (the prepared selection pin), and selected (asdict(Active)).
    """

    def __init__(self, *, originals, native_unit, observe_active,
                 release_transaction=None, read_release_original=None):
        require(type(originals) is ProtectedInstallOriginals and callable(observe_active)
                and (release_transaction is None or callable(release_transaction))
                and (read_release_original is None or callable(read_release_original)),
                "foo_activation_owner_binding")
        self.originals = originals
        self.observe_active = observe_active
        self._systemd = bind_control_systemd_identity(native_unit)
        self._transaction = release_transaction
        self._read_release = read_release_original

    def _intent(self, intent):
        require(type(intent) is Intent and self.originals.read_intent(intent.locator) == intent,
                "foo_activation_owner_intent")
        return {"schema": "uif.foo-activation-attempt/1", "intent": asdict(intent)}

    def observe_activation_original(self, intent):
        self._intent(intent)
        require(self._read_release is not None,
                "foo_activation_release_authority_unavailable: " + RELEASE_AUTHORITY_DEPENDENCY)
        row = self._read_release(intent)
        if row is None:
            return None
        require(type(row) is dict and set(row) == {
            "schema", "intent", "selection_original_sha256", "selected"}
            and row["schema"] == "uif.foo-release-activation-original/1"
            and row["intent"] == asdict(intent)
            and row["selection_original_sha256"] == intent.prepared.selection_sha256,
            "foo_activation_release_original")
        data = dict(row["selected"])
        selected = Active(**{**data, "process": ControlProcessIdentity(**data["process"])})
        p = intent.prepared
        require((selected.source_commit, selected.release_sha256, selected.selection_sha256,
                 selected.argv_sha256, selected.entry_sha256) ==
                (p.source_commit, p.release_sha256, p.selection_sha256, p.argv_sha256, p.entry_sha256)
                and selected.process.invocation != p.prior.process.invocation,
                "foo_activation_release_selected")
        # Bracket process/closure observation to reject an intervening restart.
        before = self._systemd()
        require(before == selected.process and self.observe_active() == selected
                and self._systemd() == before and self._read_release(intent) == row,
                "foo_activation_observed_process_changed")
        self._intent(intent)
        return selected

    def activate(self, intent):
        reservation = self._intent(intent)
        require(self._transaction is not None and self._read_release is not None,
                "foo_activation_release_authority_unavailable: " + RELEASE_AUTHORITY_DEPENDENCY)
        name = "activation-attempt-" + intent.locator.operation + ".json"
        saved = self.originals._read(intent.locator, name)
        if saved is not None:
            require(saved == reservation, "foo_activation_attempt_changed")
            selected = self.observe_activation_original(intent)
            if selected is None:
                raise OutcomeUnknown("activation reserved; reconcile release original without replay")
            return selected
        # An independently retained original also prevents a fresh activation.
        selected = self.observe_activation_original(intent)
        if selected is not None:
            return selected
        require(self.observe_active() == intent.prepared.prior
                and self._systemd() == intent.prepared.prior.process,
                "foo_activation_prior_changed")
        self.originals._write(intent.locator, name, reservation)
        # _write synchronizes the original and directory before the effect.
        try:
            self._transaction(intent)
        except Exception as failure:
            raise OutcomeUnknown("activation reply lost; observe original without replay") from failure
        selected = self.observe_activation_original(intent)
        if selected is None:
            raise OutcomeUnknown("release activation original unavailable; no replay")
        return selected
