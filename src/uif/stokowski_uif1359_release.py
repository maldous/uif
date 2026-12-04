"""Prepare a digest-bound launcher entry for an owner-enrolled UIF trial."""

from dataclasses import dataclass, replace
from pathlib import Path
import re

from .provider_discovery import NormalProviderDiscovery
from .stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding,
    RepositoryCustody,
    UIFCheckRequirementsSource,
    build_uif_github_publisher,
)
from .stokowski_native_provider_runner import NativeStage
from .stokowski_llamacpp_sender import LlamaCppSender
from .stokowski_opencode_systemd_credential import (
    SystemdOpenCodeBinding,
    bind_systemd_opencode_executor,
)
from .stokowski_provider_observer import OwnerProviderRequest
from .stokowski_uif1359_composition import (
    LocalReviewerPort, OpenRouterAuthorPort, ProtectedPublisherPort,
    UIF1359CompositionPorts,
    _author_port_identity_matches,
    bind_uif1359_model_runner,
)


@dataclass(frozen=True)
class UIF1359Release:
    """Non-secret release settings and the enrolled owner's runtime callbacks."""

    discovery: NormalProviderDiscovery
    observe_owner: object
    reserve_other_role: object
    ports: UIF1359CompositionPorts
    opencode: SystemdOpenCodeBinding
    github: GitHubPublisherExecutionBinding
    check_requirements: UIFCheckRequirementsSource
    repository_custody: RepositoryCustody


def bind_release(release: UIF1359Release):
    """Bind real sender implementations before patching the native lifecycle."""
    if (
        type(release) is not UIF1359Release
        or type(release.discovery) is not NormalProviderDiscovery
        or type(release.ports) is not UIF1359CompositionPorts
        or type(release.opencode) is not SystemdOpenCodeBinding
        or type(release.github) is not GitHubPublisherExecutionBinding
        or type(release.check_requirements) is not UIFCheckRequirementsSource
        or not all(map(callable, (release.observe_owner, release.reserve_other_role,
                                 release.repository_custody)))
    ):
        raise ValueError("Missing enrolled UIF-1359 release interfaces")

    author, reviewer, publisher = release.ports.author, release.ports.reviewer, release.ports.publisher
    if (type(author), type(reviewer), type(publisher)) != (
        OpenRouterAuthorPort, LocalReviewerPort, ProtectedPublisherPort,
    ) or type(reviewer.sender) is not LlamaCppSender:
        raise ValueError("Missing enrolled trial sender configuration")
    stage = author.writable_stage
    routes = {"author": author.route, "review": reviewer.route, "publish": publisher.route}
    enrolled = tuple(adapter.route for adapter in release.discovery.adapters)
    if (
        type(stage) is not NativeStage
        or (stage.stage, stage.role, stage.permission_mode) != ("investigate", "author", "plan")
        or stage.workspace != release.opencode.workspace
        or not stage.workspace.is_relative_to(release.github.workspace_root)
        or not callable(author.source_authority)
        or not _author_port_identity_matches(author, author.route)
        or (release.opencode.opencode_executable_sha256, release.opencode.configuration_sha256)
        != (author.observed_binary_sha256, author.observed_configuration_sha256)
        or (author.transport.executable, author.transport.binary_sha256,
            author.transport.configuration_sha256)
        != (str(release.opencode.opencode_executable), release.opencode.opencode_executable_sha256,
            release.opencode.configuration_sha256)
        or author.route.provider != "openrouter"
        or not author.route.model.endswith(":free")
        or author.transport.auxiliary_models
        or {route.repository for route in routes.values()} != {"maldous/uif"}
        or len({route.route_id for route in routes.values()}) != 3
        or any(route not in enrolled or role not in route.roles for role, route in routes.items())
        or (reviewer.route.client, reviewer.sender.role, reviewer.sender.model)
        != ("llama.cpp", "review", reviewer.route.model)
        or reviewer.sender.host not in ("127.0.0.1", "::1")
        or type(reviewer.sender.port) is not int
        or not 0 < reviewer.sender.port < 65536
    ):
        raise ValueError("UIF-1359 release inputs do not match the enrolled trial")

    execute = bind_systemd_opencode_executor(release.opencode)
    publish = build_uif_github_publisher(
        release.github, release.check_requirements, release.repository_custody,
    )
    ports = replace(release.ports, author=replace(author, execute=execute),
                    publisher=replace(publisher, publish=publish))

    async def observe(current):
        observation = await release.observe_owner(current)
        if current.issue_id != stage.issue_id or current.role not in routes:
            return observation
        if (
            type(observation) is not OwnerProviderRequest
            or current.run != stage.run
            or current.scope_sha256 != stage.scope_sha256
            or current.workspace != stage.workspace
            or (current.role == "author" and current != stage)
            or observation.enrolled_routes != (routes[current.role],)
            or observation.request.route_ids != (routes[current.role].route_id,)
        ):
            return None
        return observation

    return bind_uif1359_model_runner(release.discovery, observe, release.reserve_other_role, ports)


def render_installer(configuration: Path, configuration_sha256: str) -> bytes:
    """Render launcher bytes pinned to the trusted owner's configuration file."""
    if not configuration.is_absolute() or not re.fullmatch(r"[0-9a-f]{64}", configuration_sha256):
        raise ValueError("Expected an absolute release configuration and exact digest")
    return f'''from hashlib import sha256
from pathlib import Path

from uif.stokowski_uif1359_release import bind_release

def install_model_runner(orchestrator, publication):
    path = Path({str(configuration)!r})
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != {configuration_sha256!r}:
        raise ValueError("UIF-1359 release configuration digest differs")
    cfg = {{"__file__": str(path), "__name__": "_enrolled_uif1359_release"}}
    exec(compile(raw, str(path), "exec"), cfg)
    bind_release(cfg.get("release"))(orchestrator, publication)
'''.encode()
