"""A rolling model set for one already-enrolled private stock Author account.

The protected owner supplies a fully bound sender for each qualified model.
The authenticated catalogue can add/withdraw those senders from discovery; it
cannot qualify an unknown model, change an account or fabricate a write grant.
All models share the existing account's capacity and per-turn live checks.
"""
from dataclasses import dataclass
from math import isfinite

from .handoff_store import require
from .provider_pool import ProviderRoute
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
from .stokowski_foo_stock_author_site import (
    FooStockAuthorSender, StockAuthorMetadata, StockAuthorModelCatalogue,
    read_private_stock_author_catalogue, stock_author_release_ports,
)
from .stokowski_foo_stock_model_feed import (
    FooStockModelObservation, FooStockModelOwner, StockModelCapacity, stock_author_model_roster_ports,
)


@dataclass(frozen=True)
class PrivateStockAuthorModels:
    sender_ports: FooAuthorSenderPorts
    # Protected source lookup, not an admission. Retired recipes remain present
    # so independently verified original receipts can recover their exact port.
    port_for_route: object
    routes: tuple[ProviderRoute, ...]


def build_private_stock_author_models(*, senders, enrollment):
    """Construct ports without RPC/threads; refresh one complete same-peer snapshot.

    Every supplied sender already owns its model-specific capability adapter,
    grant reader, private-policy verifier and thread tool policy. Preserve those
    callbacks; no model name is promoted into a capability by this adapter.
    """
    require(type(senders) is tuple and 1 <= len(senders) <= 128 and type(enrollment) is ProviderEnrollment
            and enrollment.roles == frozenset({'author'}), 'stock_model_owner_binding')
    seed = senders[0]
    require(type(seed) is FooStockAuthorSender, 'stock_model_owner_seed')
    identity = lambda item: (item.release, item.stock.auth_scope_id, item.stock.socket_path,
                            item.stock.route.user_id, item.stock.route.plan_type, item.limit_id,
                            item.thread_tool_policy)
    require(all(type(sender) is FooStockAuthorSender and enrollment.permits(sender.route)
                and sender.route.roles == frozenset({'author'})
                and sender.stock.route.model == sender.route.model and identity(sender) == identity(seed)
                for sender in senders), 'stock_model_owner_account_changed')
    by_route = {sender.route.route_id: sender for sender in senders}
    require(len(by_route) == len(senders) and len({s.route.model for s in senders}) == len(senders),
            'stock_model_owner_ambiguous')
    # Validate every original sender before changing the release or building a
    # receiver. These finalizers only bind source, never send or grant work.
    finalizers = {s.route.route_id: stock_author_release_ports(s)[0] for s in senders}
    ports = {}
    capacity = StockModelCapacity()
    prepared = False

    def port_for_route(route):
        require(type(route) is ProviderRoute, 'stock_model_retained_route')
        if not prepared:
            return None
        port = ports.get(route.route_id)
        return port if port is not None and port.route == route else None

    def terminal_route(admission, receipt):
        if type(receipt) is not dict:
            return None
        sender = by_route.get(receipt.get('route_id'))
        if sender is None or port_for_route(sender.route) is None:
            return None
        return stock_author_release_ports(sender)[1](admission, receipt)

    def prepare(base, publication):
        nonlocal prepared
        require(not prepared, 'stock_model_owner_already_prepared')
        for key, finalize in finalizers.items():
            ports[key] = finalize(base, publication).stock_author
        clock = base.discovery.clock
        peer = ports[seed.route.route_id]

        async def qualified():
            catalogue = await read_private_stock_author_catalogue(peer, clock=clock)
            now = clock()
            if (type(catalogue) is not StockAuthorModelCatalogue or catalogue.route != seed.route
                    or type(catalogue.models) is not frozenset
                    or type(catalogue.ordinary_usage_allowed) is not bool
                    or not all(type(t) in (int, float) and isfinite(t) for t in (
                        catalogue.observed_at, catalogue.expires_at, now))
                    or not catalogue.observed_at <= now < catalogue.expires_at <= now + 30
                    or any(sender.owner_pid() != catalogue.peer_pid
                           or sender.credential_epoch() != sender.route.credential_epoch_sha256
                           for sender in senders)):
                return None
            if not catalogue.ordinary_usage_allowed:
                return ()  # Proven account quota hold withdraws every model.
            return tuple(FooStockModelObservation(ports[sender.route.route_id], sender.author_adapter,
                StockAuthorMetadata(sender.route, catalogue.observed_at, catalogue.expires_at),
                catalogue.expires_at) for sender in senders if sender.route.model in catalogue.models)

        owner = FooStockModelOwner(enrollment, qualified, terminal_route, capacity)
        result = stock_author_model_roster_ports(owner).prepare_release(base, publication)
        prepared = True
        return result

    return PrivateStockAuthorModels(FooAuthorSenderPorts(enrollment, prepare, terminal_route), port_for_route,
                                    tuple(sender.route for sender in senders))
