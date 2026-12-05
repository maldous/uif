"""Bind the scoped receiver's author proof to native trial publication."""

from dataclasses import dataclass
import asyncio
import json
from pathlib import Path
import re
import subprocess

from .native_model_adapter import Unavailable
from .provider_pool import ProviderRoute
from .stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding, RepositoryMetadataReceipt, _repository_metadata,
)
from .stokowski_native_git_publisher import ProtectedGitPublicationRequest
from .stokowski_native_provider_runner import NativeStage
from .stokowski_trial_author_transport import (
    OrdinaryAuthorEndpoint, TrialAuthorEndpoint, TrialAuthorOriginal, bind_trial_author_client,
)
from .stokowski_trial_original import original_for_stage


@dataclass(frozen=True)
class TrialPublisherCustody:
    endpoint: TrialAuthorEndpoint
    workspace: Path
    author: ProviderRoute
    publisher: GitHubPublisherExecutionBinding


def _ordinary_git_metadata(binding, workspace):
    metadata = _repository_metadata(workspace)
    if metadata is None:
        raise Unavailable("Protected publisher checkout metadata is unavailable")
    config = workspace / ".git/config"
    try:
        values = subprocess.check_output(
            (str(binding.git_executable), "config", "--no-includes", "--file", str(config),
             "--null", "--list"), cwd=workspace, timeout=5,
            env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent",
                 "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"},
        )
        pairs = [line.decode("utf-8").split("\n", 1) for line in values.split(b"\0") if line]
        entries = dict(pairs)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise Unavailable("Protected publisher Git configuration is unavailable") from None
    if len(entries) != len(pairs) or entries.get("remote.origin.url") != "https://github.com/maldous/uif.git":
        raise Unavailable("Protected publisher origin differs")
    for key, value in entries.items():
        if key in {
            "core.repositoryformatversion", "core.filemode", "core.bare", "core.logallrefupdates",
            "remote.origin.fetch", "remote.origin.url", "user.name", "user.email",
        }:
            continue
        if re.fullmatch(r"branch\.[A-Za-z0-9_./-]+\.remote", key) and value == "origin":
            continue
        if re.fullmatch(r"branch\.[A-Za-z0-9_./-]+\.merge", key) and value.startswith("refs/heads/"):
            continue
        raise Unavailable("Protected publisher checkout contains unapproved Git settings")
    if _repository_metadata(workspace) != metadata:
        raise Unavailable("Protected publisher Git metadata changed during readback")
    return metadata


def bind_trial_publisher_custody(binding, publication, *, ordinary=False):
    """Use Core's live publish fence and the protected author's terminal readback."""
    if (
        type(binding) is not TrialPublisherCustody
        or type(binding.endpoint) is not (OrdinaryAuthorEndpoint if ordinary else TrialAuthorEndpoint)
        or type(binding.author) is not ProviderRoute
        or type(binding.publisher) is not GitHubPublisherExecutionBinding
        or not binding.workspace.is_absolute()
        or not binding.workspace.is_relative_to(binding.publisher.workspace_root)
        or binding.publisher.uid != binding.endpoint.client_uid
        or binding.author.roles != frozenset({"author"})
    ):
        raise ValueError("Invalid scoped publisher custody binding")
    read_author = bind_trial_author_client(binding.endpoint, timeout=5)

    async def custody(request):
        if type(request) is not ProtectedGitPublicationRequest or request.workspace != binding.workspace:
            raise Unavailable("Protected publisher request is outside the enrolled trial")
        stage = NativeStage(request.binding.issue_id, request.binding.issue, "publish", "publish",
                            request.binding.run, 0, request.binding.scope_sha256, "plan", request.workspace)
        if (stage.issue_id, stage.scope_sha256) != (binding.endpoint.issue_id, binding.endpoint.scope_sha256):
            raise Unavailable("Protected publisher request scope differs from the trial")
        await request.assert_current()
        author = original_for_stage(publication, stage, binding.author, ordinary=ordinary)
        if author is None or author["run"] != stage.run or author["disposition"] != "complete":
            raise Unavailable("Core has no exact completed protected author for this publish")
        original = TrialAuthorOriginal(stage.issue_id, stage.scope_sha256, stage.run,
                                       author["attempt"], author["intent"]["invocation"])
        terminal = await read_author(original, None)
        if not terminal.started or terminal.returncode != 0:
            raise Unavailable("Protected author terminal custody is unavailable")
        await request.assert_current()
        metadata = await asyncio.to_thread(_ordinary_git_metadata, binding.publisher, stage.workspace)
        await request.assert_current()
        # The protected site records success only after the distinct DynamicUser
        # cgroup is gone and the owner adopts into this exact Core checkout.
        return RepositoryMetadataReceipt(
            stage.workspace, binding.publisher.uid, binding.publisher.publisher_identity_sha256,
            metadata.git_directory_device, metadata.git_directory_inode,
            metadata.config_device, metadata.config_inode, metadata.config_sha256,
            True, True, True,
        )

    return custody


