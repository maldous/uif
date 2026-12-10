"""Project ordinary Core-owned stage evidence into native provider selection."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from typing import Callable
from uuid import uuid4

from .native_model_adapter import Unavailable
from .provider_pool import PoolRequest, ProviderRoute
from .quota_handoff import LinearKey
from .stokowski_author_work_shape import author_requirements
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_native_git_publisher import register_native_git_publication
from .stokowski_native_provider_runner import NativeRunner, NativeStage
from .stokowski_provider_observer import OwnerProviderRequest


@dataclass(frozen=True)
class OrdinaryRouteOwner:
    workspace_root: Path
    workspace_id: str
    project_id: str
    repository: str
    assessment_source: str
    routes: tuple[ProviderRoute, ...]
    native_roles: frozenset[str] | None = None
    read_author_work_shape: Callable | None = None

    def admits_prepared_source(self, path, issue, record):
        """Match the exact selected UIF source before using its prepared workspace."""
        selection = record.get("selection")
        return (
            self.repository == "maldous/uif"
            and ("author" in (self.native_roles or ())
                 or any("author" in route.roles for route in self.routes))
            and path.parent == self.workspace_root and path.name == issue.identifier
            and type(selection) is dict
            and (selection.get("repo"), selection.get("ref")) == (self.repository, "refs/heads/develop")
            and isinstance(selection.get("commit"), str)
            and re.fullmatch(r"[0-9a-f]{40}", selection["commit"]) is not None
        )

    def bind(self, publication, *, scoped_routes=(), issue_scope=None):
        if (
            not self.workspace_root.is_absolute()
            or not re.fullmatch(r"[0-9a-f]{40}", self.assessment_source)
            or any(type(route) is not ProviderRoute
                   or (route.workspace_id, route.project_id, route.repository)
                   != (self.workspace_id, self.project_id, self.repository) for route in self.routes)
            or len({route.route_id for route in self.routes}) != len(self.routes)
            or (self.read_author_work_shape is not None and not callable(self.read_author_work_shape))
            or (self.native_roles is not None and (
                type(self.native_roles) is not frozenset
                or not self.native_roles <= {"assess", "author", "review", "publish"}
                or any(route.roles & self.native_roles for route in self.routes)
            ))
        ):
            raise ValueError("Ordinary route enrollment does not match the native project")

        async def observe(stage):
            if type(stage) is not NativeStage:
                return None
            key = (stage.issue_id, stage.scope_sha256, stage.workspace)
            if issue_scope is not None and stage.issue_id == issue_scope[0] and key != issue_scope:
                return None
            if stage.workspace.parent != self.workspace_root:
                return NativeRunner.CONFIGURED
            if stage.workspace.name != stage.issue_identifier or not re.fullmatch(
                r"[A-Za-z][A-Za-z0-9_-]*-[0-9]+", stage.issue_identifier,
            ):
                return None
            routes = tuple(
                route for route in self.routes
                if stage.role in route.roles and (route not in scoped_routes or key == issue_scope)
            )
            if not routes:
                if stage.role == "author" and self.read_author_work_shape is not None:
                    return None
                if self.native_roles is None or stage.role in self.native_roles:
                    return NativeRunner.CONFIGURED
                return None
            try:
                return self._request(publication, stage, routes)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, Unavailable):
                return None

        return observe

    def _request(self, publication, stage, routes):
        operation = uuid4().hex
        source = self.assessment_source
        author = None
        review_binding = None
        try:
            directory = publication._open_scoped_directory(stage.workspace, (".stokowski",))
        except FileNotFoundError:
            if stage.role != "assess":
                return None
            record = {}
        else:
            try:
                record = json.loads(publication._read_regular_bytes(
                    "settlement.json", max_bytes=1024 * 1024, dir_fd=directory,
                ))
            except FileNotFoundError:
                record = {}
            finally:
                os.close(directory)
        if type(record) is not dict or (record and record.get("issue_id") != stage.issue_id):
            return None
        if record and record.get("phase") != "complete":
            return None
        if stage.role == "author":
            prepared = publication._read_working_source(stage.workspace)
            selection = prepared["selection"]
            if (
                stage.permission_mode not in {"auto", "workspace-write"}
                or (prepared.get("phase"), prepared.get("issue_id"), prepared.get("scope_sha256"),
                    prepared.get("run"), selection.get("repo"), selection.get("ref"))
                != ("prepared", stage.issue_id, stage.scope_sha256, stage.run,
                    self.repository, "refs/heads/develop")
            ):
                return None
            source = selection["commit"]
        elif stage.role == "review":
            if (record.get("run"), record.get("state"), record.get("scope_sha256")) != (
                stage.run, "investigate", stage.scope_sha256,
            ) or record.get("report_posted") is not True:
                return None
            receipt = record.get("provider_receipt") or {}
            author = receipt.get("selected_route") if receipt.get("role") == "author" else None
            if type(author) is not dict or (
                author.get("workspace_id"), author.get("project_id"), author.get("repository")
            ) != (self.workspace_id, self.project_id, self.repository):
                return None
            seam = publication._open_scoped_directory(stage.workspace, (".stokowski",))
            try:
                checkpoint = publication._read_regular_bytes(
                    publication.BINDING.name, max_bytes=64 * 1024, dir_fd=seam,
                )
            finally:
                os.close(seam)
            binding = json.loads(checkpoint)
            if (binding.get("issue_id"), binding.get("scope_sha256"), binding.get("run"),
                binding.get("repo"), binding.get("base")) != (
                stage.issue_id, stage.scope_sha256, stage.run, self.repository, "develop",
            ):
                return None
            source = binding["candidate"]
            review_binding = binding
        elif stage.role == "publish":
            if len(routes) != 1:
                return None
            registered = register_native_git_publication(
                stage, runner=routes[0].client, model=routes[0].model, publication=publication,
            )
            operation, source = registered.operation, registered.binding.candidate
        if not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{40}", source):
            return None
        epoch = None
        if author and (author.get("provider"), author.get("client"), author.get("roles")) == (
            "openrouter", "opencode", ["author"],
        ):
            if "openrouter_offer" in receipt:
                proof = ExactOpenRouterOffer(**receipt["openrouter_offer"])
                if (proof.model, proof.role) != (author["model"], "author"):
                    return None
                epoch = author["credential_epoch_sha256"]
        source_bytes = (source.encode("ascii") if review_binding is None
                        else json.dumps(review_binding, sort_keys=True).encode())
        request = PoolRequest(
            LinearKey(self.workspace_id, self.project_id, stage.issue_id), self.repository,
            sha256(source_bytes).hexdigest(), stage.scope_sha256, operation,
            "ordinary-software", stage.role, "new", tuple(route.route_id for route in routes),
            author_account_sha256=author["account_sha256"] if author else None,
            author_model=author["model"] if author else None,
            openrouter_author_credential_epoch_sha256=epoch,
        )
        required_capabilities = stage.required_capabilities
        if stage.role == "author" and (self.read_author_work_shape is not None
                                       or stage.required_capabilities or stage.managed):
            # Only a protected startup owner may opt in. A one-path grant,
            # an ordinary issue description, or a provider label is not
            # independent approval of the narrower work shape.
            approved = (self.read_author_work_shape(stage, source)
                        if self.read_author_work_shape is not None else None)
            required_capabilities |= author_requirements(stage, source, approved)
        return OwnerProviderRequest(stage, request, routes, False, False, required_capabilities)
