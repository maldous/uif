"""Source-only advisor for owner-admitted, separately qualified provider routes.

Selection never acquires proof, reserves capacity, makes a transport call, or
grants authority. Supply observations produced by the real admitted adapters;
a structurally valid observation is not authentication. The existing Pool and
the fenced effect receiver must independently verify and consume their bindings.
"""

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import re

from .handoff_store import digest
from .quota_handoff import FRESH_SECONDS, SHA, TOKEN, LinearKey
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer, exact_free_model

# Routes still require an exact owner enrollment and sender. The capped
# Responses lane is distinct from the included-only grant lane.
_CLIENT = {
    "codex": "codex",
    "cloudflare": "workers-ai",
    "groq": "opencode",
    "openrouter": "opencode",
    "openai-responses": "responses",
    "openai-responses-capped": "responses",
}
_ROLES = frozenset({"assess", "author", "review", "publish"})
_INTENTS = frozenset({"new", "continuation", "retry"})
_HELD = frozenset({"throttled", "hard-quota", "soft-quota", "auth-failure", "transient", "unknown"})
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_MODEL = re.compile(r"[A-Za-z0-9@][A-Za-z0-9@./_:-]{0,191}")
_OPENROUTER_FREE_MODEL = re.compile(r"[a-z0-9_.-]+/[a-z0-9_.-]+:free")


def _match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _time(value):
    # NaN, infinities, booleans and out-of-range timestamps do not qualify.
    return type(value) in (int, float) and 0 <= value < 2**53


@dataclass(frozen=True)
class ProviderRoute:
    route_id: str
    provider: str
    client: str
    model: str
    client_build_sha256: str
    account_sha256: str
    credential_epoch_sha256: str
    adapter_route_sha256: str
    workspace_id: str
    project_id: str
    repository: str
    roles: frozenset[str]


@dataclass(frozen=True)
class IncludedResponsesRequest:
    opt_in: bool
    payload_sha256: str
    deadline: float
    upper_microusd: int


@dataclass(frozen=True)
class IncludedResponsesGrant:
    # The separately qualified adapter's exact dataclass types are checked
    # at use, not inferred from the shape of an object supplied by a caller.
    route: object
    evidence: object
    receipt_sha256: str
    request_bound_sha256: str
    unsettled_upper_microusd: int


@dataclass(frozen=True)
class PoolRequest:
    key: LinearKey
    repository: str
    source_sha256: str
    scope_sha256: str
    operation_id: str
    purpose: str
    role: str
    intent: str
    route_ids: tuple[str, ...]
    original_route: ProviderRoute | None = None
    author_account_sha256: str | None = None
    responses: IncludedResponsesRequest | None = None
    author_model: str | None = None
    openrouter_author_credential_epoch_sha256: str | None = None


@dataclass(frozen=True)
class CappedResponsesBudget:
    """Authenticated owner readback; not account balance or a provider cutoff."""

    daily_limit_microusd: int
    remaining_microusd: int
    max_request_microusd: int


@dataclass(frozen=True)
class RouteAvailability:
    route: ProviderRoute
    request: PoolRequest
    classification: str
    observed_at: float
    expires_at: float
    receipt_sha256: str
    included_only: bool
    fallback_disabled: bool
    can_reserve: bool
    responses_grant: IncludedResponsesGrant | None = None
    openrouter_offer: ExactOpenRouterOffer | None = None
    capped_responses: CappedResponsesBudget | None = None


@dataclass(frozen=True)
class PoolSelection:
    route: ProviderRoute | None
    observation: RouteAvailability | None
    hold: str | None
    rejected: tuple[tuple[str, str], ...] = ()


def responses_request_binding(request: PoolRequest, route: ProviderRoute) -> str:
    """Canonical quote binding for an already admitted Responses request/route."""
    # For continuation/retry the caller also verifies original_route == route.
    body = asdict(replace(request, original_route=None))
    if body["openrouter_author_credential_epoch_sha256"] is None:
        del body["openrouter_author_credential_epoch_sha256"]
    return digest({
        "schema": "uif-included-responses-request/1",
        "request": body,
        "route": {**asdict(route), "roles": sorted(route.roles)},
    })


