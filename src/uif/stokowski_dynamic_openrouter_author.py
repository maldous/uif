"""Connect a roster-selected Author offer to its independently enrolled Foo owner."""

from contextvars import ContextVar
from pathlib import Path

from .native_model_adapter import Unavailable
from .provider_pool import PoolSelection, ProviderRoute
from .stokowski_native_provider_runner import NativeStage
from .stokowski_ordinary_hosted_ports import bind_ordinary_author_port
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_trial_author_transport import OrdinaryAuthorEndpoint
from .stokowski_trial_core_binding import OrdinaryCoreAuthorScope
from .stokowski_trial_original import retain_dynamic_ordinary_original
from .stokowski_uif1359_composition import OpenRouterAuthorPort, reserve_openrouter_author_sender


_ROOT = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")


def bind_dynamic_openrouter_author(orchestrator, publication, resolve):
    """Join each exact roster choice to its scoped, authenticated author owner.

    The async resolver returns (scope, port) from protected owner enrollment;
    neither a catalogue entry nor this function creates a receiver. The same
    owner is revalidated from the retained original by the receiving process.
    """
    if not callable(resolve):
        raise ValueError("Expected the enrolled OpenRouter author owner resolver")
    selected = ContextVar("dynamic_openrouter_native_author", default=None)

    def intent_binding(owner, issue, record):
        if owner.project_name != "UIF":
            return None
        workspace = owner._settlement_path(issue)
        if workspace.parent != _ROOT or workspace.name != issue.identifier:
            return None
        scope = selected.get()
        if scope is not None and (scope.issue_id, scope.workspace) == (issue.id, workspace):
            return (issue.id, workspace, scope.scope_sha256, scope.route)
        # No auto-start outside this reservation context. Preserve an exact
        # prior owner record if Native updates its settlement during recovery.
        return (issue.id, workspace, None, None)

    retain_dynamic_ordinary_original(orchestrator, publication, intent_binding)

    async def reserve(stage, choice):
        selected.set(None)
        route = choice.route if type(choice) is PoolSelection else None
        if (type(stage) is not NativeStage or type(route) is not ProviderRoute
                or (stage.stage, stage.role) != ("investigate", "author")
                or stage.permission_mode not in {"auto", "workspace-write"}
                or stage.workspace.parent != _ROOT or stage.workspace.name != stage.issue_identifier
                or (route.repository, route.provider, route.client, route.roles)
                != ("maldous/uif", "openrouter", "opencode", frozenset({"author"}))):
            return None
        offer = choice.observation.openrouter_offer
        if type(offer) is not ExactOpenRouterOffer or (offer.model, offer.role) != (route.model, "author"):
            return None
        enrolled = await resolve(stage, route, offer)
        if enrolled is None:
            return None
        if type(enrolled) is not tuple or len(enrolled) != 2:
            raise Unavailable("Enrolled dynamic Author owner returned an invalid binding")
        scope, port = enrolled
        if (type(scope) is not OrdinaryCoreAuthorScope or type(port) is not OpenRouterAuthorPort
                or (scope.issue_id, scope.identifier, scope.workspace, scope.scope_sha256, scope.route, port.route)
                != (stage.issue_id, stage.issue_identifier, stage.workspace, stage.scope_sha256, route, route)
                or offer.provider_slug != port.admission_route.upstream):
            raise Unavailable("Enrolled dynamic Author owner differs from the selected scoped offer")
        endpoint = OrdinaryAuthorEndpoint(Path("/run/uif-ordinary-author") / scope.issue_id / "owner.sock",
                                          0, scope.publisher_uid, scope.issue_id, scope.scope_sha256)
        port = bind_ordinary_author_port(port, scope, endpoint, publication)
        sender = await reserve_openrouter_author_sender(stage, choice, port=port)
        if sender is not None:
            selected.set(scope)
        return sender

    return reserve
