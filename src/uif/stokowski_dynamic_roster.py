"""Qualified model-set refresh for existing, separately enrolled provider ports.

Catalogue names are never enrolled by this module. The installed provider owner
supplies exact qualified entries backed by its authenticated account, sender
and current observations; this module exposes a changing set to Native Core.
No authentication, credential handling, raw catalogue parsing or I/O lives here.
"""
from dataclasses import dataclass
from math import isfinite
from typing import Callable

from .native_model_adapter import Unavailable
from .provider_discovery import NormalProviderDiscovery
from .provider_pool import PoolSelection, ProviderRoute, RouteAvailability, select_route
from .quota_handoff import FRESH_SECONDS, TOKEN
from .stokowski_native_provider_runner import NativeRunner, NativeStage, install_provider_roster
from .stokowski_provider_observer import (
    OwnerProviderRequest, observe_provider_request,
)


@dataclass(frozen=True)
class ProviderEnrollment:
    provider: str
    client: str
    client_build_sha256: str
    account_sha256: str
    credential_epoch_sha256: str
    workspace_id: str
    project_id: str
    repository: str
    roles: frozenset[str]

    def permits(self, route):
        return (
            type(route) is ProviderRoute
            and tuple(getattr(route, attr) for attr in (
                "provider", "client", "client_build_sha256", "account_sha256",
                "credential_epoch_sha256", "workspace_id", "project_id", "repository",
            ))
            == (self.provider, self.client, self.client_build_sha256, self.account_sha256,
                self.credential_epoch_sha256, self.workspace_id, self.project_id, self.repository)
            and type(route.roles) is frozenset and bool(route.roles) and route.roles <= self.roles
        )


@dataclass(frozen=True)
class QualifiedModel:
    route: ProviderRoute
    evidence: object


@dataclass(frozen=True)
class EnrolledModelSource:
    enrollment: ProviderEnrollment
    project: Callable
    capabilities: Callable | None
    reserve: Callable


@dataclass(frozen=True)
class _Adapter:
    route: ProviderRoute
    project: Callable
    capabilities: Callable | None


