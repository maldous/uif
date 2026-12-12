"""Join an authenticated terminal and release event to existing Native refill.

This is an in-process composition seam, not a scheduler or a transport. A
notification selects only the original to observe. Existing enrolled owners
must supply its custody and source refresh; nothing here issues admission.
"""

import asyncio
from dataclasses import asdict, dataclass
import re
from typing import Callable

from .effect_authority import Completion, ReleaseReceipt, SourcePin, pinned_sha, transition_request_sha256
from .handoff_store import digest, require
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_native_terminal_settlement import NativeTerminalOriginal, NativeTerminalReceipt


@dataclass(frozen=True)
class ReleasedTerminal:
    original: NativeTerminalOriginal
    terminal: NativeTerminalReceipt
    release_sha256: str

    @property
    def operation(self):
        return digest({
            "schema": "uif.foo-source-refill/1",
            "terminal": self.original.operation,
        })


@dataclass(frozen=True)
class ReleasedPublication:
    project: str
    repository: str
    completion_sha256: str
    release_sha256: str
    # Optional only to read old in-process fixtures. Normal checkout
    # authorization requires the exact merge that the deployed probe verified.
    verified_merge: str | None = None

    def __post_init__(self):
        if self.verified_merge is not None:
            require(type(self.verified_merge) is str
                    and re.fullmatch(r"[0-9a-f]{40}", self.verified_merge) is not None,
                    "foo_publication_refill_verified_merge")

    @property
    def operation(self):
        return digest({"schema": "uif.foo-publication-refill/1", "completion": self.completion_sha256})


@dataclass(frozen=True)
class RefillSourceReceipt:
    operation: str
    source: SourcePin
    release_sha256: str


@dataclass(frozen=True)
class FooReleaseRefill:
    """Existing owner ports used by the selected delivery site.

    The enrolled event source registers an async consumer for durable release
    notifications. The event owner retains and replays originals on restart.
    The callback reports a new wake, not a durable acknowledgement. This
    adapter adds no polling.
    """
    remote: object
    read_retained: Callable
    observe_refresh: Callable
    refresh_source: Callable
    select_standing_source: Callable
    can_refill: Callable
    request_refill: Callable
    subscribe_release: Callable
    publication_completion: bool = False


def prepare_foo_release_refill(ports, *, project, repository):
    """Prepare a registration callback without starting a listener or worker."""
    require(type(ports) is FooReleaseRefill and callable(ports.subscribe_release)
            and type(ports.publication_completion) is bool,
            "foo_refill_owner_binding")
    bind_observer = (bind_publication_release_observer if ports.publication_completion
                     else bind_normal_release_observer)
    receive = bind_foo_refill(project=project, repository=repository,
        observe_released=bind_observer(
            remote=ports.remote, repository=repository, read_retained=ports.read_retained),
        observe_refresh=ports.observe_refresh, refresh_source=ports.refresh_source,
        select_standing_source=ports.select_standing_source, can_refill=ports.can_refill,
        request_refill=ports.request_refill)

    def mount():
        return ports.subscribe_release(receive)

    return mount


def bind_normal_release_observer(*, remote, repository, read_retained):
    """Build a read-only refill witness from the retained continuation and release.

    The enrolled retired reader resolves the exact terminal operation, not
    the current issue head. The authority is asked for the existing release
    in the retained installation; this observer never submits a release.
    """
    from .stokowski_control_normal_delivery import NormalDeliveryContinuation
    from .stokowski_normal_terminal_completion import (
        normal_terminal_completion_sha256, validate_normal_terminal_completion,
    )

    require(callable(read_retained) and callable(getattr(remote, "historical_release_request", None))
            and callable(getattr(remote, "observe_release_in_realm", None)),
            "foo_refill_release_binding")

    async def observe(operation):
        pinned_sha(operation)
        retained = await read_retained(operation)
        if retained is None:
            return None
        require(type(retained) is tuple and len(retained) == 2, "foo_refill_release_retained")
        capture, proof = retained
        require(type(proof) is NormalDeliveryContinuation
                and proof.assignment.source.repository == repository, "foo_refill_release_scope")
        validate_normal_terminal_completion(capture, proof)
        original = NativeTerminalOriginal(**capture["terminal_original"])
        terminal = NativeTerminalReceipt(**capture["terminal_receipt"])
        require(original.operation == operation, "foo_refill_release_operation")
        realm = pinned_sha(proof.installation_sha256)
        completion = Completion(proof.claim.lease.fence, True, normal_terminal_completion_sha256(capture))
        request = remote.historical_release_request(completion)
        released = await asyncio.to_thread(remote.observe_release_in_realm, request, realm)
        if released is None:
            return None
        require(type(released) is ReleaseReceipt
                and released.request_id == request.request_id
                and released.request_sha256 == transition_request_sha256(request)
                and released.completion == completion, "foo_refill_release_original")
        return ReleasedTerminal(original, terminal, digest(asdict(released)))

    return observe



