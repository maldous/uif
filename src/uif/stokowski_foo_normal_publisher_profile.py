"""Parse a protected publisher profile without learning a principal from GitHub."""
from dataclasses import fields
from hashlib import sha256
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_normal_git_custody_ingress import _socket_custody
from .stokowski_foo_normal_publisher_owner import bind_foo_normal_git_publisher
from .stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding, UIFCheckRequirementsSource, _requirements_source, _valid_binding,
)


def bind_current_foo_check_requirements(*, composition, enrolled, observe_source):
    """Bind existing required checks to the authenticated current Publish baseline."""
    import asyncio
    from .effect_authority import SourcePin
    from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
    from .stokowski_native_git_publisher import ProtectedGitPublicationRequest
    from .stokowski_normal_delivery_native import current_verified_delivery

    fixed = _requirements_source(enrolled)
    require(callable(observe_source), "foo_normal_publisher_revision_source")

    def verify(request):
        require(type(request) is ProtectedGitPublicationRequest,
                "foo_normal_publisher_revision_request")
        binding = request.binding
        current = current_verified_delivery(composition, binding.issue_id)
        require(current is not None, "foo_normal_publisher_revision_original")
        proof, claim = current
        source = proof.assignment.source
        require(type(source) is SourcePin and request.binding == proof.candidate.binding
                and request.workspace == proof.workspace and claim.project == "UIF"
                and claim.attempt_id == dict(proof.stage_attempts)["publish"]
                and (source.repository, source.branch, source.base, source.head)
                    == (fixed["repository"], fixed["base"], binding.integration_baseline,
                        binding.integration_baseline),
                "foo_normal_publisher_revision_scope")
        observed = observe_source(source)
        require(type(observed) is CurrentOrdinarySource and observed.source == source
                and observed.current_develop == source.base
                and current_verified_delivery(composition, binding.issue_id) == current,
                "foo_normal_publisher_revision_changed")
        raw = wire({"schema": fixed["schema"], "repository": fixed["repository"],
                    "base": fixed["base"], "revision": source.base,
                    "checks": [{"name": item.name, "app_slug": item.app_slug}
                               for item in fixed["checks"]]})
        return UIFCheckRequirementsSource(raw, sha256(raw).hexdigest())

    async def read(request):
        return await asyncio.to_thread(verify, request)

    return read


def bind_foo_enrolled_publisher_profile(*, config, composition, profile_path, profile_sha256,
                                        read_revision=None, observe_current_source=None, publish_fence=None):
    """Return the normal Git port and a pre-admission physical custody check."""
    from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration

    def path(value):
        require(type(value) is str and Path(value).is_absolute()
                and Path(value) != Path("/") and ".." not in Path(value).parts,
                "foo_normal_publisher_profile_path")
        return Path(value)

    require(type(config) is FooNormalOwnerConfiguration
            and isinstance(profile_path, Path)
            and (read_revision is None or callable(read_revision))
            and (observe_current_source is None or
                 read_revision is None and callable(observe_current_source)), "foo_normal_publisher_profile")
    row = protected_record(profile_path)
    require(type(row) is dict and set(row) == {"schema", "installation_sha256", "release_sha256",
            "execution", "identity", "requirements", "native_unit", "native_gid", "custody_endpoint",
            "socket_unit", "service_unit"} and row["schema"] == "uif.foo-normal-git-publisher-profile/1"
            and digest(row) == pinned_sha(profile_sha256)
            and (row["installation_sha256"], row["release_sha256"]) ==
                (config.installation_sha256, config.release_sha256)
            and type(row["native_gid"]) is int and row["native_gid"] > 0
            and all(type(row[n]) is str and row[n].endswith(suffix) and "/" not in row[n]
                    for n, suffix in (("native_unit",".service"),("socket_unit",".socket"),("service_unit",".service"))),
            "foo_normal_publisher_profile")
    execution = row["execution"]
    keys = {f.name for f in fields(GitHubPublisherExecutionBinding)}
    require(type(execution) is dict and set(execution) == keys, "foo_normal_publisher_profile_execution")
    paths = ("workspace_root","home","git_executable","gh_executable","publisher_git_config")
    execution = GitHubPublisherExecutionBinding(**(execution | {k:path(execution[k]) for k in paths}))
    require(execution.uid == config.native_workspace_endpoint.uid and execution.workspace_root == config.workspace_root
            and _valid_binding(execution), "foo_normal_publisher_profile_execution")
    endpoint = OwnerEndpoint(path(row["custody_endpoint"]), 0)
    require(endpoint.path not in {config.publisher_endpoint.path, config.control_endpoint.path,
                                  config.native_workspace_endpoint.path},
            "foo_normal_publisher_profile_custody")
    raw = wire(row["requirements"])
    source = UIFCheckRequirementsSource(raw, sha256(raw).hexdigest(), read_revision)
    _requirements_source(source)
    if observe_current_source is not None:
        from dataclasses import replace
        source = replace(source, read_revision=bind_current_foo_check_requirements(
            composition=composition, enrolled=source, observe_source=observe_current_source))
    observe = bind_control_systemd_identity(row["native_unit"])
    publisher = bind_foo_normal_git_publisher(composition=composition, configuration=config,
        execution=execution, identity_path=path(row["identity"]), requirements=source,
        observe_native_process=observe, custody_endpoint=endpoint, socket_unit=row["socket_unit"],
        service_unit=row["service_unit"], native_gid=row["native_gid"], publish_fence=publish_fence)

    read_receiver = bind_control_systemd_identity(row["service_unit"])

    def custody_ready(_):
        from subprocess import SubprocessError
        from .handoff_store import Hold

        try:
            first = _socket_custody(endpoint, row["native_gid"])
            receiver = read_receiver()
            return (protected_record(profile_path) == row
                    and _socket_custody(endpoint, row["native_gid"]) == first
                    and read_receiver() == receiver)
        except (Hold, OSError, ValueError, SubprocessError):
            return False

    return publisher, custody_ready