def _valid_request(request):
    if (type(request) is not PoolRequest or type(request.key) is not LinearKey
            or not _match(_REPO, request.repository)
            or not _match(SHA, request.source_sha256) or not _match(SHA, request.scope_sha256)
            or not _match(TOKEN, request.operation_id)
            or type(request.purpose) is not str or request.purpose != "ordinary-software"
            or type(request.role) is not str or request.role not in _ROLES
            or type(request.intent) is not str or request.intent not in _INTENTS
            or type(request.route_ids) is not tuple or not request.route_ids
            or not all(_match(TOKEN, route_id) for route_id in request.route_ids)
            or len(request.route_ids) != len(set(request.route_ids))):
        return False
    if request.role == "review":
        if not _match(SHA, request.author_account_sha256) or (
            request.author_model is not None and not _match(_MODEL, request.author_model)
        ):
            return False
        epoch = request.openrouter_author_credential_epoch_sha256
        if epoch is not None and (not _match(SHA, epoch) or request.author_model is None):
            return False
    elif any(value is not None for value in (
        request.author_account_sha256, request.author_model,
        request.openrouter_author_credential_epoch_sha256,
    )):
        return False
    if request.intent == "new":
        return request.original_route is None
    return (type(request.original_route) is ProviderRoute
            and _match(TOKEN, request.original_route.route_id)
            and request.route_ids == (request.original_route.route_id,))


def review_route_is_distinct(route: ProviderRoute, request: PoolRequest) -> bool:
    """Apply model and account separation to the sealed author lineage."""
    from .stokowski_trial_openrouter_readback import EXACT_MODEL, EXACT_REVIEW_MODEL, MODEL, REVIEW_MODEL

    aliases = {MODEL: EXACT_MODEL, REVIEW_MODEL: EXACT_REVIEW_MODEL}
    author_model = aliases.get(request.author_model, request.author_model)
    review_model = aliases.get(route.model, route.model)
    if author_model == review_model:
        return False
    if route.account_sha256 != request.author_account_sha256:
        return True
    if not (
        request.repository == "maldous/uif"
        and request.key.workspace_id == "af4f493a-b39f-4eaf-a9b4-ed11debdf98c"
        and request.key.project_id == "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
        and (route.provider, route.client, route.roles) == ("openrouter", "opencode", frozenset({"review"}))
    ):
        return False
    if request.key.issue_id == "1c3c18ec-c9e6-4797-a9e5-a124f8c32432":
        # Keep retained trial evidence interpretable under its original policy.
        return (
            request.scope_sha256 == "6320064e1fffb283ac96080d0445fad46126432becca22bc8dc7338631ab28e3"
            and (author_model, review_model) == (EXACT_MODEL, EXACT_REVIEW_MODEL)
        )
    return (
        exact_free_model(request.author_model) and exact_free_model(route.model)
        and request.openrouter_author_credential_epoch_sha256 == route.credential_epoch_sha256
    )


def _route_hold(route, request, registered_clients):
    clients = _CLIENT if registered_clients is None else registered_clients
    if (type(route.provider) is not str or route.provider not in clients
            or type(route.client) is not str or route.client != clients[route.provider]):
        return "provider-not-allowlisted" if registered_clients is None else "sender-unregistered"
    if (not _match(_MODEL, route.model)
            or route.model.lower().rsplit("/", 1)[-1].split(":", 1)[0] in {"auto", "default", "latest"}
            or not all(_match(SHA, value) for value in (
                route.client_build_sha256, route.account_sha256, route.credential_epoch_sha256,
                route.adapter_route_sha256))
            or type(route.workspace_id) is not str or type(route.project_id) is not str
            or not _match(_REPO, route.repository)
            or type(route.roles) is not frozenset
            or not route.roles or not route.roles <= _ROLES):
        return "route-invalid"
    if route.provider == "openrouter" and not _match(_OPENROUTER_FREE_MODEL, route.model):
        return "openrouter-free-model-required"
    if route.provider == "openai-responses-capped" and (
        route.client != "responses" or route.roles != frozenset({"assess"})
        or route.repository != "maldous/uif" or request.role != "assess"
        or request.intent != "new"
    ):
        return "capped-responses-assess-only"
    if route.provider == "openai-responses":
        call = request.responses
        if (type(call) is not IncludedResponsesRequest or call.opt_in is not True
                or not _match(SHA, call.payload_sha256) or not _time(call.deadline)
                or type(call.upper_microusd) is not int
                or not 0 < call.upper_microusd < 2**63):
            return "responses-explicit-included-request-required"
    if (route.workspace_id != request.key.workspace_id
            or route.project_id != request.key.project_id
            or route.repository != request.repository
            or request.role not in route.roles):
        return "route-out-of-scope"
    if request.original_route is not None and route != request.original_route:
        return "original-route-drift"
    if request.role == "review" and not review_route_is_distinct(route, request):
        return "independent-review-required"
    return None