def bind_publication_release_observer(*, remote, repository, read_retained):
    """Reconcile the existing exact release without consulting Linear state."""
    from .stokowski_foo_publication_completion import validate_publication_completion

    require(callable(read_retained) and callable(getattr(remote, "historical_release_request", None))
            and callable(getattr(remote, "observe_release_in_realm", None)),
            "foo_publication_refill_binding")

    async def observe(completion_sha256):
        pinned_sha(completion_sha256)
        retained = await read_retained(completion_sha256)
        if retained is None:
            return None
        require(type(retained) is tuple and len(retained) == 2, "foo_publication_refill_retained")
        capture, proof = retained
        require(digest(validate_publication_completion(capture, proof)) == completion_sha256
                and proof.assignment.source.repository == repository,
                "foo_publication_refill_original")
        completion = Completion(proof.claim.lease.fence, True, completion_sha256)
        request = remote.historical_release_request(completion)
        released = await asyncio.to_thread(remote.observe_release_in_realm, request, proof.installation_sha256)
        if released is None:
            return None
        require(type(released) is ReleaseReceipt and released.request_id == request.request_id
                and released.request_sha256 == transition_request_sha256(request)
                and released.completion == completion, "foo_publication_refill_release")
        return ReleasedPublication(capture["project"], repository, completion_sha256, digest(asdict(released)),
                                   capture["deployment"]["source_commit"])

    return observe


def refill_witness_scope(witness):
    if type(witness) is ReleasedPublication:
        return witness.project, witness.repository
    if type(witness) is ReleasedTerminal:
        return witness.original.project, witness.original.repository
    return None

def bind_foo_refill(*, project, repository, observe_released, observe_refresh,
                    refresh_source, select_standing_source, can_refill, request_refill):
    """Return an event handler using the existing source owner and Native wake.

    observe_released independently authenticates terminal and exact claim
    release together. observe_refresh returns None only for proven absence;
    unknown originals hold. refresh_source must retain the first source intent
    and reconcile the same operation, not perform a new refresh on retry.
    select_standing_source re-observes the current selected source. The wake
    is the existing coalescing Native scan and does not select a successor.
    can_refill observes its existing pause/stop boundary, not issue approval.
    request_refill must return True only when the existing scheduler accepted
    or coalesced the wake. Rejection leaves the original available for retry.
    """
    require(type(project) is str and bool(project) and type(repository) is str
            and bool(repository) and all(callable(port) for port in (
                observe_released, observe_refresh, refresh_source,
                select_standing_source, can_refill, request_refill,
            )), "foo_refill_binding")
    lock = asyncio.Lock()
    # Bound duplicate wake suppression; durable source effect deduplication
    # belongs to the owner journal and is independent of this process.
    woken = {}

    async def on_terminal(terminal_operation):
        pinned_sha(terminal_operation)
        async with lock:
            if can_refill() is not True:
                return False
            witness = await observe_released(terminal_operation)
            if witness is None:
                return False
            require(refill_witness_scope(witness) == (project, repository), "foo_refill_terminal")
            if type(witness) is ReleasedPublication:
                require(witness.completion_sha256 == terminal_operation, "foo_refill_publication")
            else:
                require(type(witness.original) is NativeTerminalOriginal
                        and witness.original.operation == terminal_operation
                        and type(witness.terminal) is NativeTerminalReceipt
                        and witness.terminal.operation == terminal_operation
                        and witness.terminal.original_sha256 == digest(asdict(witness.original))
                        and witness.terminal.outcome == "applied", "foo_refill_terminal")
                pinned_sha(witness.terminal.receipt_sha256)
            pinned_sha(witness.release_sha256)
            if witness.operation in woken:
                return False
            receipt = await observe_refresh(witness.operation)
            if receipt is None:
                if can_refill() is not True:
                    return False
                await refresh_source(witness)
                receipt = await observe_refresh(witness.operation)
            if receipt is None:
                return False
            require(type(receipt) is RefillSourceReceipt and receipt.operation == witness.operation
                    and receipt.release_sha256 == witness.release_sha256
                    and type(receipt.source) is SourcePin and receipt.source.repository == repository
                    and receipt.source.branch == "develop" and receipt.source.head == receipt.source.base,
                    "foo_refill_source_original")
            current = await select_standing_source(project)
            require(type(current) is CurrentOrdinarySource and current.source == receipt.source
                    and current.current_develop == receipt.source.base,
                    "foo_refill_source_changed")
            require(await observe_released(terminal_operation) == witness,
                    "foo_refill_release_changed")
            if can_refill() is not True:
                return False
            if request_refill() is not True:
                return False
            woken[witness.operation] = None
            if len(woken) > 64:
                del woken[next(iter(woken))]
            return True

    return on_terminal
