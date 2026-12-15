"""Qualified model-set refresh for existing, separately enrolled provider ports.

Catalogue names are never enrolled by this module. The installed provider owner
supplies exact qualified entries backed by its authenticated account, sender
and current observations; this module exposes a changing set to Native Core.
No authentication, credential handling, raw catalogue parsing or I/O lives here.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from math import isfinite
import time
from typing import Callable

from .native_model_adapter import Unavailable
from .stokowski_diagnostics import record_diagnostic
from .provider_discovery import NormalProviderDiscovery
from .provider_pool import PoolSelection, ProviderRoute, RouteAvailability, select_route
from .quota_handoff import FRESH_SECONDS, TOKEN
from .stokowski_native_provider_runner import (
    NativeRunner, NativeStage, PreparedAuthorNoStart, ProviderSnapshot,
    ReservedSender, install_provider_roster, provider_pool_reserver,
)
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
    expires_at: float | None = None


@dataclass(frozen=True)
class EnrolledModelSource:
    enrollment: ProviderEnrollment
    project: Callable
    capabilities: Callable | None
    reserve: Callable
    join_refresh: Callable | None = None


@dataclass(frozen=True)
class _Adapter:
    route: ProviderRoute
    project: Callable
    capabilities: Callable | None


def _time(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def _still_eligible(adapter, evidence, observation, required_capabilities):
    if evidence is None:
        return False
    try:
        verified = adapter.project(evidence, observation.request)
        if type(verified) is not RouteAvailability or verified != observation:
            return False
        if required_capabilities:
            proven = (adapter.capabilities(evidence, observation.request)
                      if adapter.capabilities is not None else None)
            return (type(proven) is frozenset
                    and all(type(name) is str and TOKEN.fullmatch(name) for name in proven)
                    and required_capabilities <= proven)
        return True
    except Exception:
        return False  # The reservation boundary has not been invoked.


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
        self._roster_notice = None
        self._prepared_author = None

    def bind_source(self, source):
        if (type(source) is not EnrolledModelSource
                or type(source.enrollment) is not ProviderEnrollment
                or type(source.enrollment.roles) is not frozenset
                or not source.enrollment.roles
                or not source.enrollment.roles <= {"assess", "author", "review"}
                or not callable(source.project) or not callable(source.reserve)
                or (source.capabilities is not None and not callable(source.capabilities))
                or (source.join_refresh is not None and not callable(source.join_refresh))
                or source.enrollment in self._sources):
            raise ValueError("Expected a distinct enrolled provider source")
        binding = source.enrollment
        self._sources[binding] = source

        def accept(rows, *, observed_at, expires_at):
            now = self.clock()
            previous = self._snapshots.get(binding)
            if (self._sources.get(binding) is not source
                    or not all(_time(value) for value in (now, observed_at, expires_at))
                    or not observed_at <= now < expires_at <= observed_at + FRESH_SECONDS
                    or (previous is not None and observed_at <= previous[0])
                    or type(rows) is not tuple):
                raise ValueError("Expected a fresh, ordered provider model observation")
            result = {}
            for row in rows:
                if (type(row) is not QualifiedModel or not binding.permits(row.route)
                        or row.evidence is None or type(row.route.route_id) is not str
                        or not TOKEN.fullmatch(row.route.route_id) or row.route.route_id in result
                        or (row.expires_at is not None and (
                            not _time(row.expires_at) or not now < row.expires_at <= expires_at
                        ))):
                    raise ValueError("Qualified model differs from its enrolled provider")
                result[row.route.route_id] = row
            self._snapshots[binding] = observed_at, expires_at, result
            if self._roster_notice is not None:
                try:
                    self._roster_notice()
                except Exception:
                    pass  # Readback is never required for roster refresh.

        return accept

    def enrolled_sources(self):
        """Snapshot existing protected startup bindings, without model evidence."""
        return tuple(self._sources.values())

    @contextmanager
    def prepare_enrollment(self):
        """Make synchronous startup composition atomic before any dispatcher runs."""
        before_sources, before_snapshots = self._sources.copy(), self._snapshots.copy()
        before_prepared = self._prepared_author
        try:
            yield
        except BaseException:
            self._sources, self._snapshots = before_sources, before_snapshots
            self._prepared_author = before_prepared
            raise

    def bind_prepared_author_reserver(self, enrollment, reserve):
        """Select the one enrolled Responses owner for optional Native preparation."""
        if (self._prepared_author is not None or type(enrollment) is not ProviderEnrollment
                or (enrollment.provider, enrollment.client, enrollment.roles, enrollment.repository)
                != ("openai-responses", "responses", frozenset({"author"}), "maldous/uif")
                or enrollment not in self._sources or not callable(reserve)):
            raise ValueError("Prepared Author needs an exact enrolled Responses source")
        source = self._sources[enrollment]

        async def reserved(stage, prompt, assert_current, prepare_once):
            if self._sources.get(enrollment) is not source:
                return None
            chosen = await reserve(stage, prompt, assert_current, prepare_once)
            if chosen is None or chosen is NotImplemented or type(chosen) is PreparedAuthorNoStart:
                return chosen
            if (type(chosen) is not ReservedSender
                    or type(chosen.selected_route) is not ProviderRoute
                    or not enrollment.permits(chosen.selected_route)):
                raise Unavailable("Prepared Author sender differs from its exact enrollment")
            return chosen

        self._prepared_author = reserved

    def enrolled_roles(self, *, workspace_id, project_id, repository):
        """Roles are policy enrollment, independent of current model availability."""
        return frozenset(role for source in self._sources
                         if (source.workspace_id, source.project_id, source.repository)
                         == (workspace_id, project_id, repository) for role in source.roles)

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
                if row.expires_at is not None and now >= row.expires_at:
                    continue
                if key in results:
                    collisions.add(key)
                results[key] = source, row
        return {key: value for key, value in results.items() if key not in collisions}

    def _fresh_source_snapshot(self, binding):
        snapshot = self._snapshots.get(binding)
        now = self.clock()
        return (snapshot is not None and _time(now)
                and snapshot[0] <= now < snapshot[1])

    async def _join_missing_author_refreshes(self, discovery):
        """Wait only for an already-running enrolled Author refresh.

        An accepted empty snapshot is current evidence and is never refreshed
        here.  A missing or expired snapshot may join one exact task supplied
        by its enrolled source; this method never starts a reader or retries a
        reservation.
        """
        for binding, source in tuple(self._sources.items()):
            if "author" not in binding.roles or source.join_refresh is None:
                continue
            if self._fresh_source_snapshot(binding):
                continue
            started = time.monotonic()
            reason = ("author_refresh_absent" if binding not in self._snapshots
                      else "author_refresh_expired")
            record_diagnostic("author", "author_admission", "unavailable", reason, started)
            joined = await source.join_refresh(discovery)
            if joined is not True:
                continue
            record_diagnostic("author", "author_admission", "observed", "author_refresh_joined", started)
            # The enrolled poller owns its result.  Rechecking the snapshot
            # distinguishes an exact accepted empty observation from absence.
            outcome = "observed" if self._fresh_source_snapshot(binding) else "unavailable"
            reason = "author_refresh_finished" if outcome == "observed" else "author_refresh_absent"
            record_diagnostic("author", "author_admission", outcome, reason, started)

    async def reserve(self, stage, choice, review=None, *, resolve_sender=None,
                      required_capabilities=frozenset()):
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
        if not _still_eligible(source, row.evidence, observed, required_capabilities):
            return None
        # Retain native selection/funding/authentication policy at reservation.
        now = self.clock()
        current = select_route(observed.request, routes=(row.route,), observations=(observed,),
                               now=now, owner_paused=False, pending_original=False,
                               registered_clients={row.route.provider: row.route.client})
        if current.route != row.route:
            return None
        if resolve_sender is not None:
            reserved = resolve_sender(stage, row.route)
            if reserved is not None:
                # The owner's configured output is authoritative for this
                # route. A negative reservation never falls back to a second
                # transport for the same model/source identity.
                return await reserved(stage, choice, review)
        return await source.reserve(stage, choice, review)

    def bind_observer(self, observe_owner, *, installed_discovery=None, _installed_ids=None):
        """The current Native owner explicitly admits the refreshed route set.

        Owner signature: (stage, advertised_qualified_routes) -> OwnerProviderRequest.
        It still owns stage and sender scope, pause, original lineage, capability
        requirements and the exact eligible IDs. Nothing is implicitly added.
        """
        if not callable(observe_owner):
            raise ValueError("The dynamic roster requires the current Native owner")
        if installed_discovery is not None and type(installed_discovery) is not NormalProviderDiscovery:
            raise ValueError("Expected existing Native discovery")
        reserved_ids = set() if _installed_ids is None else _installed_ids

        def installed_adapters():
            adapters = () if installed_discovery is None else installed_discovery.adapters
            reserved_ids.update(adapter.route.route_id for adapter in adapters)
            return adapters

        async def observe(stage):
            if type(stage) is not NativeStage:
                raise Unavailable("Provider observer requires a native stage")
            if (stage.role == "author" and installed_discovery is not None and not any(
                "author" in source.enrollment.roles for source, _ in self._current().values()
            )):
                await self._join_missing_author_refreshes(installed_discovery)
            installed = installed_adapters()
            snapshot = {key: value for key, value in self._current().items() if key not in reserved_ids}
            routes = tuple(a.route for a in installed) + tuple(row.route for _, row in snapshot.values())
            owner = await observe_owner(stage, routes)
            if owner is None or owner is NativeRunner.CONFIGURED:
                return owner
            if type(owner) is not OwnerProviderRequest:
                return observe_provider_request(stage, owner, (), lambda _: None, self.clock)
            current = self._current()
            current_installed = installed_adapters()
            installed = tuple(adapter for adapter in installed
                              if any(other is adapter for other in current_installed))
            installed_ids = {adapter.route.route_id for adapter in installed}
            snapshot = {key: pair for key, pair in snapshot.items()
                        if key not in reserved_ids and key in current
                        and current[key][0] is pair[0] and current[key][1] is pair[1]}
            adapters = installed + tuple(_Adapter(row.route, source.project, source.capabilities)
                                         for source, row in snapshot.values())

            def lookup(identifier):
                if identifier in installed_ids:
                    return installed_discovery.observed(identifier)
                return snapshot[identifier][1].evidence

            return observe_provider_request(stage, owner, adapters, lookup, self.clock)

        return observe

    def install(self, orchestrator, publication, discovery, observe_owner, reserve_installed,
                reserve_other_role, *, pooled_lifecycle_roles=(), resolve_dynamic_sender=None,
                stage_policies=None, managed_projects=None):
        """Install once on the standard Native runtime, retaining fixed ports.

        The caller supplies the same existing fixed-port reserver and owner
        callback as before. A vanished dynamic route never falls back to it.
        """
        if (type(discovery) is not NormalProviderDiscovery or not callable(reserve_installed)
                or (resolve_dynamic_sender is not None and not callable(resolve_dynamic_sender))):
            raise ValueError("Expected existing Native discovery and reservation")
        reserved_ids = {adapter.route.route_id for adapter in discovery.adapters}
        from .stokowski_roster_readback import bind_local_roster_readback
        bind_local_roster_readback(self, discovery, reserved_ids)
        observe_roster = self.bind_observer(observe_owner, installed_discovery=discovery,
                                            _installed_ids=reserved_ids)
        # Core observes and reserves a stage in the same native task. Retain
        # exact sender ownership without a global cache or cross-task state.
        observed_ports = ContextVar("uif_dynamic_provider_ports", default=None)

        async def observe(stage):
            observed_ports.set(None)
            snapshot = await observe_roster(stage)
            if type(snapshot) is ProviderSnapshot:
                fixed = {adapter.route.route_id: adapter for adapter in discovery.adapters}
                observed_ports.set((stage, snapshot.request, snapshot.required_capabilities, {
                    route.route_id: fixed.get(route.route_id) for route in snapshot.routes
                }))
            return snapshot

        async def reserve(stage, choice, review=None):
            observation = observed_ports.get()
            if (observation is None or observation[0] != stage
                    or observation[1] != choice.observation.request
                    or choice.route.route_id not in observation[3]):
                return None
            required = observation[2]
            original = observation[3][choice.route.route_id]
            fixed = {adapter.route.route_id: adapter for adapter in discovery.adapters}
            reserved_ids.update(fixed)
            if original is not None:
                if original is not fixed.get(choice.route.route_id) or original.route != choice.route:
                    return None
                evidence = discovery.observed(choice.route.route_id)
                if not _still_eligible(original, evidence, choice.observation, required):
                    return None
                if review is None:
                    return await reserve_installed(stage, choice)
                return await reserve_installed(stage, choice, review)
            if choice.route.route_id in reserved_ids:
                return None
            return await self.reserve(stage, choice, review, resolve_sender=resolve_dynamic_sender,
                                      required_capabilities=required)

        async def reserve_prepared_fallback(stage, original):
            # No second ordinary observation: its owner would create another
            # operation. Use the exact protected, capability-filtered snapshot
            # and independently recheck each candidate against current bindings.
            async def snapshot_for(_stage):
                return replace(
                    original, now=self.clock(),
                    observations=tuple(row for row in original.observations
                                       if row.route.provider != "openai-responses"),
                )

            async def recheck(_stage, choice):
                route = choice.route
                fixed = {a.route.route_id: a for a in discovery.adapters}
                reserved_ids.update(fixed)
                adapter = fixed.get(route.route_id)
                if adapter is not None:
                    if adapter.route != route:
                        return None
                    evidence = discovery.observed(route.route_id)
                    if not _still_eligible(adapter, evidence, choice.observation,
                                           original.required_capabilities):
                        return None
                    sender = await reserve_installed(stage, choice)
                elif route.route_id in reserved_ids:
                    return None
                else:
                    sender = await self.reserve(
                        stage, choice, resolve_sender=resolve_dynamic_sender,
                        required_capabilities=original.required_capabilities,
                    )
                if type(sender) is ReservedSender and sender.invoke is None:
                    # The raw workflow runner owns its own preparation hook.
                    # It cannot be used after the protected hook already ran.
                    return None
                return sender

            return await provider_pool_reserver(snapshot_for, recheck, reserve_other_role)(stage)

        return install_provider_roster(
            orchestrator, publication, discovery, observe, reserve,
            reserve_other_role, pooled_lifecycle_roles=pooled_lifecycle_roles,
            stage_policies=stage_policies, managed_projects=managed_projects,
            **({"reserve_prepared_author": self._prepared_author,
                "reserve_prepared_fallback": reserve_prepared_fallback}
               if self._prepared_author is not None else {}),
        )
