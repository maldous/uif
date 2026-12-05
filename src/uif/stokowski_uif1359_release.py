"""Prepare a digest-bound launcher entry for an owner-enrolled UIF trial."""

from dataclasses import dataclass, replace
from pathlib import Path
import re

from .provider_discovery import NormalProviderDiscovery
from .provider_pool import PoolRequest
from .quota_handoff import LinearKey
from .stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding,
    NativeRepositoryCustody,
    UIFCheckRequirementsSource,
    build_native_uif_github_publisher,
)
from .stokowski_native_provider_runner import NativeStage
from .stokowski_llamacpp_sender import LlamaCppSender
from .stokowski_hosted_readonly import HostedReadOnlySender
from .stokowski_opencode_systemd_credential import (
    SystemdOpenCodeBinding,
    bind_systemd_opencode_executor,
)
from .stokowski_provider_observer import OwnerProviderRequest
from .stokowski_trial_author_transport import (
    TrialAuthorEndpoint, TrialAuthorOriginal, bind_trial_author_client,
)
from .native_model_adapter import Unavailable
from .stokowski_trial_original import original_for_stage, permits_author_retry, retain_trial_original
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
    repository_custody: NativeRepositoryCustody
    issue_id: str
    scope_sha256: str
    author_endpoint: TrialAuthorEndpoint | None = None
    credential_available: object = None
    assessment_source_commit: str | None = None
    assessment_run: int | None = None
    assessment_sender: HostedReadOnlySender | None = None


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
    ) or type(reviewer.sender) not in {LlamaCppSender, HostedReadOnlySender}:
        raise ValueError("Missing enrolled trial sender configuration")
    routes = {"author": author.route, "review": reviewer.route, "publish": publisher.route}
    enrolled = tuple(adapter.route for adapter in release.discovery.adapters)
    if (
        not isinstance(release.issue_id, str) or not release.issue_id
        or not isinstance(release.scope_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", release.scope_sha256)
        or author.writable_stage is not None or author.is_writable_stage is not None
        or not release.opencode.workspace.is_relative_to(release.github.workspace_root)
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
        or (reviewer.sender.role, reviewer.sender.model) != ("review", reviewer.route.model)
        or (type(reviewer.sender) is LlamaCppSender and (
            reviewer.route.client != "llama.cpp" or reviewer.sender.host not in ("127.0.0.1", "::1")
            or type(reviewer.sender.port) is not int or not 0 < reviewer.sender.port < 65536
        ))
        or (type(reviewer.sender) is HostedReadOnlySender and reviewer.sender.route != reviewer.route)
    ):
        raise ValueError("UIF-1359 release inputs do not match the enrolled trial")

    execute_original = None
    execute = author.execute
    if release.author_endpoint is None:
        execute = bind_systemd_opencode_executor(release.opencode)
    else:
        endpoint = release.author_endpoint
        if (
            type(endpoint) is not TrialAuthorEndpoint
            or (endpoint.issue_id, endpoint.scope_sha256, endpoint.client_uid)
            != (release.issue_id, release.scope_sha256, release.github.uid)
        ):
            raise ValueError("Protected author endpoint differs from the trial scope")
        invoke = bind_trial_author_client(endpoint, timeout=author.transport.timeout_seconds)

        async def protected_execute(call, command):
            if not is_selected(call.stage) or command.permission_mode != "workspace-write":
                raise Unavailable("Protected author request differs from the selected attempt")
            await call.assert_current()
            return await invoke(TrialAuthorOriginal(
                call.stage.issue_id, call.stage.scope_sha256, call.stage.run,
                call.stage.attempt, call.turn.invocation,
            ), call.prompt)

        execute_original = protected_execute
    publish = build_native_uif_github_publisher(
        release.github, release.check_requirements, release.repository_custody,
    )
    # Native supplies the stage after the task, claim and slot are registered.
    # The owner observer remains the authority for eligibility and originals.
    selected: NativeStage | None = None
    native_publication = None

    def is_selected(current):
        return selected is not None and current == selected

    ports = replace(release.ports, author=replace(author, execute=execute,
                    is_writable_stage=is_selected, execute_original=execute_original), publisher=replace(publisher, publish=publish))

    async def observe(current):
        nonlocal selected
        observation = await release.observe_owner(current)
        if current.issue_id != release.issue_id or current.role not in routes:
            return observation
        route = routes[current.role]
        if (
            type(observation) is not OwnerProviderRequest
            or observation.stage != current
            or type(observation.request) is not PoolRequest
            or type(observation.request.key) is not LinearKey
            or observation.owner_paused is not False
            or observation.pending_original is not False
            or current.scope_sha256 != release.scope_sha256
            or current.workspace != release.opencode.workspace
            or observation.enrolled_routes != (route,)
            or observation.request.route_ids != (route.route_id,)
            or observation.request.key.issue_id != current.issue_id
            or observation.request.scope_sha256 != current.scope_sha256
            or observation.request.role != current.role
            or observation.request.repository != route.repository
            or observation.request.key.workspace_id != route.workspace_id
            or observation.request.key.project_id != route.project_id
        ):
            return None
        original = original_for_stage(native_publication, current, author.route)
        if current.role == "author":
            retry = original is not None and permits_author_retry(
                original, current.run, current.attempt, observation.request.operation_id,
            )
            if original is not None and not retry:
                return None
            if (current.stage, current.permission_mode) != ("investigate", "plan"):
                return None
            if selected is None or retry:
                selected = current
            elif not is_selected(current):
                return None
        elif (original is None or original["disposition"] != "complete"
              or current.run != original["run"]):
            return None
        return observation

    install_runner = bind_uif1359_model_runner(
        release.discovery, observe, release.reserve_other_role, ports,
    )

    def install(orchestrator, publication):
        nonlocal native_publication
        native_publication = publication
        retain_trial_original(
            orchestrator, publication, issue_id=release.issue_id,
            workspace=release.opencode.workspace, scope=release.scope_sha256, route=author.route,
        )
        install_runner(orchestrator, publication)

    return install


def render_installer(
    configuration: Path, configuration_sha256: str, *, native_trial: bool = False, mixed_routing: bool = False,
) -> bytes:
    """Render launcher bytes pinned to the trusted owner's configuration file."""
    if not configuration.is_absolute() or not re.fullmatch(r"[0-9a-f]{64}", configuration_sha256):
        raise ValueError("Expected an absolute release configuration and exact digest")
    binding_import = (
        "from uif.stokowski_trial_activation import bind_trial_activation_release as bind_release"
        if native_trial else "from uif.stokowski_uif1359_release import bind_release"
    )
    if mixed_routing:
        if native_trial:
            raise ValueError("Select one native launcher mode")
        binding_import = "from uif.stokowski_mixed_routing import bind_mixed_routing as bind_release"
    return f'''from hashlib import sha256
from pathlib import Path

{binding_import}

def install_model_runner(orchestrator, publication):
    path = Path({str(configuration)!r})
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != {configuration_sha256!r}:
        raise ValueError("UIF-1359 release configuration digest differs")
    cfg = {{"__file__": str(path), "__name__": "_enrolled_uif1359_release"}}
    exec(compile(raw, str(path), "exec"), cfg)
    bind_release(cfg.get("release"))(orchestrator, publication)
'''.encode()