def bind_trial_core_observer(binding, review, publish, publication):
    """Project an already registered native trial stage into the existing pool."""
    from hashlib import sha256
    from uuid import uuid4

    from .provider_pool import PoolRequest
    from .quota_handoff import LinearKey
    from .stokowski_native_git_publisher import register_native_git_publication
    from .stokowski_native_provider_runner import NativeRunner
    from .stokowski_provider_observer import OwnerProviderRequest
    from .stokowski_trial_original import read_settlement

    routes = {"author": binding.author, "review": review, "publish": publish}
    for role, route in routes.items():
        if (
            type(route) is not ProviderRoute or route.roles != frozenset({role})
            or (route.workspace_id, route.project_id, route.repository)
            != (binding.author.workspace_id, binding.author.project_id, "maldous/uif")
        ):
            raise ValueError("Trial native observer routes do not share the enrolled scope")

    async def observe(stage):
        if type(stage) is not NativeStage:
            raise Unavailable("Native trial observer requires a registered stage")
        if stage.issue_id != binding.endpoint.issue_id:
            return NativeRunner.CONFIGURED
        if stage.scope_sha256 != binding.endpoint.scope_sha256 or stage.workspace != binding.workspace:
            return None
        route = routes.get(stage.role)
        if route is None:
            return None
        record = read_settlement(publication, stage.workspace)
        if record.get("phase") == "report-unknown":
            return None
        original = original_for_stage(publication, stage, binding.author)
        operation = uuid4().hex
        if stage.role == "author":
            selected = publication.read(stage.workspace, publication.WORKING_SOURCE)
            source = selected.get("selection")
            if (
                selected.get("phase") != "prepared"
                or (selected.get("issue_id"), selected.get("run"), selected.get("scope_sha256"))
                != (stage.issue_id, stage.run, stage.scope_sha256)
                or type(source) is not dict
                or (source.get("repo"), source.get("ref")) != ("maldous/uif", "refs/heads/develop")
            ):
                return None
            base = source.get("commit")
        else:
            if original is None or original["disposition"] != "complete" or original["run"] != stage.run:
                return None
            if stage.role == "publish":
                try:
                    registered = register_native_git_publication(
                        stage, runner=route.client, model=route.model, publication=publication,
                    )
                except (KeyError, OSError, TypeError, ValueError):
                    return None
                operation = registered.operation
                base = registered.binding.candidate
            else:
                checkpoint = publication.read(stage.workspace, publication.BINDING)
                base = checkpoint.get("candidate")
        if not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40}", base):
            return None
        request = PoolRequest(
            LinearKey(route.workspace_id, route.project_id, stage.issue_id), route.repository,
            sha256(json.dumps(checkpoint, sort_keys=True).encode()).hexdigest()
            if stage.role == "review" else sha256(base.encode("ascii")).hexdigest(),
            stage.scope_sha256, operation,
            "ordinary-software", stage.role, "new", (route.route_id,),
            author_account_sha256=(binding.author.account_sha256 if stage.role == "review" else None),
            author_model=(binding.author.model if stage.role == "review" else None),
        )
        return OwnerProviderRequest(stage, request, (route,), False, False)

    return observe


