"""Exact normal deployment transaction bound to a separately enrolled Foo owner."""
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass
from typing import Callable, Protocol
from types import SimpleNamespace
import math
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_retired_deployment_evidence import _canonical_identity
from .stokowski_normal_terminal_completion import continuation_fingerprint


@dataclass(frozen=True)
class Active:
    process: ControlProcessIdentity
    source_commit: str
    release_sha256: str
    selection_sha256: str | None
    argv_sha256: str
    entry_sha256: str

    def __post_init__(self):
        require(type(self.process) is ControlProcessIdentity and
            type(self.source_commit) is str and re.fullmatch(r'[0-9a-f]{40}', self.source_commit),
            'install_candidate_active')
        for pin in (self.release_sha256, self.argv_sha256, self.entry_sha256):
            pinned_sha(pin)
        if self.selection_sha256 is not None:
            pinned_sha(self.selection_sha256)


@dataclass(frozen=True)
class Prepared:
    """Authenticated, independently reviewed bundle and rollback checkpoint pins."""

    source_commit: str
    release_sha256: str
    artifact_sha256: str
    recipe_sha256: str
    source_tree: str
    checkpoint_sha256: str
    approval_sha256: str
    selection_sha256: str
    argv_sha256: str
    entry_sha256: str
    prior: Active

    def __post_init__(self):
        require(type(self.prior) is Active and all(type(v) is str and
            re.fullmatch(r'[0-9a-f]{40}', v) for v in (self.source_commit,self.source_tree)),
            'install_candidate_prepare')
        for pin in (self.release_sha256, self.artifact_sha256, self.recipe_sha256,
                    self.checkpoint_sha256,self.approval_sha256,self.selection_sha256,
                    self.argv_sha256,self.entry_sha256):
            pinned_sha(pin)


@dataclass(frozen=True)
class Locator:
    operation: str
    continuation_sha256: str
    canonical_sha256: str


@dataclass(frozen=True)
class Intent:
    locator: Locator
    prepared: Prepared


@dataclass(frozen=True)
class Restored:
    """Authenticated read from the enrolled successor, not an installer assertion."""

    active: Active
    proof: NormalDeliveryContinuation
    checkpoint_sha256: str


@dataclass(frozen=True)
class RollbackAuthorization:
    """Fresh authenticated, exact-operation pre-effect verdict from effect owner."""

    intent_sha256: str
    selected: Active
    no_new_external_effects: bool
    checkpoint_sha256: str


class Originals(Protocol):
    def lock(self, locator: Locator) -> AbstractContextManager[object]:
        """Lock the enrolled destination globally, not just this issue.

        Journal keys are enrollment + operation only, never caller-selected
        locator digest; the retained locator is validated as content.
        """
    def read_intent(self, locator: Locator) -> Intent | None: ...
    def create_intent(self, intent: Intent) -> None:
        """Create-once, durable fsync, conflict checked; commit before activation."""
    def read_original(self, locator: Locator) -> dict | None: ...
    def create_original(self, locator: Locator, record: dict) -> None:
        """Create-once at enrolled install shelf using the production schema."""
    def record_rollback(self, intent: Intent, restored: Active) -> None: ...


@dataclass(frozen=True)
class DeploymentOwnerIdentity:
    """Identity from a protected enrollment and an authenticated owner reader."""

    enrollment_sha256: str
    process: ControlProcessIdentity

    def __post_init__(self):
        pinned_sha(self.enrollment_sha256)
        require(type(self.process) is ControlProcessIdentity, 'install_candidate_owner')


@dataclass(frozen=True)
class InstallerPorts:
    originals: Originals
    # Resolve the enrolled service identity from protected configuration and the
    # manager/peer, not from the request or from an installer receipt.
    observe_owner: Callable[[], DeploymentOwnerIdentity]
    read_canonical: Callable[[NormalDeliveryContinuation, str], dict]
    read_current: Callable[[Locator], NormalDeliveryContinuation]
    prepare: Callable[[Locator, str, Active], Prepared]
    verify_protected_prepared: Callable[[Locator, Prepared], bool]
    observe_active: Callable[[], Active]
    activate: Callable[[Intent], Active]
    rehydrate: Callable[[Intent, Active], Restored]
    authorize_rollback: Callable[[Intent, Active], RollbackAuthorization | None]
    rollback: Callable[[Intent, RollbackAuthorization], Active]
    verify_effect_fence: Callable[[Intent], bool]
    clock: Callable[[], float]
    # Read the effect owner's durable activation original for this exact intent.
    # Host process status alone does not prove which operation installed it.
    observe_activation_original: Callable[[Intent], Active | None] | None = None
    seal_publish: Callable[[Intent, NormalDeliveryContinuation], None] | None = None


