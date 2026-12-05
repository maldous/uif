"""Provider catalogue deltas for existing metadata diagnostics, never dispatch."""

from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite

from .provider_discovery import MetadataAdapter


def qualification_fingerprint(metadata):
    """Hash caller-selected qualification metadata; it proves no eligibility."""
    return sha256(json.dumps(_canonical(metadata), sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True).encode()).hexdigest()


def _canonical(value):
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float and isfinite(value):
        return value
    if type(value) in (tuple, list):
        return [_canonical(item) for item in value]
    if type(value) is dict and all(type(key) is str for key in value):
        return {key: _canonical(item) for key, item in value.items()}
    raise ValueError("non-canonical catalogue metadata")


@dataclass(frozen=True)
class CatalogueRecord:
    identity: str
    fingerprint: str


@dataclass(frozen=True)
class TrustedQualification:
    identity: str
    fingerprint: str
    receipt: str
    qualified_at: float


@dataclass(frozen=True)
class QualificationCandidate:
    identity: str
    fingerprint: str
    reason: str


@dataclass(frozen=True)
class CatalogueDelta:
    provider_id: str
    observed_at: float
    refresh_state: str
    records: tuple
    added: tuple
    changed: tuple
    removed: tuple
    expired: tuple
    unchanged: tuple
    trusted: tuple
    requalify: tuple


def _identity(value):
    return type(value) is str and 0 < len(value) <= 256 and value == value.strip()


def _hash(value):
    return type(value) is str and len(value) == 64 and all(char in "0123456789abcdef" for char in value)


def _time(value):
    return type(value) in (int, float) and isfinite(value)


def _record(value):
    return type(value) is CatalogueRecord and _identity(value.identity) and _hash(value.fingerprint)


def _trusted(value):
    return (type(value) is TrustedQualification and _identity(value.identity)
            and _hash(value.fingerprint) and _identity(value.receipt) and _time(value.qualified_at))


class ProviderCatalogueRefresh:
    """Provider-scoped last-good snapshot and requalification planner.

    ``observe`` only accepts a complete normalized metadata tuple. ``None`` is
    an unavailable/partial refresh and deliberately leaves the last-good
    records, compatible receipts and pending read-only candidates untouched.
    """
    def __init__(self, provider_id, ttl_seconds, previous=()):
        if (not _identity(provider_id) or not _time(ttl_seconds) or ttl_seconds <= 0
                or type(previous) is not tuple or any(not _trusted(item) for item in previous)
                or len({item.identity for item in previous}) != len(previous)):
            raise ValueError("invalid provider catalogue refresh")
        self.provider_id, self.ttl_seconds = provider_id, ttl_seconds
        self._records = tuple(CatalogueRecord(item.identity, item.fingerprint) for item in previous)
        self._trusted = {item.identity: item for item in previous}
        self._pending = {}

    def observe(self, records, *, now):
        """Ingest one complete refresh; returns candidates but never runs them."""
        if not _time(now):
            raise ValueError("invalid catalogue observation time")
        if records is None:
            return self._delta(now, "latched", (), (), (), self._records, schedule_expiry=False)
        if (type(records) is not tuple or any(not _record(item) for item in records)
                or len({item.identity for item in records}) != len(records)):
            raise ValueError("invalid catalogue records")
        current = tuple(sorted(records, key=lambda item: item.identity))
        before, after = {item.identity: item for item in self._records}, {item.identity: item for item in current}
        added = tuple(item for item in current if item.identity not in before)
        changed = tuple(item for item in current if item.identity in before and before[item.identity].fingerprint != item.fingerprint)
        unchanged = tuple(item for item in current if item.identity in before and before[item.identity].fingerprint == item.fingerprint)
        removed = tuple(item for item in self._records if item.identity not in after)
        self._records = current
        self._trusted = {identity: receipt for identity, receipt in self._trusted.items()
                         if identity in after and receipt.fingerprint == after[identity].fingerprint}
        self._pending = {identity: candidate for identity, candidate in self._pending.items()
                         if identity in after and candidate.fingerprint == after[identity].fingerprint}
        for item in added:
            self._pending[item.identity] = QualificationCandidate(item.identity, item.fingerprint, "added")
        for item in changed:
            self._pending[item.identity] = QualificationCandidate(item.identity, item.fingerprint, "changed")
        self._expire(now, schedule=True)
        return self._delta(now, "observed", added, changed, removed, unchanged, schedule_expiry=False)

    def status(self, *, now):
        """Read-only status: expiry is visible but no candidate is newly scheduled."""
        if not _time(now):
            raise ValueError("invalid catalogue observation time")
        return self._delta(now, "status", (), (), (), self._records, schedule_expiry=False)

    def acknowledge(self, receipts, *, now):
        """Atomically retain exact successful qualification receipts and clear pending rows."""
        if type(receipts) is not tuple or not _time(now):
            raise ValueError("invalid catalogue acknowledgement")
        if any(not _trusted(receipt) or receipt.qualified_at > now for receipt in receipts):
            raise ValueError("invalid trusted qualification acknowledgement")
        if len({receipt.identity for receipt in receipts}) != len(receipts):
            raise ValueError("duplicate trusted qualification acknowledgement")
        records = {item.identity: item for item in self._records}
        for receipt in receipts:
            pending = self._pending.get(receipt.identity)
            if (records.get(receipt.identity) is None or records[receipt.identity].fingerprint != receipt.fingerprint
                    or pending is None or pending.fingerprint != receipt.fingerprint):
                raise ValueError("trusted qualification does not match current candidate")
        updated = dict(self._trusted)
        for receipt in receipts:
            updated[receipt.identity] = receipt
        self._trusted = updated
        for receipt in receipts:
            self._pending.pop(receipt.identity)

    def metadata_adapter(self, route_id, read, *, clock):
        """Adapt a real metadata read; describe/status never ingests or schedules."""
        if not _identity(route_id) or (read is not None and not callable(read)) or not callable(clock):
            raise ValueError("invalid catalogue metadata adapter")

        async def ingest():
            result = await read()
            self.observe(result, now=clock())
            return result

        def describe(evidence, *, now):
            del evidence
            delta = self.status(now=now)
            return {
                "provider": self.provider_id,
                "metadata_state": "catalogue-" + delta.refresh_state,
                "account_observation": None,
                "dispatch_hold": "metadata-only-catalogue-refresh",
                "catalogue_delta": delta,
            }
        return MetadataAdapter(route_id, None if read is None else ingest, describe)

    def _expire(self, now, *, schedule):
        expired = tuple(item for item in self._records if item.identity in self._trusted
                        and now - self._trusted[item.identity].qualified_at >= self.ttl_seconds)
        if schedule:
            for item in expired:
                self._pending.setdefault(item.identity, QualificationCandidate(item.identity, item.fingerprint, "expired"))
        return expired

    def _delta(self, now, state, added, changed, removed, unchanged, *, schedule_expiry=True):
        expired = self._expire(now, schedule=schedule_expiry)
        trusted = tuple(self._trusted[item.identity] for item in self._records if item.identity in self._trusted)
        pending = tuple(self._pending[item.identity] for item in self._records if item.identity in self._pending)
        return CatalogueDelta(self.provider_id, now, state, self._records, added, changed, removed,
                              expired, unchanged, trusted, pending)
