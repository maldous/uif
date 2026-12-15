"""Feed independently enrolled stock Codex models into the existing Foo roster.

A protected owner supplies a complete, authenticated model observation with
a native port for each model. Catalogue labels alone cannot create a port,
derive an account, renew quota, or downgrade the sandbox. This is source
composition, not a new production account or sender enrollment.
"""

from dataclasses import asdict, dataclass, replace
from math import isfinite
from datetime import UTC, datetime
import time
from typing import Callable

from .handoff_store import digest
from .native_model_adapter import Unavailable
from .provider_discovery import Adapter, MetadataAdapter, NormalProviderDiscovery
from .provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from .quota_handoff import FRESH_SECONDS, SHA, TOKEN
from .stokowski_cloudflare.stock_codex import StockCodexBinding
from .stokowski_dynamic_roster import EnrolledModelSource, ProviderEnrollment, QualifiedModel, QualifiedModelRoster
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
from .stokowski_mixed_routing import MixedRoutingRelease
from .stokowski_native_provider_runner import NativeStage, ReservedSender
from .stokowski_native_stock_assessment import StockNativeAssessmentPort, reserve_stock_native_assessment
from .stokowski_native_stock_author import StockNativeAuthorPort, reserve_stock_native_author
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner
from .stokowski_diagnostics import record_diagnostic

def _stock_diagnostic(role, outcome, reason, started):
    """Bounded observation only; it cannot affect roster or reservation."""
    try:
        record_diagnostic(role, 'author_admission', outcome, reason, started)
    except Exception:
        pass


class StockModelCapacity:
    """One non-transferable local invocation place and cooldown for one account.

    This is neither a quota observation nor a cross-process claim. Existing
    Native ownership and every stock sender's live included-account checks
    remain necessary at the real turn boundary. An unknown/cancelled callback
    does not prove that the provider turn ended. The original outcome remains
    unresolved under existing reconciliation guards; releasing this mutex
    cannot authorize replay or substitute for provider-terminal readback.
    """
    def __init__(self):
        self.busy = False
        self._enrollment = None
        self._identity = None
        self._stocks = set()

    def bind(self, enrollment):
        identity = tuple(getattr(enrollment, key) for key in (
            'provider','client','client_build_sha256','account_sha256','credential_epoch_sha256',
            'workspace_id','project_id','repository'))
        if self._enrollment not in (None, identity):
            raise ValueError('Shared stock capacity belongs to another enrollment')
        self._enrollment = identity

    def register(self, stock):
        identity = (stock.auth_scope_id,stock.socket_path,stock.route.user_id,stock.route.plan_type)
        if self._identity not in (None, identity):
            raise ValueError('Shared stock capacity belongs to another private account')
        self._identity = identity
        self._stocks.add(stock)

    def cooling(self):
        values = [s._cooldown_until for s in self._stocks if s._cooldown_until is not None]
        return bool(values) and datetime.now(UTC) < max(values)

    def enter(self):
        if self.busy or self.cooling():
            return False
        self.busy = True
        return True

    def leave(self):
        values = [s._cooldown_until for s in self._stocks if s._cooldown_until is not None]
        if values:
            until = max(values)
            for stock in self._stocks:
                stock._cooldown_until = until
        self.busy = False


@dataclass(frozen=True)
class FooStockModelObservation:
    """One native port, its exact enrolled adapter and authenticated evidence."""

    port: StockNativeAssessmentPort | StockNativeAuthorPort
    adapter: Adapter
    evidence: object
    expires_at: float


@dataclass(frozen=True)
class FooStockModelOwner:
    enrollment: ProviderEnrollment
    # Async full snapshot; empty is a positive withdrawal, None is unknown.
    read_qualified: Callable
    # Required for Author: observe the retained exact route independently of
    # model refresh, so an old original can settle after its model disappears.
    read_terminal_route: Callable | None = None
    capacity: StockModelCapacity | None = None


