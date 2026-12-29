"""Read-only GitHub REST evidence for a single authorized repository."""

import json
from collections.abc import Callable, Collection
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode

from .ops_git import git_revision
from .ops_gitlinks import evidence_link, repository_name

_MAX_RESPONSE = 2 * 1024 * 1024
_PAGE = 50
_DEPLOYMENTS = 8


class GitHubEvidenceError(RuntimeError):
    """An upstream GitHub response failed evidence validation."""


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise GitHubEvidenceError("GitHub evidence has an invalid record")
    return value


def _rows(value: object, limit: int) -> list[dict]:
    if not isinstance(value, list) or len(value) > limit:
        raise RuntimeError("GitHub evidence has an invalid collection")
    return [_object(item) for item in value]


def _number(value: object, *, request: bool = False) -> int:
    if type(value) is not int or not 1 <= value <= (1 << 63) - 1:
        if request:
            raise ValueError("Expected a positive pull request number")
        raise RuntimeError("GitHub evidence has an invalid identity")
    return value


def _text(value: object, limit: int = 240) -> str | None:
    if isinstance(value, str) and len(value) <= limit and value.isprintable():
        return value
    return None


class GitHubSource:
    """Use a separately authorized read credential or an injected GET adapter."""

    def __init__(
        self,
        repository: str,
        revision: Callable[[], str | None],
        *,
        token: Callable[[], str] | None = None,
        request: Callable[[str], object] | None = None,
        deployment_hosts: Collection[str] = (),
    ):
        if (token is None) == (request is None):
            raise ValueError("Configure exactly one GitHub read transport")
        self.repository = repository_name(repository)
        self._revision = revision
        self._token = token
        self._request = request if request is not None else self._get
        self._deployment_hosts = frozenset(deployment_hosts)
        self._endpoint = f"/repos/{self.repository}"
        self._web = f"https://github.com/{self.repository}"

    def _get(self, path: str) -> object:
        credential = self._token()
        if (not isinstance(credential, str) or not credential or not credential.isascii()
                or any(ord(char) <= 32 or ord(char) >= 127 for char in credential)):
            raise RuntimeError("GitHub read credential is unavailable")
        connection = HTTPSConnection("api.github.com", timeout=4)
        try:
            connection.request("GET", path, headers={
                "Authorization": f"Bearer {credential}", "User-Agent": "UIF-operations",
                "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
            })
            response = connection.getresponse()
            if response.status == 404:
                raise LookupError("GitHub evidence is unavailable")
            if response.status in (401, 403):
                raise PermissionError("GitHub read access was denied")
            if response.status != 200:
                raise RuntimeError("GitHub evidence request failed")
            raw = response.read(_MAX_RESPONSE + 1)
        except (OSError, HTTPException):
            raise RuntimeError("GitHub evidence transport failed") from None
        finally:
            connection.close()
        if len(raw) > _MAX_RESPONSE:
            raise RuntimeError("GitHub evidence exceeds its size limit")
        try:
            return json.loads(raw)
        except (UnicodeError, ValueError):
            raise RuntimeError("GitHub evidence is not valid JSON") from None

    def _current(self) -> str | None:
        value = self._revision()
        if value is None:
            return None
        try:
            return git_revision(value)
        except ValueError:
            raise RuntimeError("Current GitHub evidence revision is invalid") from None

    def _read(self, path: str, **query: str | int) -> object:
        suffix = f"?{urlencode(query)}" if query else ""
        return self._request(self._endpoint + path + suffix)

    def _result(self, revision: str | None, **fields):
        if revision != self._current():
            return {"state": "invalidated", "repository": self.repository, "revision": revision, "items": []}
        return {"state": "observed", "repository": self.repository, "revision": revision, **fields}

    def get_pull_request(self, number: int) -> dict:
        number = _number(number, request=True)
        pull = _object(self._read(f"/pulls/{number}"))
        base, head = _object(pull.get("base")), _object(pull.get("head"))
        base_repository = _object(base.get("repo")).get("full_name")
        if pull.get("number") != number or not isinstance(base_repository, str) or (
            base_repository.casefold() != self.repository.casefold()
        ):
            raise RuntimeError("GitHub returned a different pull request")
        head_repository = head.get("repo")
        if head_repository is not None:
            head_repository = repository_name(_object(head_repository).get("full_name"))
        return {
            "state": "observed", "repository": self.repository, "number": number,
            "title": _text(pull.get("title")), "status": _text(pull.get("state")),
            "draft": pull.get("draft") is True, "merged": pull.get("merged") is True,
            "base": git_revision(base.get("sha")), "head": git_revision(head.get("sha")),
            "base_ref": _text(base.get("ref")), "head_ref": _text(head.get("ref")),
            "head_repository": head_repository,
            "updated_at": _text(pull.get("updated_at")),
            "url": f"{self._web}/pull/{number}",
        }

    def get_workflow_results(self) -> dict:
        revision = self._current()
        if revision is None:
            return {"state": "unavailable", "repository": self.repository, "revision": None, "items": []}
        workflow = _object(self._read("/actions/runs", head_sha=revision, per_page=_PAGE))
        checks = _object(self._read(f"/commits/{revision}/check-runs", filter="latest", per_page=_PAGE))
        items = []
        truncated = False
        for kind, collection, field in (
            ("workflow", workflow, "workflow_runs"), ("check", checks, "check_runs"),
        ):
            rows = _rows(collection.get(field), _PAGE)
            count = collection.get("total_count")
            if type(count) is not int or count < len(rows):
                raise RuntimeError("GitHub evidence has an invalid result count")
            truncated |= count > len(rows)
            for row in rows:
                if row.get("head_sha") != revision:
                    raise RuntimeError("GitHub workflow or check revision differs")
                identifier = _number(row.get("id"))
                item = {
                    "kind": kind, "id": identifier, "revision": revision, "name": _text(row.get("name")),
                    "status": _text(row.get("status")), "conclusion": _text(row.get("conclusion")),
                    "updated_at": _text(row.get("updated_at") if kind == "workflow" else row.get("completed_at")),
                }
                if kind == "workflow":
                    run_repository = _object(row.get("repository")).get("full_name")
                    if not isinstance(run_repository, str) or run_repository.casefold() != self.repository.casefold():
                        raise RuntimeError("GitHub workflow repository differs")
                    item["url"] = f"{self._web}/actions/runs/{identifier}"
                    item["attempt"] = _number(row.get("run_attempt"))
                else:
                    item["url"] = evidence_link(
                        row.get("html_url"), {"github.com"}, prefix=f"/{self.repository}/"
                    )
                    app = row.get("app")
                    item["app"] = _text(_object(app).get("slug")) if app is not None else None
                items.append(item)
        return self._result(revision, items=items, truncated=truncated)

    def get_deployment_evidence(self) -> dict:
        revision = self._current()
        if revision is None:
            return {"state": "unavailable", "repository": self.repository, "revision": None, "items": []}
        rows = _rows(self._read("/deployments", sha=revision, per_page=_DEPLOYMENTS), _DEPLOYMENTS)
        items = []
        for row in rows:
            if row.get("sha") != revision:
                raise RuntimeError("GitHub deployment revision differs")
            identifier = _number(row.get("id"))
            environment = _text(row.get("environment"))
            statuses = _rows(self._read(f"/deployments/{identifier}/statuses", per_page=1), 1)
            status = statuses[0] if statuses else {}
            if status and status.get("environment") != environment:
                raise RuntimeError("GitHub deployment status environment differs")
            items.append({
                "id": identifier, "revision": revision, "environment": environment,
                "status": _text(status.get("state")) or "unknown",
                "status_id": _number(status.get("id")) if status else None,
                "updated_at": _text(status.get("updated_at")),
                "url": evidence_link(status.get("environment_url"), self._deployment_hosts),
            })
        return self._result(revision, items=items, truncated=len(rows) == _DEPLOYMENTS)
