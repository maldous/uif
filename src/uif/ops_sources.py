"""Read-only source, portfolio, acceptance and integration projections."""

import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from .ops_git import GitSource
from .ops_github import GitHubSource
from .ops_gitlinks import evidence_link, repository_name
from .ops_uat import AcceptanceSource
from .tracker import LinearClient, LinearConflict, LinearError, _field, _id, _uuid

_LINEAR_IDENTITY = "organization { id urlKey archivedAt } viewer { id active organization { id } }"
_PAGE_INFO = "pageInfo { hasNextPage endCursor }"
_PAGE_SIZE = 50
_MAX_PAGES = 5
_ISSUE_REF = "id identifier url project { id } state { name type }"
_ISSUE = f"{_ISSUE_REF} title archivedAt updatedAt assignee {{ id }} parent {{ {_ISSUE_REF} }}"
_INTEGRATION_NAMES = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}")
_INTEGRATION_STATES = {"available", "unavailable", "disabled", "unverified", "degraded", "stale"}
_OPERATIONS = {
    "get_pull_request": "github",
    "get_workflow_results": "github",
    "get_deployment_evidence": "github",
    "inspect_diff": "git",
    "list_files": "git",
    "read_file": "git",
    "get_file_history": "git",
    "get_acceptance": "acceptance",
    "list_projects": "linear",
    "get_project_status": "linear",
    "get_issue_status": "linear",
}
_COLLECTIONS = {
    "get_workflow_results", "get_deployment_evidence", "inspect_diff",
    "list_files", "get_file_history", "get_acceptance", "list_projects",
}


def _text(value: object, limit: int = 240) -> str | None:
    if isinstance(value, str) and value.isprintable() and 0 < len(value) <= limit:
        return value
    return None


