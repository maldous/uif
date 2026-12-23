"""Resolve direct and reverse edges from exact, explicitly scoped observations.

EvidenceObservation stores an immutable set of scoped input edges. Mappings
with ``source_revision``, ``snapshot``, ``scope``, ``complete`` and
``dependencies`` (or ``edges``) are also accepted and copied into immutable
observations. Mapping edges have ``source`` and ``target``; an explicit edge
scope must match its observation's scope. No transitive edges are inferred.
"""

from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_LIMIT = 100


def _identifier(value):
    return isinstance(value, str) and bool(value.strip())


@dataclass(frozen=True)
class EvidenceObservation:
    """Immutable evidence for one revision, snapshot and scope."""

    source_revision: str
    snapshot: str
    scope: str
    complete: bool
    dependencies: tuple[tuple[str, str], ...]

    def __post_init__(self):
        if not all(map(_identifier, (self.source_revision, self.snapshot, self.scope))):
            raise ValueError("revision, snapshot and scope must be nonblank strings")
        if not isinstance(self.complete, bool) or not isinstance(self.dependencies, tuple):
            raise ValueError("expected a completeness flag and immutable dependencies")
        for edge in self.dependencies:
            if not isinstance(edge, tuple) or len(edge) != 2 or not all(map(_identifier, edge)):
                raise ValueError("expected immutable pairs of nonblank identifiers")

    @classmethod
    def from_mapping(cls, record):
        scope = record["scope"]
        complete = record.get("complete") is True
        dependencies = record.get("dependencies", record.get("edges"))
        if not isinstance(dependencies, (list, tuple)):
            complete = False
            dependencies = ()
        edges = []
        for edge in dependencies:
            if not isinstance(edge, Mapping):
                complete = False
                continue
            if edge.get("scope", scope) != scope:
                continue
            pair = (edge.get("source"), edge.get("target"))
            if all(map(_identifier, pair)):
                edges.append(pair)
            else:
                complete = False
        return cls(record["source_revision"], record["snapshot"], scope, complete, tuple(edges))


def resolve_evidence_dependencies(
    source_revision, snapshot, observations, scope=None, limit=DEFAULT_LIMIT
):
    """Return stable, bounded direct and reverse edges for an exact snapshot.

    Accept an EvidenceObservation, a mapping, or an iterable of either.
    Mappings are copied into immutable observations before use. All matching
    records must be complete to verify their union, even if it is empty.
    Records in other scopes cannot establish staleness for an explicit scope.
    If omitted, scope is selected only when a single exact scope is present.

    Direct pairs are ordered by source then target, and reverse pairs by
    target then source. Each result list is limited independently. Truncation
    describes the returned view, not the completeness of the evidence.
    """
    if not _identifier(source_revision) or not _identifier(snapshot):
        raise ValueError("revision and snapshot must be nonblank strings")
    if scope is not None and not _identifier(scope):
        raise ValueError("scope must be a nonblank string")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        raise ValueError("limit must be a non-negative integer")

    if observations is None:
        observations = ()
    elif isinstance(observations, (Mapping, EvidenceObservation)):
        observations = (observations,)

    result = {
        "status": "missing",
        "scope": scope,
        "direct": [],
        "reverse": [],
        "truncated": False,
    }
    exact = []
    for observation in observations:
        if isinstance(observation, Mapping):
            try:
                observation = EvidenceObservation.from_mapping(observation)
            except (KeyError, ValueError):
                # Without an explicit valid identity, the record is not evidence.
                continue
        if not isinstance(observation, EvidenceObservation):
            continue
        if scope is not None and observation.scope != scope:
            continue
        if (observation.source_revision, observation.snapshot) == (source_revision, snapshot):
            exact.append(observation)
        else:
            result["status"] = "stale"

    if not exact:
        return result
    if scope is None:
        scopes = {observation.scope for observation in exact}
        if len(scopes) != 1:
            result["status"] = "scope_ambiguous"
            return result
        result["scope"] = scopes.pop()

    edges = {edge for observation in exact for edge in observation.dependencies}
    if not all(observation.complete for observation in exact):
        result["status"] = "partial"
    else:
        result["status"] = "verified" if edges else "verified_empty"
    result["direct"] = sorted(edges)[:limit]
    result["reverse"] = sorted((target, source) for source, target in edges)[:limit]
    result["truncated"] = len(edges) > limit
    return result