def _responses_grant_hold(observation, route, request, now):
    call, grant = request.responses, observation.responses_grant
    if type(grant) is not IncludedResponsesGrant:
        return "responses-typed-grant-required"
    if (not _match(SHA, grant.receipt_sha256) or grant.receipt_sha256 != observation.receipt_sha256
            or not _match(SHA, grant.request_bound_sha256)
            or grant.request_bound_sha256 != responses_request_binding(request, route)):
        return "responses-grant-binding-mismatch"

    # This independent provider policy may be absent in an uncomposed build.
    # Absence does not disable the other admitted families or enable metered use.
    try:
        from .openai_quota_admission import ApiCreditEvidence, ApiRoute, allows_openai_api
    except ImportError:
        return "responses-adapter-unavailable"
    adapter_route = grant.route
    if type(adapter_route) is not ApiRoute or type(grant.evidence) is not ApiCreditEvidence:
        return "responses-typed-grant-required"
    if (type(adapter_route.operation) is not str or adapter_route.operation != "responses.create"
            or type(adapter_route.model) is not str or type(adapter_route.credential_epoch) is not str
            or adapter_route.model != route.model
            or adapter_route.credential_epoch != route.credential_epoch_sha256):
        return "responses-grant-binding-mismatch"
    if call.deadline > observation.expires_at:
        return "responses-included-grant-unproved"

    try:
        admitted = allows_openai_api(
            adapter_route, grant.evidence,
            intent="continue" if request.intent == "continuation" else request.intent,
            now=datetime.fromtimestamp(now, timezone.utc),
            deadline=datetime.fromtimestamp(call.deadline, timezone.utc),
            unsettled_upper_microusd=grant.unsettled_upper_microusd,
            request_upper_microusd=call.upper_microusd,
        )
    except (OverflowError, OSError, ValueError):
        return "responses-included-grant-unproved"
    if not admitted:
        return "responses-included-grant-unproved"
    if (route.adapter_route_sha256 != digest(asdict(adapter_route))
            # Project scope remains in the route fingerprint. Projects at the
            # same organization are not different accounts for reviewer checks.
            or route.account_sha256 != digest({"organization": adapter_route.organization})
            or grant.evidence.observed_at.timestamp() != observation.observed_at
            or grant.evidence.valid_until.timestamp() < observation.expires_at):
        return "responses-grant-binding-mismatch"
    return None


def _availability_hold(observation, route, request, now, *, registered=False):
    if observation.route != route or observation.request != request:
        return "evidence-binding-mismatch"
    if (not _time(observation.observed_at) or not _time(observation.expires_at)
            or not _match(SHA, observation.receipt_sha256)
            or type(observation.classification) is not str):
        return "evidence-invalid"
    if (not observation.observed_at <= now < observation.expires_at
            or now - observation.observed_at > FRESH_SECONDS):
        return "evidence-stale"
    if observation.classification != "available":
        return (observation.classification
                if observation.classification in _HELD else "evidence-invalid")
    # The provider adapter, not a shared cost flag, establishes availability
    # for signed-in Codex and Groq. Keep the existing Cloudflare ceiling and
    # the separately scoped OpenRouter free-key and Responses API policies.
    if route.provider == "openai-responses-capped":
        quote = observation.capped_responses
        if (type(quote) is not CappedResponsesBudget
                or observation.included_only is not False
                or observation.fallback_disabled is not True
                or observation.can_reserve is not True
                or observation.responses_grant is not None
                or observation.openrouter_offer is not None
                or any(type(v) is not int for v in (quote.daily_limit_microusd,
                                                     quote.remaining_microusd,
                                                     quote.max_request_microusd))
                or quote.daily_limit_microusd != 1_000_000
                or not 0 < quote.max_request_microusd <= quote.remaining_microusd <= quote.daily_limit_microusd):
            return "capped-responses-owner-budget-unconfirmed"
        return None
    if observation.capped_responses is not None:
        return "capped-responses-budget-out-of-scope"
    if observation.fallback_disabled is not True or (
        (registered or route.provider in {"cloudflare", "openrouter", "openai-responses"})
        and observation.included_only is not True
    ):
        return "included-only-routing-unproved"
    offer = observation.openrouter_offer
    ordinary_shared = (
        request.role == "review" and route.provider == "openrouter"
        and request.key.issue_id != "1c3c18ec-c9e6-4797-a9e5-a124f8c32432"
        and route.account_sha256 == request.author_account_sha256
    )
    if (offer is not None or ordinary_shared) and (
        type(offer) is not ExactOpenRouterOffer or route.provider != "openrouter"
        or (offer.model, offer.role) != (route.model, request.role) or not offer.current(now)
    ):
        return "exact-openrouter-offer-unproved"
    if observation.can_reserve is not True:
        return "capacity-unproved"
    if route.provider == "openai-responses":
        return _responses_grant_hold(observation, route, request, now)
    return None


