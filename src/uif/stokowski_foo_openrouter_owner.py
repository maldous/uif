"""Assemble the protected ordinary OpenRouter Author receiver without launching it."""

from dataclasses import dataclass
from pathlib import Path
from .provider_pool import ProviderRoute

from .stokowski_foo_openrouter_relay import serve_isolated_author_relay
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_trial_author_transport import OrdinaryAuthorEndpoint
from .stokowski_trial_core_binding import OrdinaryCoreAuthorScope
from .stokowski_trial_foo_site import OrdinaryAuthorOwner, OrdinaryAuthorReceiverFactory


_WORKSPACES = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")
_RECEIPTS = Path("/var/lib/uif-ordinary-author")


@dataclass(frozen=True)
class EnrolledOpenRouterOwner:
    """An exact scope and ports supplied by the protected Foo owner site.

    `bind_supervisor` returns the existing isolated launch callback. It receives
    the relay serving function so the owner can bind it to its genuine
    per-original journal, peer readback and one-time child reservation.
    No account or supervisor material is obtained from the caller.
    Binding only constructs the launch callback; it must not start work.
    """

    scope: OrdinaryCoreAuthorScope
    bind_supervisor: object
    read_account: object


def assemble_openrouter_owner(*, endpoint, workspace, publication, resolve_enrolled_owner):
    """Return the factory consumed by the pinned ordinary receiver configuration.

    The existing receiver verifies the retained Native original before it
    calls the returned resolver. Constructing the factory does not resolve
    credentials, open a listener, or prepare an issue workspace.
    """
    if (type(endpoint) is not OrdinaryAuthorEndpoint or not isinstance(workspace, Path)
            or workspace.parent != _WORKSPACES or not callable(resolve_enrolled_owner)):
        raise ValueError("Expected a protected ordinary OpenRouter Author receiver")

    def resolve(route, offer):
        if (type(route) is not ProviderRoute or type(offer) is not ExactOpenRouterOffer
                or (route.provider, route.client, route.repository, route.roles)
                != ("openrouter", "opencode", "maldous/uif", frozenset({"author"}))
                or offer.role != "author"
                or offer.model != route.model):
            return None
        binding = resolve_enrolled_owner(route, offer)
        if (type(binding) is not EnrolledOpenRouterOwner
                or type(binding.scope) is not OrdinaryCoreAuthorScope
                or (binding.scope.route, binding.scope.issue_id, binding.scope.scope_sha256,
                    binding.scope.workspace, binding.scope.publisher_uid)
                != (route, endpoint.issue_id, endpoint.scope_sha256, workspace, endpoint.client_uid)
                or not callable(binding.bind_supervisor) or not callable(binding.read_account)):
            return None
        launch = binding.bind_supervisor(
            scope=binding.scope, publication=publication, serve_relay=serve_isolated_author_relay)
        if not callable(launch):
            return None
        return OrdinaryAuthorOwner(binding.scope, launch, binding.read_account)

    return OrdinaryAuthorReceiverFactory(endpoint, workspace, _RECEIPTS / endpoint.issue_id / "receipts", resolve)
