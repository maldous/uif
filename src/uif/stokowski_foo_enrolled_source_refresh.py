"""Wire the existing checkout evidence and standing-source publisher for Foo."""
import asyncio
from dataclasses import dataclass
from pathlib import Path

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import require
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_cloudflare.ordinary_foo_native_host_binding import _source_reader
from .stokowski_cloudflare.ordinary_standing_source import SourceAuthority, bind_standing_source_selector
from .stokowski_foo_refill import RefillSourceReceipt
from .stokowski_foo_source_refresh import bind_foo_source_refresh_owner
from .stokowski_foo_standing_source_publish import bind_standing_source_publisher


@dataclass(frozen=True)
class ApprovedFooSourceRefresh:
    """An exact, enrolled checkout-owner proposal, not an intake decision."""
    operation: str
    release_sha256: str
    predecessor_sha256: str
    source: SourcePin

    def __post_init__(self):
        for pin in (self.operation, self.release_sha256, self.predecessor_sha256):
            pinned_sha(pin)
        require(type(self.source) is SourcePin
                and (self.source.branch, self.source.head) == ("develop", self.source.base),
                "foo_checkout_refresh_approval")


def bind_foo_enrolled_source_refresh(*, project, authority, source_root, source_records,
        publication_journal, refresh_journal, read_approval, observe_enrolled_source=None):
    """Bind on the existing protected source owner, not in Native or a worker.

    Read the enrolled checkout proposal and authenticate its existing Native
    bundle record. Publish only through the project's standing-source owner.
    The proposal producer and its approval storage stay with their owner.
    """
    roots = (source_root, publication_journal, refresh_journal)
    if observe_enrolled_source is None:
        roots += (source_records,)
    require(type(authority) is SourceAuthority and callable(read_approval)
            and (observe_enrolled_source is None or
                 source_records is None and callable(observe_enrolled_source))
            and all(isinstance(root, Path) and root.is_absolute()
                    and root != Path("/") and ".." not in root.parts for root in roots),
            "foo_checkout_refresh_owner_binding")
    for index, left in enumerate(roots):
        for right in roots[index + 1:]:
            require(not left.is_relative_to(right) and not right.is_relative_to(left),
                    "foo_checkout_refresh_owner_roots")

    observe_source = (_source_reader(source_records) if observe_enrolled_source is None
                      else observe_enrolled_source)
    select = bind_standing_source_selector(source_root=source_root, authorities={project: authority},
                                          observe_source=observe_source)
    publish, observe_publication = bind_standing_source_publisher(
        project=project, authority=authority, source_root=source_root, journal_root=publication_journal,
        verify_current=lambda approved: observe_source(approved.source) == approved)

    def approved(operation, release):
        proposal = read_approval(operation)
        if proposal is None:
            return None
        require(type(proposal) is ApprovedFooSourceRefresh and
                (proposal.operation, proposal.release_sha256, proposal.source.repository)
                == (operation, release, authority.repository), "foo_checkout_refresh_approval_changed")
        return proposal

    def read_approved(witness):
        proposal = approved(witness.operation, witness.release_sha256)
        if proposal is None:
            return None
        current = observe_source(proposal.source)
        require(type(current) is CurrentOrdinarySource and current.source == proposal.source
                and current.current_develop == proposal.source.base
                and approved(witness.operation, witness.release_sha256) == proposal,
                "foo_checkout_refresh_approval_changed")
        return current

    def publish_approved(receipt, current):
        require(type(receipt) is RefillSourceReceipt, "foo_checkout_refresh_receipt")
        proposal = approved(receipt.operation, receipt.release_sha256)
        require(proposal is not None and proposal.source == receipt.source,
                "foo_checkout_refresh_approval_changed")
        return publish(receipt, current, expected_predecessor=proposal.predecessor_sha256)

    async def read_approved_async(witness):
        return await asyncio.to_thread(read_approved, witness)

    async def publish_async(expected, current):
        return await asyncio.to_thread(publish_approved, expected, current)

    async def observe_async(operation):
        return await asyncio.to_thread(observe_publication, operation)

    async def select_async(project_name):
        return await asyncio.to_thread(select, project_name)

    refresh, observe = bind_foo_source_refresh_owner(
        project=project, repository=authority.repository, journal_root=refresh_journal,
        read_approved_source=read_approved_async, publish=publish_async,
        read_publication_original=observe_async, select_standing_source=select_async,
        resume_local_publication=publish_async,
    )
    return refresh, observe, select_async