def select_route(request, *, routes, observations, now, owner_paused, pending_original,
                 route_order=None, allocation_position=None, registered_clients=None):
    """Choose only from this request's routes.

    Every configured route is one project/role binding, and each observation is
    exact to the contemplated operation. An optional evaluation order must be
    a permutation of the admitted route IDs. A native scheduler may instead
    pass its already-reserved, shared allocation position for a fresh operation;
    this rotates only the exact request roster. It does not retain state,
    reserve capacity, or change the request. The caller must separately enforce
    custody, atomic reservation and the original-operation fence before dispatch.
    """
    if owner_paused is not False:
        return PoolSelection(None, None, "owner-paused-or-unknown")
    if pending_original is not False:
        return PoolSelection(None, None, "original-operation-reconciliation-required")
    if type(routes) is not tuple or type(observations) is not tuple or not _time(now):
        return PoolSelection(None, None, "pool-input-unavailable")
    if not _valid_request(request):
        return PoolSelection(None, None, "request-not-admitted")
    if registered_clients is not None and (
        type(registered_clients) is not dict or any(
            not _match(TOKEN, provider) or not _match(TOKEN, client)
            for provider, client in registered_clients.items()
        )
    ):
        return PoolSelection(None, None, "sender-registry-invalid")
    if route_order is None:
        if allocation_position is None:
            route_order = request.route_ids
        elif (request.intent != "new" or type(allocation_position) is not int
              or allocation_position < 0):
            return PoolSelection(None, None, "allocation-position-invalid")
        else:
            offset = allocation_position % len(request.route_ids)
            route_order = request.route_ids[offset:] + request.route_ids[:offset]
    elif allocation_position is not None:
        return PoolSelection(None, None, "allocation-position-conflicts-with-route-order")
    elif (type(route_order) is not tuple or len(route_order) != len(request.route_ids)
            or any(type(route_id) is not str for route_id in route_order)
            or set(route_order) != set(request.route_ids)):
        return PoolSelection(None, None, "route-order-invalid")

    rejected = []
    for route_id in route_order:
        matching = [route for route in routes
                    if type(route) is ProviderRoute and type(route.route_id) is str
                    and route.route_id == route_id]
        if len(matching) != 1:
            rejected.append((route_id, "route-unregistered" if not matching else "route-ambiguous"))
            continue
        route = matching[0]
        hold = _route_hold(route, request, registered_clients)
        if hold is not None:
            rejected.append((route_id, hold))
            continue
        rows = [row for row in observations if type(row) is RouteAvailability
                and type(row.route) is ProviderRoute and type(row.route.route_id) is str
                and row.route.route_id == route_id]
        applicable = [row for row in rows if type(row.request) is PoolRequest and row.request == request]
        if len(applicable) != 1:
            reason = ("evidence-ambiguous" if applicable else
                      "evidence-binding-mismatch" if rows else "evidence-missing")
            rejected.append((route_id, reason))
            continue
        observation = applicable[0]
        hold = _availability_hold(observation, route, request, now,
                                  registered=registered_clients is not None)
        if hold is None:
            return PoolSelection(route, observation, None, tuple(rejected))
        rejected.append((route_id, hold))
    return PoolSelection(None, None, "no-admitted-route", tuple(rejected))