def _timestamp(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        observed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return observed.astimezone(UTC).isoformat() if observed.tzinfo is not None else None


def _requested_id(value: object) -> str:
    try:
        return _uuid(value)
    except LinearError:
        raise ValueError("Expected a canonical Linear UUID") from None


class LinearSource:
    """Observe workspace inventory and exact issue relations under live read grants."""

    def __init__(
        self,
        client: LinearClient,
        *,
        workspace_id: str,
        viewer_id: str,
        bindings: Callable[[], Mapping[str, Mapping]],
    ):
        self._client = client
        self._workspace_id = _uuid(workspace_id)
        self._viewer_id = _uuid(viewer_id)
        self._bindings = bindings

    def _grants(self) -> dict:
        configured = self._bindings()
        if not isinstance(configured, Mapping) or len(configured) > 250:
            raise LinearError("Linear project read grants are unavailable")
        grants = {}
        for project, grant in configured.items():
            if not isinstance(grant, Mapping) or type(grant.get("enrolled")) is not bool:
                raise LinearError("Invalid Linear project read grant")
            holds = grant.get("holds")
            if (not isinstance(holds, (tuple, list)) or len(holds) > 20
                    or any(_text(hold, 160) is None for hold in holds)):
                raise LinearError("Linear project holds are unavailable")
            repository = grant.get("repository")
            grants[_uuid(project)] = {
                "repository": repository_name(repository) if repository is not None else None,
                "enrolled": grant["enrolled"], "holds": list(holds),
            }
        return grants

    def _query(self, operation: str, variables: dict, fields: str, declarations: str) -> tuple[dict, str]:
        document = f"query {operation}({declarations}) {{ {_LINEAR_IDENTITY} {fields} }}"
        data, _ = self._client._request(document, variables)
        observed = LinearClient._identity(data)
        if observed["workspace_id"] != self._workspace_id or observed["viewer_id"] != self._viewer_id:
            raise LinearConflict("Linear source workspace or viewer differs from its read grant")
        key = observed["workspace_key"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", key):
            raise LinearError("Linear workspace URL key is invalid")
        return data, key

    def _pages(self, fetch):
        cursor = None
        seen = set()
        for _ in range(_MAX_PAGES):
            connection = fetch(cursor)
            nodes = _field(connection, "nodes")
            paging = _field(connection, "pageInfo")
            more = _field(paging, "hasNextPage")
            if (not isinstance(nodes, list) or len(nodes) > _PAGE_SIZE
                    or not all(isinstance(node, dict) for node in nodes) or type(more) is not bool):
                raise LinearError("Linear source pagination is invalid")
            yield from nodes
            if not more:
                return
            cursor = _field(paging, "endCursor")
            if not _text(cursor, 1024) or cursor in seen or not nodes:
                raise LinearError("Linear source pagination did not advance")
            seen.add(cursor)
        raise LinearError("Linear source pagination exceeds its read limit")

    @staticmethod
    def _project(record: dict, key: str, grant: dict) -> dict:
        archive = _field(record, "archivedAt")
        status = _field(record, "status")
        return {
            "id": _id(record), "name": _text(record.get("name")),
            "state": _text(_field(status, "name")), "state_type": _text(_field(status, "type")),
            "archived": archive is not None, **grant,
            "url": evidence_link(record.get("url"), {"linear.app"}, prefix=f"/{key}/project/"),
        }

    def list_projects(self) -> dict:
        grants = self._grants()
        if not grants:
            return {"state": "unavailable", "items": []}
        items = {}

        def fetch(after):
            data, key = self._query(
                "OperationsProjects", {"after": after, "filter": {"id": {"in": sorted(grants)}}},
                f"""projects(first: {_PAGE_SIZE}, after: $after, includeArchived: true, filter: $filter) {{
                    nodes {{ id name archivedAt url status {{name type}} }} {_PAGE_INFO}
                }}""",
                "$after: String, $filter: ProjectFilter!",
            )
            connection = _field(data, "projects")
            nodes = _field(connection, "nodes")
            if not isinstance(nodes, list) or not all(isinstance(node, dict) for node in nodes):
                raise LinearError("Linear project records are invalid")
            return {**connection, "nodes": [{**item, "_workspace": key} for item in nodes]}

        for record in self._pages(fetch):
            project = _id(record)
            if project not in grants or project in items:
                raise LinearConflict("Linear returned a project outside its requested identity set")
            items[project] = self._project(record, record["_workspace"], grants[project])
        if self._grants() != grants:
            return {"state": "invalidated", "items": []}
        missing = sorted(grants.keys() - items.keys())
        return {
            "state": "observed" if not missing else "incomplete",
            "items": sorted(items.values(), key=lambda item: ((item["name"] or "").casefold(), item["id"])),
            "unobserved": missing,
        }

    def get_project_status(self, project: str) -> dict:
        project = _requested_id(project)
        grants = self._grants()
        if project not in grants:
            raise PermissionError("Linear project is outside the read grant")
        data, key = self._query(
            "OperationsProject", {"id": project},
            "project(id: $id) { id name archivedAt url status {name type} }", "$id: String!",
        )
        record = _field(data, "project")
        if record is None:
            raise LookupError("Linear project is unavailable")
        if _id(record) != project or self._grants() != grants:
            raise LinearConflict("Linear project or read grant changed")
        return self._project(record, key, grants[project])

    @staticmethod
    def _project_id(issue: dict) -> str | None:
        project = _field(issue, "project")
        return _id(project) if project is not None else None

    @staticmethod
    def _issue_ref(issue: dict, key: str, grants: dict) -> dict:
        project = LinearSource._project_id(issue)
        if project not in grants:
            return {"state": "restricted"}
        state = _field(issue, "state")
        return {
            "id": _id(issue), "project": project, "identifier": _text(issue.get("identifier")),
            "state": _text(_field(state, "name")), "state_type": _text(_field(state, "type")),
            "url": evidence_link(issue.get("url"), {"linear.app"}, prefix=f"/{key}/issue/"),
        }

    def get_issue_status(self, issue: str) -> dict:
        issue = _requested_id(issue)
        grants = self._grants()
        if not grants:
            raise PermissionError("Linear issue read is unavailable")
        data, key = self._query(
            "OperationsIssue", {"id": issue},
            f"issue(id: $id) {{ {_ISSUE} }}", "$id: String!",
        )
        record = _field(data, "issue")
        if record is None:
            raise LookupError("Linear issue is unavailable")
        project = self._project_id(record)
        if _id(record) != issue or project not in grants:
            raise PermissionError("Linear issue is outside the read grant")
        updated = _timestamp(_field(record, "updatedAt"))
        if updated is None:
            raise LinearError("Linear issue revision time is unavailable")
        dependencies = []
        for connection, edge in (("inverseRelations", "issue"), ("relations", "relatedIssue")):
            other = "issue" if edge == "relatedIssue" else "relatedIssue"
            fields = f"""issue(id: $id) {{ id updatedAt project {{id}}
                {connection}(first: {_PAGE_SIZE}, after: $after) {{
                    nodes {{ id type {edge} {{ {_ISSUE_REF} }} {other} {{id}} }} {_PAGE_INFO}
                }}
            }}"""

            def fetch(after, fields=fields, relation_connection=connection):
                page, scope = self._query(
                    "OperationsIssueRelations", {"id": issue, "after": after},
                    fields,
                    "$id: String!, $after: String",
                )
                bound = _field(page, "issue")
                if (_id(bound) != issue or self._project_id(bound) != project or scope != key
                        or _timestamp(_field(bound, "updatedAt")) != updated):
                    raise LinearConflict("Linear issue changed during its relation read")
                return _field(bound, relation_connection)

            relation_ids = set()
            for relation in self._pages(fetch):
                relation_id = _id(relation)
                if relation_id in relation_ids or _id(_field(relation, other)) != issue:
                    raise LinearConflict("Linear issue relation identity differs")
                relation_ids.add(relation_id)
                kind = _text(_field(relation, "type"), 40)
                if kind is None:
                    raise LinearError("Linear issue relation type is unavailable")
                target = _field(relation, edge)
                reference = self._issue_ref(target, key, grants) if target is not None else {"state": "restricted"}
                direction = "incoming" if connection == "inverseRelations" else "outgoing"
                if kind == "blocks":
                    kind = "blocked_by" if direction == "incoming" else "blocks"
                dependencies.append({
                    "kind": kind, "direction": direction, **reference,
                    "unresolved": kind == "blocked_by" and reference.get("state_type") != "completed",
                })
        if self._grants() != grants:
            raise LinearConflict("Linear issue read grant changed")
        parent = _field(record, "parent")
        assignee = _field(record, "assignee")
        return {
            **self._issue_ref(record, key, grants),
            "title": _text(record.get("title")), "updated_at": updated,
            "archived": _field(record, "archivedAt") is not None,
            "assignee": _id(assignee) if assignee is not None else None,
            "parent": self._issue_ref(parent, key, grants) if parent is not None else None,
            "dependencies": dependencies, "holds": grants[project]["holds"],
        }


class Sources:
    """Expose only registered read methods. Each integration is opt-in."""

    def __init__(
        self,
        *,
        git: GitSource | None = None,
        github: GitHubSource | None = None,
        linear: LinearSource | None = None,
        acceptance: AcceptanceSource | None = None,
        integrations: Mapping[str, Callable[[], dict]] | None = None,
    ):
        self._adapters = {"git": git, "github": github, "linear": linear, "acceptance": acceptance}
        self._checks = dict(integrations or {})
        if len(self._checks) > 20 or any(
            not isinstance(name, str) or not _INTEGRATION_NAMES.fullmatch(name) or name != name.lower()
            or not callable(check)
            for name, check in self._checks.items()
        ):
            raise ValueError("Integration read checks have invalid configuration")

    def call(self, name: str, args: dict) -> dict:
        if name == "get_integrations":
            return self.get_integrations()
        adapter_key = _OPERATIONS.get(name)
        if adapter_key is None:
            raise LookupError("Source operation is unavailable")
        adapter = self._adapters[adapter_key]
        if adapter is None:
            result = {"state": "unavailable", "reason": "adapter_disabled"}
            if name in _COLLECTIONS:
                result["items"] = []
            if name == "get_acceptance":
                result["accepted"] = False
            return result
        return getattr(adapter, name)(**args)

    def get_integrations(self) -> dict:
        items = []
        for name in sorted(self._adapters.keys() | self._checks.keys() | {"sentry"}):
            row = {"name": name, "state": "disabled", "observed_at": None}
            if name == "sentry":
                items.append(row)
                continue
            if self._adapters.get(name) is not None:
                row["state"] = "unverified"
            if name in self._checks:
                try:
                    observed = self._checks[name]()
                    if not isinstance(observed, dict) or observed.get("state") not in _INTEGRATION_STATES:
                        raise ValueError("Invalid integration read result")
                    observed_at = _timestamp(observed.get("observed_at"))
                    row["state"] = "unverified" if observed_at is None else observed["state"]
                    row["observed_at"] = observed_at
                except (RuntimeError, LookupError, OSError, TypeError, ValueError):
                    row["state"] = "unavailable"
            items.append(row)
        return {"state": "observed", "items": items}