def _matches(item, enrollment, native_owner, role, now):
    if (type(item) is not FooStockModelObservation
            or type(item.port) is not (StockNativeAssessmentPort if role == "assess" else StockNativeAuthorPort)
            or type(item.adapter) is not Adapter or item.adapter.route != item.port.route
            or not callable(item.adapter.project)
            or item.adapter.capabilities is not None and not callable(item.adapter.capabilities)
            or not enrollment.permits(item.port.route)
            or type(item.port.route.route_id) is not str or not TOKEN.fullmatch(item.port.route.route_id)
            or item.port.route.roles != frozenset({role})
            or type(item.port.stock) is not StockCodexBinding
            or item.port.stock.route.model != item.port.route.model or item.evidence is None
            or type(item.expires_at) not in (int, float) or not isfinite(item.expires_at)
            or not now < item.expires_at <= now + FRESH_SECONDS):
        return False
    if role == "author":
        return True
    owner = item.port.owner
    return type(owner) is OrdinaryRouteOwner and (
        owner.workspace_root, owner.workspace_id, owner.project_id, owner.repository, owner.assessment_source
    ) == (
        native_owner.workspace_root, native_owner.workspace_id, native_owner.project_id,
        native_owner.repository, native_owner.assessment_source,
    )


def _builder(owner, role):
    if type(owner) is not FooStockModelOwner or type(owner.enrollment) is not ProviderEnrollment:
        raise ValueError("Expected a protected stock Codex model owner")
    enrolled = owner.enrollment
    if owner.capacity is not None:
        if type(owner.capacity) is not StockModelCapacity:
            raise ValueError('Expected an enrolled shared stock capacity')
        owner.capacity.bind(enrolled)
    if ((enrolled.provider, enrolled.client, enrolled.repository, enrolled.roles)
            != ("codex", "codex", "maldous/uif", frozenset({role}))
            or not all(type(value) is str and SHA.fullmatch(value) for value in (
                enrolled.client_build_sha256, enrolled.account_sha256, enrolled.credential_epoch_sha256,
            ))
            or not callable(owner.read_qualified)
            or role == "author" and not callable(owner.read_terminal_route)):
        raise ValueError("Expected an exact stock Codex role and enrolled account")

    def prepare(base, _publication):
        if (type(base) is not MixedRoutingRelease or type(base.model_roster) is not QualifiedModelRoster
                or type(base.discovery) is not NormalProviderDiscovery
                or type(base.observe_owner) is not OrdinaryRouteOwner
                or (enrolled.workspace_id, enrolled.project_id, enrolled.repository) != (
                    base.observe_owner.workspace_id, base.observe_owner.project_id, base.observe_owner.repository,
                )):
            raise ValueError("Stock model owner differs from the installed Foo project")
        roster, discovery = base.model_roster, base.discovery
        static_ids = {route.route_id for route in base.observe_owner.routes}
        static_models = {route.model for route in base.observe_owner.routes
                         if enrolled.permits(route) and route.roles == frozenset({role})}
        diagnostic = "dynamic-stock-codex-" + role + "-" + digest(asdict(replace(enrolled, roles=())))[:20]
        current, last = {}, -1
        busy = False
        capacity = owner.capacity

        async def refresh():
            nonlocal current, last
            started=time.monotonic()
            rows = await owner.read_qualified()
            now = roster.clock()
            if (type(rows) is not tuple or type(now) not in (int, float) or not isfinite(now)
                    or now <= last or any(not _matches(item, enrolled, base.observe_owner, role, now) for item in rows)):
                _stock_diagnostic(role, 'invalid_response','stock_refresh_invalid',started);return None
            if capacity is not None:
                try:
                    for item in rows:
                        capacity.register(item.port.stock)
                except (ValueError, AttributeError):
                    _stock_diagnostic(role, 'invalid_response','stock_capacity_invalid',started);return None
            candidate = {item.port.route.route_id: item for item in rows}
            if (len(candidate) != len(rows) or len({item.port.route.model for item in rows}) != len(rows)
                    or set(candidate) & static_ids or any(item.port.route.model in static_models for item in rows)):
                _stock_diagnostic(role, 'invalid_response','stock_route_collision',started);return None
            accept(tuple(QualifiedModel(item.port.route, item, item.expires_at) for item in rows),
                   observed_at=now, expires_at=max((item.expires_at for item in rows), default=now + FRESH_SECONDS))
            current, last = candidate, now
            _stock_diagnostic(role, 'empty' if not rows else 'observed',
                'stock_qualified_empty' if not rows else 'stock_qualification_observed',started)
            return {"qualified_models": len(rows)}

        async def join_refresh(installed_discovery):
            if type(installed_discovery) is not NormalProviderDiscovery:
                return False
            return await installed_discovery.join_registered_refresh(diagnostic)

        def project(item, request):
            if (type(request) is not PoolRequest or request.role != role or request.intent != "new"
                    or not _matches(item, enrolled, base.observe_owner, role, roster.clock())):
                return None
            result = item.adapter.project(item.evidence, request)
            if (type(result) is RouteAvailability and result.route == item.port.route and result.request == request
                    and result.included_only is True and result.fallback_disabled is True):
                return result
            return None

        def capabilities(item, request):
            fn = item.adapter.capabilities
            return fn(item.evidence, request) if fn is not None else None

        async def reserve(stage, choice, review):
            started=time.monotonic()
            if busy or capacity is not None and (capacity.busy or capacity.cooling()):
                _stock_diagnostic(role, 'hold','stock_reservation_busy',started);return None
            if (review is not None or type(stage) is not NativeStage or stage.role != role
                    or type(choice) is not PoolSelection or type(choice.route) is not ProviderRoute):
                _stock_diagnostic(role, 'invalid_response','stock_reservation_context_invalid',started);return None
            item = current.get(choice.route.route_id)
            if (item is None or item.port.route != choice.route or type(choice.observation) is not RouteAvailability
                    or project(item, choice.observation.request) != choice.observation):
                _stock_diagnostic(role, 'unavailable','stock_reservation_evidence_changed',started);return None
            fn = reserve_stock_native_assessment if role == "assess" else reserve_stock_native_author
            selected = await fn(stage, choice, item.port)
            if (type(selected) is not ReservedSender or not callable(selected.invoke)
                    or (selected.stage, selected.route_id, selected.client, selected.model, selected.invocation)
                    != (stage, choice.route.route_id, choice.route.client, choice.route.model,
                        choice.observation.request.operation_id)):
                _stock_diagnostic(role, 'unavailable','stock_reservation_refused',started);return None

            async def invoke(call):
                # Multiple model bindings for this enrollment share a local
                # place; per-model port reservation and live account checks
                # still own the effect boundary and the unknown-outcome hold.
                nonlocal busy
                if busy or current.get(choice.route.route_id) is not item or roster.clock() >= item.expires_at:
                    raise Unavailable("Stock Codex enrollment is busy or no longer qualified")
                if capacity is not None and not capacity.enter():
                    raise Unavailable('Stock Codex account capacity or cooldown unavailable')
                busy = True
                try:
                    return await selected.invoke(call)
                finally:
                    if capacity is not None:
                        capacity.leave()
                    busy = False

            return replace(selected, invoke=invoke, selected_route=choice.route)

        mounted = replace(base, discovery=NormalProviderDiscovery(
            discovery.adapters, clock=discovery.clock, interval=discovery.interval, timeout=discovery.timeout,
            diagnostics=(*discovery.diagnostics, MetadataAdapter(diagnostic, refresh, lambda value, **_: value)),
        ))
        accept = roster.bind_source(EnrolledModelSource(
            enrolled, project, capabilities, reserve, join_refresh,
        ))
        return mounted

    return prepare


def stock_assess_model_feed(base, *, owner):
    """Return the Assess release with one protected rolling stock model feed."""
    return _builder(owner, "assess")(base, None)


def stock_author_model_roster_ports(owner):
    """Compose protected model observations and independent terminal readback."""
    prepare = _builder(owner, "author")
    return FooAuthorSenderPorts(owner.enrollment, prepare, owner.read_terminal_route)
