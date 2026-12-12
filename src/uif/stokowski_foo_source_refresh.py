"""Reconcile a release-triggered source publication by its exact original."""
import asyncio
from dataclasses import asdict
from pathlib import Path

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import decode, require, wire
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _retain_handoff_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_foo_refill import RefillSourceReceipt, refill_witness_scope

_SCHEMA = "uif.foo-source-refresh-intent/1"
_LIMIT = 8192


def bind_foo_source_refresh_owner(*, project, repository, journal_root, read_approved_source,
                                  publish, read_publication_original, select_standing_source,
                                  resume_local_publication=None):
    """Return the existing refill protocol's refresh and readback callbacks.

    The selected checkout owner proposes only a verified current source.
    Publication remains with the enrolled writer. An uncertain write is
    observed by the original operation. Only the enrolled local pointer owner
    can resume a proven uncommitted original under its publication lock.
    """
    require(isinstance(journal_root, Path) and journal_root.is_absolute()
            and all(callable(port) for port in (read_approved_source, publish,
                read_publication_original, select_standing_source))
            and (resume_local_publication is None or callable(resume_local_publication)),
            "foo_source_refresh_owner_binding")
    lock = asyncio.Lock()

    def read_intent(operation):
        name = pinned_sha(operation) + ".source-intent"
        try:
            with _handoff_directory(journal_root) as fd:
                raw = _retained_handoff_bytes(fd, name, _LIMIT)
        except FileNotFoundError:
            return None
        value = decode(raw, limit=_LIMIT)
        require(raw == wire(value) and type(value) is dict
                and set(value) == {"schema", "project", "operation", "source", "release_sha256"}
                and (value["schema"], value["project"], value["operation"]) == (_SCHEMA, project, operation),
                "foo_source_refresh_intent_changed")
        pin = SourcePin(**value["source"])
        require((pin.repository, pin.branch, pin.head) == (repository, "develop", pin.base),
                "foo_source_refresh_intent_source")
        return RefillSourceReceipt(operation, pin, pinned_sha(value["release_sha256"]))

    def exact_current(observed, source):
        return (type(observed) is CurrentOrdinarySource and observed.source == source
                and observed.current_develop == source.base)

    async def observe(operation):
        expected = await asyncio.to_thread(read_intent, operation)
        if expected is None:
            return None
        receipt = await read_publication_original(operation)
        if receipt is None:
            return None
        require(type(receipt) is RefillSourceReceipt and receipt == expected,
                "foo_source_refresh_publication_changed")
        current = await select_standing_source(project)
        require(exact_current(current, expected.source), "foo_source_refresh_current_changed")
        require(await asyncio.to_thread(read_intent, operation) == expected,
                "foo_source_refresh_intent_changed")
        return receipt

    async def refresh(witness):
        require(refill_witness_scope(witness) == (project, repository),
                "foo_source_refresh_witness_scope")
        operation, release = witness.operation, pinned_sha(witness.release_sha256)
        async with lock:
            prior = await asyncio.to_thread(read_intent, operation)
            if prior is not None:
                require(prior.release_sha256 == release, "foo_source_refresh_release_changed")
                receipt = await observe(operation)
                if receipt is not None or resume_local_publication is None:
                    return receipt
                approved = await read_approved_source(witness)
                if approved is None:
                    return None
                require(exact_current(approved, prior.source), "foo_source_refresh_approval_changed")
                await resume_local_publication(prior, approved)
                return await observe(operation)
            approved = await read_approved_source(witness)
            if approved is None:
                return None
            require(type(approved) is CurrentOrdinarySource and type(approved.source) is SourcePin
                    and (approved.source.repository, approved.source.branch, approved.source.head)
                    == (repository, "develop", approved.source.base)
                    and exact_current(approved, approved.source), "foo_source_refresh_not_current")
            pinned_sha(approved.bundle_sha256)
            need = RefillSourceReceipt(operation, approved.source, release)
            payload = wire({"schema": _SCHEMA, "project": project, **asdict(need)})
            saved = await asyncio.to_thread(_retain_handoff_original, journal_root,
                operation + ".source-intent", payload, _LIMIT)
            if saved.created:
                await publish(need, approved)
            return await observe(operation)

    return refresh, observe
