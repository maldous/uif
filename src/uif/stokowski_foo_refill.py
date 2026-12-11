"""Join an authenticated terminal and release event to existing Native refill.

This is an in-process composition seam, not a scheduler or a transport. A
notification selects only the original to observe. Existing enrolled owners
must supply its custody and source refresh; nothing here issues admission.
"""

import asyncio
from dataclasses import asdict, dataclass

from .effect_authority import SourcePin, pinned_sha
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
class RefillSourceReceipt:
    operation: str
    source: SourcePin
    release_sha256: str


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
            require(type(witness) is ReleasedTerminal
                    and type(witness.original) is NativeTerminalOriginal
                    and (witness.original.project, witness.original.repository) == (project, repository)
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
            request_refill()
            woken[witness.operation] = None
            if len(woken) > 64:
                del woken[next(iter(woken))]
            return True

    return on_terminal
