"""The enrolled repository publisher, selected by ordinary Control evidence."""
import asyncio
from dataclasses import asdict
import json
import os
import subprocess
import time

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .provider_discovery import Adapter
from .provider_pool import PoolRequest, ProviderRoute, RouteAvailability
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_delivery_site import FooGitPublisher, bind_foo_control_scoped_git_publisher
from .stokowski_foo_normal_git_custody_ingress import bind_normal_git_custody_client
from .stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding, UIFCheckRequirementsSource, _valid_binding,
)
from .stokowski_normal_delivery_native import current_verified_delivery


def bind_foo_normal_git_publisher(*, composition, configuration, execution, identity_path,
                                  requirements, observe_native_process, custody_endpoint,
                                  socket_unit, service_unit, native_gid, clock=time.time, publish_fence=None):
    """Resolve the release-scoped Git principal without an issue allowlist.

    The installed adapter can observe repository permission, but it may only
    project a route for the exact Publish claim selected by Control. The
    actual publisher still verifies independent Review and repository custody.
    """
    from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
    require(type(configuration) is FooNormalOwnerConfiguration
            and type(execution) is GitHubPublisherExecutionBinding
            and execution.uid == configuration.native_workspace_endpoint.uid
            and execution.workspace_root == configuration.workspace_root
            and type(requirements) is UIFCheckRequirementsSource and callable(observe_native_process)
            and type(custody_endpoint) is OwnerEndpoint and callable(clock),
            "foo_normal_publisher_binding")
    identity_pin = pinned_sha(execution.publisher_identity_sha256)
    account = protected_record(identity_path)
    require(type(account) is dict and set(account) == {"schema", "installation_sha256", "release_sha256",
                 "workspace_id", "project_id", "repository_id", "repository", "roles", "publisher_uid",
                 "actor_id", "actor_login", "gh_sha256"}
            and account["schema"] == "uif.foo-normal-github-publisher-identity/1"
            and account["installation_sha256"] == configuration.installation_sha256
            and account["release_sha256"] == configuration.release_sha256
            and account["publisher_uid"] == execution.uid and account["gh_sha256"] == execution.gh_sha256
            and account["repository"] == "maldous/uif" and account["repository_id"] == "1447590493"
            and type(account["actor_id"]) is int and account["actor_id"] > 0
            and type(account["actor_login"]) is str and account["actor_login"]
            and account["roles"] == ["publish"] and digest(account) == identity_pin,
            "foo_normal_publisher_identity")
    route = ProviderRoute("foo-native-github-"+identity_pin[:20], "github", "github",
        "protected-native-git", execution.gh_sha256,
        digest({"github_actor_id":account["actor_id"],"github_login":account["actor_login"]}),
        identity_pin, identity_pin, account["workspace_id"], account["project_id"],
        account["repository"], frozenset({"publish"}))
    env = {"HOME":str(execution.home), "PATH":execution.executable_path,
           "LANG":"C.UTF-8", "GH_PROMPT_DISABLED":"1"}

    def query(path, expression):
        output = subprocess.check_output((str(execution.gh_executable),"api",path,"--jq",expression),
                        env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
        require(len(output)<=8192, "foo_normal_publisher_read_limit")
        return json.loads(output)

    def observe():
        owner = observe_native_process()
        require(type(owner) is ControlProcessIdentity and owner.pid == os.getpid()
                and _valid_binding(execution), "foo_normal_publisher_process")
        actor = query("user","{id,login}")
        repo = query("repos/"+route.repository,"{id,full_name,permissions}")
        require(type(actor) is dict and type(repo) is dict
                and (actor.get("id"),actor.get("login")) == (account["actor_id"],account["actor_login"])
                and (str(repo.get("id")),repo.get("full_name")) == (account["repository_id"],route.repository)
                and type(repo.get("permissions")) is dict and repo["permissions"].get("push") is True
                and observe_native_process() == owner and protected_record(identity_path) == account,
                "foo_normal_publisher_repository_read")
        now = float(clock())
        return {"identity_sha256":identity_pin,"invocation":owner.invocation,
                "observed_at":now,"expires_at":now+30}

    async def read():
        from .handoff_store import Hold
        try:
            return await asyncio.to_thread(observe)
        except (Hold, OSError, ValueError, subprocess.SubprocessError):
            return None

    def project(evidence, request):
        if (type(request) is not PoolRequest or request.role != "publish" or request.repository != route.repository
                or (request.key.workspace_id, request.key.project_id) != (route.workspace_id, route.project_id)
                or route.route_id not in request.route_ids or type(evidence) is not dict
                or evidence.get("identity_sha256") != identity_pin):
            return None
        if not evidence["observed_at"] <= clock() < evidence["expires_at"]:
            return None
        try:
            pair = current_verified_delivery(composition, request.key.issue_id)
        except (OSError, ValueError, RuntimeError):
            return None
        if pair is None:
            return None
        proof, claim = pair
        if (proof.assignment.scope.key != request.key or proof.assignment.scope_sha256 != request.scope_sha256
            or proof.assignment.source.repository != route.repository
            or digest(asdict(proof.assignment.source)) != request.source_sha256
            or claim.attempt_id != dict(proof.stage_attempts)["publish"]):
            return None
        return RouteAvailability(route,request,"available",evidence["observed_at"],evidence["expires_at"],
                                 digest(evidence),True,True,True)

    transfer = bind_normal_git_custody_client(endpoint=custody_endpoint,native_uid=execution.uid,
        native_gid=native_gid,socket_unit=socket_unit,service_unit=service_unit,
        release_sha256=configuration.release_sha256)
    port = FooGitPublisher(Adapter(route,read,project),execution,requirements,transfer,publish_fence)
    return bind_foo_control_scoped_git_publisher(composition=composition,port=port)
