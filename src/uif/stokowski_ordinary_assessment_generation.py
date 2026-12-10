"""Publish scoped ordinary assessments on the existing public catalogue event."""

import ast
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from .provider_discovery import MetadataAdapter
from .provider_pool import ProviderRoute
from .stokowski_ordinary_hosted_ports import _offer_route_digest, ordinary_openrouter_adapter
from .stokowski_ordinary_openrouter import exact_openrouter_offers
from .stokowski_ordinary_hosted_review_site import review_bindings
from .stokowski_trial_hosted_site import ordinary_endpoint
from .stokowski_trial_hosted_transport import bind_hosted_account_reader


def lineage(route):
    return (route.workspace_id, route.project_id, route.repository,
            route.client_build_sha256, route.account_sha256, route.credential_epoch_sha256)


def ordinary_assessment(route):
    return (type(route) is ProviderRoute and (route.provider, route.client, route.roles)
            == ("openrouter", "opencode", frozenset({"assess"})))


@dataclass(frozen=True)
class OrdinaryAssessmentAuthority:
    """Independent owner account descriptor paired to the installed worker epoch."""

    owner_account: ProviderRoute
    worker_build_sha256: str
    worker_pid: object

    @classmethod
    def from_protected_inputs(cls, *, review_config, review_config_sha256,
                              worker_runtime, worker_runtime_sha256, worker_pid):
        # The site selects these pins through the existing protected owner;
        # never derive either expected pin from an untrusted copy of its bytes.
        account = review_bindings(review_config, review_config_sha256)[0].route
        if (type(worker_runtime) is not bytes
                or sha256(worker_runtime).hexdigest() != worker_runtime_sha256
                or not callable(worker_pid)):
            raise ValueError("Pinned ordinary worker runtime and identity reader required")
        with ZipFile(BytesIO(worker_runtime)) as archive:
            member = archive.getinfo("uif/stokowski_trial_openrouter_readback.py")
            if member.file_size > 65536:
                raise ValueError("Ordinary credential epoch source invalid")
            source = ast.parse(archive.read(member))
        epochs = [node.value.value for node in source.body if isinstance(node, ast.Assign)
                  and isinstance(node.value, ast.Constant)
                  and any(getattr(target, "id", None) == "KEY_SHA256" for target in node.targets)]
        if (epochs != [account.credential_epoch_sha256]
                or account.account_sha256 == account.credential_epoch_sha256):
            raise ValueError("Worker key epoch differs from independently pinned account")
        return cls(account, worker_runtime_sha256, worker_pid)

    def lineage(self):
        account = self.owner_account
        return (account.workspace_id, account.project_id, account.repository,
                self.worker_build_sha256, account.account_sha256, account.credential_epoch_sha256)


@dataclass(frozen=True)
class AssessmentGeneration:
    routes: tuple[ProviderRoute, ...] = ()


class OrdinaryAssessmentGenerations:
    def __init__(self, *, discovery, catalogue, seed_routes, resolve, authority):
        if not seed_routes or not all(map(ordinary_assessment, seed_routes)) or not callable(resolve):
            raise ValueError("Dynamic assessment requires an existing protected owner enrollment")
        if (type(authority) is not OrdinaryAssessmentAuthority
                or any(lineage(route) != authority.lineage() for route in seed_routes)):
            raise ValueError("Seed routes do not match independently protected assessment account")
        self.current = AssessmentGeneration()
        self._seen_routes = {route.route_id: route for route in seed_routes}
        seed_endpoints = {route.adapter_route_sha256: route for route in seed_routes}
        if len(seed_endpoints) != len(seed_routes):
            raise ValueError("Existing ordinary assessment endpoint enrollment is ambiguous")
        latest = None
        endpoint = ordinary_endpoint("assess")

        async def account(offer):
            return await bind_hosted_account_reader(endpoint, offer=offer, worker_pid=authority.worker_pid)()

        async def refresh():
            nonlocal latest
            snapshot = await catalogue.read()
            now = discovery.clock()
            offers = {_offer_route_digest(offer): offer
                      for offer in exact_openrouter_offers(snapshot, role="assess", now=now)}
            routes = resolve(snapshot, now) if offers else ()
            if (type(routes) is not tuple or len(routes) > len(offers) or any(
                not ordinary_assessment(route) or lineage(route) != authority.lineage()
                or route.adapter_route_sha256 not in offers
                or offers[route.adapter_route_sha256].model != route.model
                or (route.route_id in self._seen_routes and self._seen_routes[route.route_id] != route)
                for route in routes
            )):
                raise ValueError("Assessment generation differs from enrolled account or exact offer")
            routes = tuple(seed_endpoints.get(route.adapter_route_sha256, route) for route in routes)
            if len({route.adapter_route_sha256 for route in routes}) != len(routes):
                raise ValueError("Duplicate exact assessment endpoints in refreshed generation")
            replacement = tuple(sorted(routes, key=lambda route: route.route_id))
            if replacement != self.current.routes:
                adapters = tuple(ordinary_openrouter_adapter(
                    route, catalogue=lambda: latest, account=account, clock=discovery.clock,
                ) for route in replacement)
                discovery.replace_ordinary_assessment_adapters(adapters)
                self._seen_routes.update((route.route_id, route) for route in replacement)
                self.current = AssessmentGeneration(replacement)
            latest = snapshot
            return snapshot

        self.diagnostic = MetadataAdapter("ordinary-openrouter-catalogue", refresh, catalogue.describe)
        # Original intents retain selected_route and openrouter_offer durably.
        # This registry never reconciles or resends a report-unknown original.