class OutcomeUnknown(RuntimeError):
    """Retain and reconcile the exact durable original; no ambiguous replay."""


def _canonical(proof, canonical):
    b=proof.candidate.binding
    require(proof.claim.project == 'UIF' and proof.claim.attempt_id == dict(proof.stage_attempts)['publish'],
            'install_candidate_publish')
    witness=_canonical_identity(SimpleNamespace(issue_id=b.issue_id,scope_sha256=b.scope_sha256,
        repository=b.repo,candidate=b.candidate,run=b.run),canonical)
    require(witness['binding']==asdict(b),'install_candidate_canonical_binding')
    return witness


def bind_foo_normal_install_handoff(*, enrollment_sha256, ports):
    """Prepare/activate once. An unresolved intent requires owner reconciliation.

    This candidate does not enroll, run systemd, observe live claims, fetch PRs,
    build archives, stage bytes, or create a filesystem authority by itself.
    An enrolled host must bind independently authenticated implementations.
    """
    pin=pinned_sha(enrollment_sha256)
    require(type(ports) is InstallerPorts,'install_candidate_ports')
    journal=ports.originals

    def owner():
        observed = ports.observe_owner()
        require(type(observed) is DeploymentOwnerIdentity and observed.enrollment_sha256 == pin,
                'install_candidate_owner')
        return observed

    def install(proof, operation):
        require(type(proof) is NormalDeliveryContinuation and type(operation) is str and
                re.fullmatch(r'[0-9a-f]{32}',operation),'install_candidate_inputs')
        bound_owner = owner()
        witness=_canonical(proof,ports.read_canonical(proof,operation))
        target=witness['merge_commit']
        locator=Locator(operation,continuation_fingerprint(proof),digest(witness))

        def check_claim(value):
            now=ports.clock()
            require(type(value) is NormalDeliveryContinuation and
                value.claim.project=='UIF' and value.claim.attempt_id==dict(value.stage_attempts)['publish'] and
                continuation_fingerprint(value)==locator.continuation_sha256 and
                type(now) in (int,float) and math.isfinite(now) and
                now<value.claim.lease.expires_at,'install_candidate_claim_changed')

        def check_owner():
            require(owner() == bound_owner, 'install_candidate_owner_changed')

        def check_canonical():
            require(digest(_canonical(proof,ports.read_canonical(proof,operation)))==
                    locator.canonical_sha256,'install_candidate_canonical_changed')

        def complete_record(intent, selected):
            b=proof.candidate.binding
            return {'schema':'uif.foo-enrolled-install-original/1','enrollment_sha256':pin,
                'operation':operation,'continuation_sha256':locator.continuation_sha256,
                'formation':{'issue_id':b.issue_id,'scope_sha256':b.scope_sha256,
                    'candidate':b.candidate,'repository':b.repo,'run':b.run,
                    'installation_sha256':proof.installation_sha256,'source_commit':target,
                    'release_sha256':intent.prepared.release_sha256},
                'previous':asdict(intent.prepared.prior.process),'selected':asdict(selected.process),
                'previous_selection_sha256':intent.prepared.prior.selection_sha256,
                'argv_sha256':selected.argv_sha256,'entry_sha256':selected.entry_sha256}

        def selected_ok(intent, active):
            return (type(active) is Active and active.source_commit==target and
                    active.release_sha256==intent.prepared.release_sha256 and
                    active.selection_sha256==intent.prepared.selection_sha256 and
                    active.argv_sha256==intent.prepared.argv_sha256 and
                    active.entry_sha256==intent.prepared.entry_sha256 and
                    active.process.invocation!=intent.prepared.prior.process.invocation)

        def verify_successor(intent, selected):
            require(selected_ok(intent,selected) and ports.observe_active()==selected,
                    'install_candidate_selected_changed')
            successor=ports.rehydrate(intent,selected)
            require(type(successor) is Restored and successor.active==selected and
                    successor.checkpoint_sha256==intent.prepared.checkpoint_sha256,
                    'install_candidate_rehydration')
            check_claim(successor.proof)
            check_claim(ports.read_current(locator))
            check_canonical()
            require(ports.verify_effect_fence(intent) is True and ports.observe_active()==selected,
                    'install_candidate_live_changed')

        def retain_success(intent, selected):
            original=complete_record(intent,selected)
            try:
                check_owner()
                journal.create_original(locator,original)
                require(journal.read_original(locator)==original,'install_candidate_original_readback')
            except Exception as failure:
                raise OutcomeUnknown('receipt outcome unknown; retain intent and read original') from failure
            return original

        with journal.lock(locator):
            check_owner()
            check_canonical()
            check_claim(ports.read_current(locator))
            original=journal.read_original(locator)
            intent=journal.read_intent(locator)
            if original is not None:
                active=ports.observe_active()
                require(type(intent) is Intent and intent.locator==locator and
                        selected_ok(intent,active) and original==complete_record(intent,active),
                        'install_candidate_existing_original_changed')
                check_owner()
                check_claim(ports.read_current(locator))
                return original
            if intent is not None:
                require(type(intent) is Intent and intent.locator==locator,
                        'install_candidate_operation_collision')
                observe=ports.observe_activation_original
                if observe is None:
                    raise OutcomeUnknown('durable intent already exists; reconcile without replay')
                try:
                    require(ports.verify_protected_prepared(locator,intent.prepared) is True
                            and ports.verify_effect_fence(intent) is True,
                            'install_candidate_retained_preparation_changed')
                    selected=observe(intent)
                    verify_successor(intent,selected)
                    require(observe(intent)==selected and ports.observe_active()==selected,
                            'install_candidate_retained_activation_changed')
                    check_claim(ports.read_current(locator))
                except Exception as failure:
                    raise OutcomeUnknown('durable intent already exists; reconcile without replay') from failure
                return retain_success(intent,selected)
            prior=ports.observe_active()
            require(type(prior) is Active,'install_candidate_prior')
            prepared=ports.prepare(locator,target,prior)
            require(type(prepared) is Prepared and prepared.prior==prior and
                prepared.source_commit==target and ports.verify_protected_prepared(locator,prepared) is True,
                'install_candidate_preparation_changed')
            intent=Intent(locator,prepared)
            if ports.seal_publish is not None:
                check_owner()
                check_canonical()
                current = ports.read_current(locator)
                check_claim(current)
                require(ports.observe_active() == prior, 'install_candidate_prior_changed')
                ports.seal_publish(intent, current)
            require(ports.verify_effect_fence(intent) is True,'install_candidate_effect_fence')
            check_canonical()
            check_claim(ports.read_current(locator))
            require(ports.observe_active()==prior,'install_candidate_prior_changed')
            check_owner()
            journal.create_intent(intent)
            require(journal.read_intent(locator)==intent,'install_candidate_intent_readback')
            # No rollback when activate raises: stop/start outcome is ambiguous.
            try:
                check_owner()
                check_claim(ports.read_current(locator))
                require(ports.verify_effect_fence(intent) is True and ports.observe_active() == prior,
                        'install_candidate_effect_fence')
                selected=ports.activate(intent)
                if ports.observe_activation_original is not None:
                    require(ports.observe_activation_original(intent) == selected,
                            'install_candidate_activation_original')
            except Exception as failure:
                raise OutcomeUnknown('activation outcome unknown; reconcile existing intent') from failure
            try:
                verify_successor(intent,selected)
            except Exception as failure:
                # The enrolled effects authority may return None for any
                # uncertainty. It attests no effects after this intent, not
                # that an earlier independent canonical merge did not happen.
                check_owner()
                rollback=ports.authorize_rollback(intent,selected) if selected_ok(intent,selected) else None
                if (type(rollback) is RollbackAuthorization and rollback.intent_sha256==digest(asdict(intent))
                        and rollback.selected==selected and rollback.no_new_external_effects is True
                        and rollback.checkpoint_sha256==prepared.checkpoint_sha256
                        and ports.observe_active()==selected and ports.verify_effect_fence(intent) is True):
                    check_owner()
                    restored=ports.rollback(intent,rollback)
                    require(type(restored) is Active and restored.source_commit==prior.source_commit and
                            restored.release_sha256==prior.release_sha256 and
                            restored.selection_sha256==prior.selection_sha256 and
                            restored.argv_sha256==prior.argv_sha256 and restored.entry_sha256==prior.entry_sha256 and
                            ports.observe_active()==restored,
                            'install_candidate_rollback_readback')
                    previous=ports.rehydrate(intent,restored)
                    require(type(previous) is Restored and previous.active==restored and
                          previous.checkpoint_sha256==prepared.checkpoint_sha256 and ports.observe_active()==restored,
                          'install_candidate_rollback_checkpoint')
                    check_claim(previous.proof)
                    check_claim(ports.read_current(locator))
                    journal.record_rollback(intent,restored)
                raise OutcomeUnknown('successor not qualified; preserve and reconcile intent') from failure
            if ports.observe_activation_original is not None:
                require(ports.observe_activation_original(intent) == selected
                        and ports.observe_active() == selected, 'install_candidate_activation_changed')
                check_claim(ports.read_current(locator))
            return retain_success(intent,selected)

    return install