def _time(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


class QualifiedModelRoster:
    """Update an enrolled source atomically, preserving independent providers.

    `bind_source` is only used by startup composition (not exposed to a public
    server). The returned accept callback is supplied to that enrolled owner.
    A full empty observation withdraws the source's candidates immediately.
    Unknown or partial reads aren't accepted as snapshots; old evidence expires.
    """
    def __init__(self, *, clock):
        if not callable(clock):
            raise ValueError("Qualified roster requires its existing runtime clock")
        self.clock = clock
        self._sources = {}
        self._snapshots = {}

    def bind_source(self, source):
        if (type(source) is not EnrolledModelSource
                or type(source.enrollment) is not ProviderEnrollment
                or type(source.enrollment.roles) is not frozenset
                or not source.enrollment.roles
                or not source.enrollment.roles <= {"assess", "author", "review"}
                or not callable(source.project) or not callable(source.reserve)
                or (source.capabilities is not None and not callable(source.capabilities))
                or source.enrollment in self._sources):
            raise ValueError("Expected a distinct enrolled provider source")
        binding = source.enrollment
        self._sources[binding] = source

        def accept(rows, *, observed_at, expires_at):
            now = self.clock()
            previous = self._snapshots.get(binding)
            if (not all(_time(value) for value in (now, observed_at, expires_at))
                    or not observed_at <= now < expires_at <= observed_at + FRESH_SECONDS
                    or (previous is not None and observed_at <= previous[0])
                    or type(rows) is not tuple):
                raise ValueError("Expected a fresh, ordered provider model observation")
            result = {}
            for row in rows:
                if (type(row) is not QualifiedModel or not binding.permits(row.route)
                        or row.evidence is None or type(row.route.route_id) is not str
                        or not TOKEN.fullmatch(row.route.route_id) or row.route.route_id in result):
                    raise ValueError("Qualified model differs from its enrolled provider")
                result[row.route.route_id] = row
            self._snapshots[binding] = observed_at, expires_at, result

        return accept

    def _current(self):
        now = self.clock()
        if not _time(now):
            return {}
        results, collisions = {}, set()
        for binding, (observed, expiry, rows) in self._snapshots.items():
            if not observed <= now < expiry:
                continue
            source = self._sources[binding]
            for key, row in rows.items():
                if key in results:
                    collisions.add(key)
                results[key] = source, row
        return {key: value for key, value in results.items() if key not in collisions}

    async def reserve(self, stage, choice, review=None):
        """Reserve only against still-current exact evidence via the enrolled port."""
        if (type(stage) is not NativeStage or type(choice) is not PoolSelection
                or type(choice.route) is not ProviderRoute):
            return None
        observed = choice.observation
        if (type(observed) is not RouteAvailability or observed.route != choice.route
                or observed.request.key.issue_id != stage.issue_id
                or observed.request.scope_sha256 != stage.scope_sha256
                or observed.request.role != stage.role):
            return None
        selected = self._current().get(choice.route.route_id)
        if selected is None:
            return None
        source, row = selected
        if row.route != choice.route:
            return None
        try:
            verified = source.project(row.evidence, observed.request)
        except Exception:
            return None  # The reservation boundary has not been invoked.
        if type(verified) is not RouteAvailability or verified != observed:
            return None
        # Retain native selection/funding/authentication policy at reservation.
        now = self.clock()
        current = select_route(observed.request, routes=(row.route,), observations=(observed,),
                               now=now, owner_paused=False, pending_original=False,
                               registered_clients={row.route.provider: row.route.client})
        if current.route != row.route:
            return None
        return await source.reserve(stage, choice, review)

    def bind_observer(self, observe_owner, *, installed_discovery=None):
        """The current Native owner explicitly admits the refreshed route set.

        Owner signature: (stage, advertised_qualified_routes) -> OwnerProviderRequest.
        It still owns stage and sender scope, pause, original lineage, capability
        requirements and the exact eligible IDs. Nothing is implicitly added.
        """
        if not callable(observe_owner):
            raise ValueError("The dynamic roster requires the current Native owner")
        if installed_discovery is not None and type(installed_discovery) is not NormalProviderDiscovery:
            raise ValueError("Expected existing Native discovery")
        installed = () if installed_discovery is None else installed_discovery.adapters
        installed_ids = {adapter.route.route_id for adapter in installed}

        async def observe(stage):
            if type(stage) is not NativeStage:
                raise Unavailable("Provider observer requires a native stage")
            snapshot = {key: value for key, value in self._current().items() if key not in installed_ids}
            routes = tuple(a.route for a in installed) + tuple(row.route for _, row in snapshot.values())
            owner = await observe_owner(stage, routes)
            if owner is None or owner is NativeRunner.CONFIGURED:
                return owner
            if type(owner) is not OwnerProviderRequest:
                return observe_provider_request(stage, owner, (), lambda _: None, self.clock)
            current = self._current()
            snapshot = {key: pair for key, pair in snapshot.items()
                        if key in current and current[key][0] is pair[0] and current[key][1] is pair[1]}
            adapters = installed + tuple(_Adapter(row.route, source.project, source.capabilities)
                                         for source, row in snapshot.values())

            def lookup(identifier):
                if identifier in installed_ids:
                    return installed_discovery.observed(identifier)
                return snapshot[identifier][1].evidence

            return observe_provider_request(stage, owner, adapters, lookup, self.clock)

        return observe

    def install(self, orchestrator, publication, discovery, observe_owner, reserve_installed,
                reserve_other_role, *, pooled_lifecycle_roles=()):
        """Install once on the standard Native runtime, retaining fixed ports.

        The caller supplies the same existing fixed-port reserver and owner
        callback as before. A vanished dynamic route never falls back to it.
        """
        if type(discovery) is not NormalProviderDiscovery or not callable(reserve_installed):
            raise ValueError("Expected existing Native discovery and reservation")
        fixed = {adapter.route.route_id: adapter.route for adapter in discovery.adapters}
        observe = self.bind_observer(observe_owner, installed_discovery=discovery)

        async def reserve(stage, choice, review=None):
            configured = fixed.get(choice.route.route_id)
            if configured is not None:
                if choice.route != configured:
                    return None
                if review is None:
                    return await reserve_installed(stage, choice)
                return await reserve_installed(stage, choice, review)
            return await self.reserve(stage, choice, review)

        return install_provider_roster(
            orchestrator, publication, discovery, observe, reserve,
            reserve_other_role, pooled_lifecycle_roles=pooled_lifecycle_roles,
        )