def bind_trial_source_authority(binding, publication):
    """Derive the approved docs-only author scope from Core's prepared source."""
    from .stokowski_native_author_receipt import AuthorCaptureAuthority
    from .stokowski_native_provider_runner import ModelCall

    async def authority(call):
        if type(call) is not ModelCall or not callable(call.assert_current):
            raise Unavailable("Trial author has no current Core fence")
        stage = call.stage
        if (
            (stage.issue_id, stage.scope_sha256, stage.workspace, stage.stage, stage.role)
            != (binding.endpoint.issue_id, binding.endpoint.scope_sha256, binding.workspace,
                "investigate", "author")
            or (call.turn.issue_id, call.turn.run, call.turn.attempt)
            != (stage.issue_id, stage.run, stage.attempt)
        ):
            raise Unavailable("Trial author scope differs from the native attempt")
        await call.assert_current()
        selected = publication.read(stage.workspace, publication.WORKING_SOURCE)
        source = selected.get("selection")
        if (
            (selected.get("phase"), selected.get("issue_id"), selected.get("run"),
             selected.get("scope_sha256"))
            != ("prepared", stage.issue_id, stage.run, stage.scope_sha256)
            or type(source) is not dict
            or (source.get("repo"), source.get("ref")) != ("maldous/uif", "refs/heads/develop")
            or not re.fullmatch(r"[0-9a-f]{40}", str(source.get("commit")))
        ):
            raise Unavailable("Trial author needs Core's exact prepared develop source")
        await call.assert_current()
        return AuthorCaptureAuthority(
            source["commit"], ("docs/agents/delivery-continuation.md",),
            call.turn.invocation, workspace_exclusive=True, sandbox_workspace_write=True,
        )

    return authority


def bind_trial_activation_release(release):
    """Compose the reviewed native release from the exact protected author socket."""
    from dataclasses import replace

    from .stokowski_trial_assessment import bind_trial_assessment
    from .stokowski_trial_dependency_correction import install_trial_dependency_correction
    from .stokowski_hosted_readonly import HostedReadOnlySender
    from .stokowski_trial_discovery import bind_openrouter_trial_evidence, bind_trial_discovery
    from .stokowski_uif1359_release import UIF1359Release, bind_release

    if type(release) is not UIF1359Release or type(release.author_endpoint) is not TrialAuthorEndpoint:
        raise ValueError("Trial activation requires the enrolled protected socket")
    author_route = release.ports.author.route
    review = release.ports.reviewer.sender
    assessor = release.assessment_sender
    if (
        type(review) is not HostedReadOnlySender or type(assessor) is not HostedReadOnlySender
        or review.model == author_route.model
    ):
        raise ValueError("Trial requires hosted assessment and an independent hosted reviewer")
    binding = TrialPublisherCustody(
        release.author_endpoint, release.opencode.workspace, release.ports.author.route, release.github,
    )

    release = bind_openrouter_trial_evidence(release)
    discovery = bind_trial_discovery(release, release.credential_available, account_checks_mount=True)

    def install(orchestrator, publication):
        install_trial_dependency_correction(orchestrator, publication, release.assessment_run)
        observe = bind_trial_core_observer(
            binding, release.ports.reviewer.route, release.ports.publisher.route, publication,
        )
        custody = bind_trial_publisher_custody(binding, publication)
        authority = bind_trial_source_authority(binding, publication)
        ports = replace(release.ports, author=replace(release.ports.author, source_authority=authority))
        configured = replace(
            release, discovery=discovery, observe_owner=observe, repository_custody=custody,
            ports=ports, reserve_other_role=bind_trial_assessment(release),
        )
        return bind_release(configured)(orchestrator, publication)

    return install
