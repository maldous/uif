"""Read-only GitHub REST evidence for a single authorized repository."""

import json
from collections.abc import Callable, Collection
from datetime import datetime
from functools import partial
from http.client import HTTPException, HTTPSConnection
from time import monotonic
from urllib.parse import urlencode

from .ops_git import git_revision
from .ops_gitlinks import evidence_link, repository_name

_MAX_RESPONSE = 2 * 1024 * 1024
_PAGE = 50
_DEPLOYMENTS = 8
_JOB_RUNS = 3
_JOBS = 10
_TIMEOUT = 4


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


def _optional_id(value: object) -> int | None:
    return None if value is None else _number(value)


def _require_links(record: dict, **expected: str) -> None:
    """Validate supplied API links as evidence only. Never dereference them."""
    if any(key in record and record[key] != url for key, url in expected.items()):
        raise GitHubEvidenceError("GitHub evidence points to a different resource")


def _unique(rows: list[dict]) -> None:
    if len({_number(row.get("id")) for row in rows}) != len(rows):
        raise GitHubEvidenceError("Ambiguous GitHub evidence identity")


def _text(value: object, limit: int = 240) -> str | None:
    if isinstance(value, str) and len(value) <= limit and value.isprintable():
        return value
    return None


def _timestamp(value: object) -> datetime | None:
    stamp = _text(value, 40)
    if stamp:
        try:
            parsed = datetime.fromisoformat(stamp)
            return parsed if parsed.tzinfo is not None else None
        except ValueError:
            pass
    return None


def _timing(row: dict) -> dict:
    start = _timestamp(row.get("started_at"))
    end = _timestamp(row.get("completed_at"))
    return {
        "started_at": start.isoformat() if start else None,
        "completed_at": end.isoformat() if end else None,
        "duration_seconds": (end - start).total_seconds() if start and end and end >= start else None,
    }


def _page(items: list, truncated: bool) -> dict:
    return {"state": "observed", "items": items, "truncated": truncated}


def _gap(state: str = "unavailable") -> dict:
    return {"state": state, "items": [], "truncated": None}


def _supplement(read: Callable[[], dict]) -> dict:
    """A missing optional grant, incomplete response or timeout cannot erase the primary evidence."""
    try:
        return read()
    except PermissionError:
        return _gap("denied")
    except (LookupError, RuntimeError, ValueError, OSError, HTTPException):
        return _gap()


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
        public_uif: bool = False,
    ):
        if type(public_uif) is not bool or (public_uif and repository != "maldous/uif"):
            raise ValueError("Anonymous reads are limited to the public UIF repository")
        self._public = public_uif
        if sum((token is not None, request is not None, public_uif)) != 1:
            raise ValueError("Configure exactly one GitHub read transport")
        self.repository = repository_name(repository)
        self._revision = revision
        self._token = token
        self._request = request
        self._deployment_hosts = frozenset(deployment_hosts)
        self._endpoint = f"/repos/{self.repository}"
        self._web = f"https://github.com/{self.repository}"
        self._api = f"https://api.github.com{self._endpoint}"

    def _get(self, path: str, end: float) -> object:
        credential = None if self._public else self._token()
        if not self._public and (not isinstance(credential, str) or not credential or not credential.isascii()
                or any(ord(char) <= 32 or ord(char) >= 127 for char in credential)):
            raise RuntimeError("GitHub read credential is unavailable")
        timeout = end - monotonic()
        if timeout <= 0:
            raise TimeoutError("GitHub evidence deadline elapsed")
        connection = HTTPSConnection("api.github.com", timeout=timeout)
        try:
            connection.request("GET", path, headers={
                **({} if self._public else {"Authorization": f"Bearer {credential}"}),
                "User-Agent": "UIF-operations",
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
        except (PermissionError, TimeoutError):
            raise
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

    def _read(self, path: str, *, deadline: float, **query: str | int) -> object:
        suffix = f"?{urlencode(query)}" if query else ""
        url = self._endpoint + path + suffix
        now = monotonic()
        end = min(deadline, now + _TIMEOUT)
        if now >= end:
            raise TimeoutError("GitHub evidence deadline elapsed")
        result = self._request(url) if self._request is not None else self._get(url, end)
        # Socket timeouts bound individual operations only. Discard late results.
        if monotonic() >= end:
            raise TimeoutError("GitHub evidence deadline elapsed")
        return result

    def _result(self, revision: str | None, **fields):
        if revision != self._current():
            return {"state": "invalidated", "repository": self.repository, "revision": revision, "items": []}
        return {"state": "observed", "repository": self.repository, "revision": revision, **fields}

    def _pull(self, number: int, deadline: float) -> dict:
        pull = _object(self._read(f"/pulls/{number}", deadline=deadline))
        _require_links(pull, url=f"{self._api}/pulls/{number}")
        base, head = _object(pull.get("base")), _object(pull.get("head"))
        base_repository = _object(base.get("repo")).get("full_name")
        if _number(pull.get("number")) != number or not isinstance(base_repository, str) or (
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

    def _reviews(self, number: int, deadline: float) -> dict:
        root = f"/pulls/{number}"
        url = f"{self._api}{root}"
        reviews = _rows(self._read(root + "/reviews", per_page=_PAGE, deadline=deadline), _PAGE)
        items = []
        for row in reviews:
            if row.get("pull_request_url") != url:
                raise GitHubEvidenceError("Review belongs to another pull request")
            state = row.get("state")
            if state not in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED", "COMMENTED", "PENDING"):
                raise GitHubEvidenceError("Unknown review disposition")
            submitted = _timestamp(row.get("submitted_at"))
            items.append({
                "id": _number(row.get("id")), "state": state,
                "revision": git_revision(row["commit_id"]) if row.get("commit_id") else None,
                "submitted_at": submitted.isoformat() if submitted else None,
            })
        _unique(items)
        return _page(items, len(reviews) == _PAGE)

    def _threads(self, number: int, deadline: float) -> dict:
        root = f"/pulls/{number}"
        url = f"{self._api}{root}"
        comments = _rows(self._read(root + "/comments", per_page=_PAGE, deadline=deadline), _PAGE)
        groups = {}
        seen = set()
        for row in comments:
            identifier = _number(row.get("id"))
            if row.get("pull_request_url") != url or identifier in seen:
                raise GitHubEvidenceError("Review comment identity differs")
            seen.add(identifier)
            reply = row.get("in_reply_to_id")
            parent = identifier if reply is None else _number(reply)
            thread = groups.setdefault(parent, {
                "root_comment_id": parent, "root_observed": False, "revision": None,
                "observed_replies": 0, "resolved": None,
            })
            if reply is None:
                thread.update(root_observed=True, revision=git_revision(row.get("commit_id")))
            else:
                thread["observed_replies"] += 1
        incomplete = len(comments) == _PAGE or any(not group["root_observed"] for group in groups.values())
        return _page(list(groups.values()), incomplete)

    def get_pull_request(self, number: int) -> dict:
        number = _number(number, request=True)
        deadline = monotonic() + _TIMEOUT
        try:
            pull = self._pull(number, deadline)
        except TimeoutError:
            return {"state": "unavailable", "repository": self.repository, "number": number}
        reviews = _supplement(lambda: self._reviews(number, deadline))
        threads = _supplement(lambda: self._threads(number, deadline))
        if any(page["state"] == "observed" for page in (reviews, threads)):
            # Never attach conversations to a moving PR or an unverified second observation.
            latest = _supplement(lambda: self._pull(number, deadline))
            if latest["state"] != "observed":
                return {"state": latest["state"], "repository": self.repository, "number": number}
            if latest != pull:
                return {"state": "invalidated", "repository": self.repository, "number": number}
        return {**pull, "reviews": reviews, "threads": threads}

    def _jobs(self, run: dict, checks: dict, deadline: float) -> dict:
        path = f"/actions/runs/{run['id']}/attempts/{run['attempt']}/jobs"
        result = _object(self._read(path, per_page=_JOBS, deadline=deadline))
        jobs = _rows(result.get("jobs"), _JOBS)
        count = result.get("total_count")
        if type(count) is not int or count < len(jobs):
            raise GitHubEvidenceError("Invalid job count")
        items = []
        for row in jobs:
            identifier = _number(row.get("id"))
            if (_number(row.get("run_id")) != run["id"] or row.get("head_sha") != run["revision"]
                    or _number(row.get("run_attempt", run["attempt"])) != run["attempt"]
                    or row.get("url") != f"{self._api}/actions/jobs/{identifier}"):
                raise GitHubEvidenceError("Job does not match the selected run attempt")
            _require_links(row, run_url=f"{self._api}/actions/runs/{run['id']}")
            check_url = row.get("check_run_url")
            check_id = None
            if check_url is not None:
                prefix = f"{self._api}/check-runs/"
                suffix = (_text(check_url) or "").removeprefix(prefix)
                if not suffix.isdecimal() or check_url != f"{prefix}{suffix}":
                    raise GitHubEvidenceError("Job check belongs to another repository")
                check_id = _number(int(suffix))
                if str(check_id) != suffix or _number(row.get("check_run_id", check_id)) != check_id:
                    raise GitHubEvidenceError("Malformed check identity")
                if check_id in checks:
                    suite = checks[check_id]["suite_id"]
                    if suite is not None and run["suite_id"] is not None and suite != run["suite_id"]:
                        raise GitHubEvidenceError("Job and check belong to different suites")
                    if suite is None or run["suite_id"] is None:
                        check_id = None
                else:
                    check_id = None
            runner = row.get("runner_id")
            status = row.get("status")
            conclusion = row.get("conclusion")
            items.append({
                "id": identifier, "check_id": check_id, **_timing(row),
                "status": status if status in ("queued", "waiting", "pending", "in_progress", "completed") else None,
                "conclusion": conclusion if conclusion in (
                    "success", "failure", "cancelled", "skipped", "neutral", "action_required",
                    "timed_out", "stale", "startup_failure",
                ) else None,
                "runner_assigned": runner > 0 if type(runner) is int and runner >= 0 else None,
            })
        _unique(items)
        return _page(items, count > len(jobs))

    def get_workflow_results(self) -> dict:
        deadline = monotonic() + 2 * _TIMEOUT
        revision = self._current()
        if revision is None:
            return {"state": "unavailable", "repository": self.repository, "revision": None, "items": []}
        try:
            workflow = _object(self._read("/actions/runs", deadline=deadline, head_sha=revision, per_page=_PAGE))
            checks = _object(self._read(
                f"/commits/{revision}/check-runs", deadline=deadline, filter="latest", per_page=_PAGE
            ))
        except TimeoutError:
            return {"state": "unavailable", "repository": self.repository, "revision": revision, "items": []}
        items = []
        truncated = False
        for kind, collection, field in (
            ("workflow", workflow, "workflow_runs"), ("check", checks, "check_runs"),
        ):
            rows = _rows(collection.get(field), _PAGE)
            _unique(rows)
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
                    _require_links(row, url=f"{self._api}/actions/runs/{identifier}")
                    run_repository = _object(row.get("repository")).get("full_name")
                    if not isinstance(run_repository, str) or run_repository.casefold() != self.repository.casefold():
                        raise RuntimeError("GitHub workflow repository differs")
                    item["url"] = f"{self._web}/actions/runs/{identifier}"
                    item["attempt"] = _number(row.get("run_attempt"))
                    item["workflow_id"] = _optional_id(row.get("workflow_id"))
                    item["suite_id"] = _optional_id(row.get("check_suite_id"))
                    if item["suite_id"] is not None:
                        _require_links(row, check_suite_url=f"{self._api}/check-suites/{item['suite_id']}")
                    if item["workflow_id"] is not None:
                        _require_links(row, workflow_url=f"{self._api}/actions/workflows/{item['workflow_id']}")
                else:
                    _require_links(row, url=f"{self._api}/check-runs/{identifier}")
                    item["url"] = evidence_link(
                        row.get("html_url"), {"github.com"}, prefix=f"/{self.repository}/"
                    )
                    app = row.get("app")
                    item["app"] = _text(_object(app).get("slug")) if app is not None else None
                    item["app_id"] = _optional_id(app.get("id")) if app else None
                    suite = _object(row["check_suite"]) if row.get("check_suite") else {}
                    item["suite_id"] = _optional_id(suite.get("id"))
                    if "check_suite_id" in row and _number(row["check_suite_id"]) != item["suite_id"]:
                        raise GitHubEvidenceError("Conflicting check suite identities")
                    if item["suite_id"] is not None:
                        _require_links(suite, url=f"{self._api}/check-suites/{item['suite_id']}")
                    item.update(_timing(row))
                items.append(item)
        by_check = {row["id"]: row for row in items if row["kind"] == "check"}
        runs = [row for row in items if row["kind"] == "workflow"]
        owners = {}
        for index, run in enumerate(runs):
            run["jobs"] = (_supplement(partial(self._jobs, run, by_check, deadline))
                           if index < _JOB_RUNS else _gap("not_sampled"))
            for job in run["jobs"]["items"]:
                for field in ("id", "check_id"):
                    if job[field] is not None:
                        owners.setdefault((field, job[field]), []).append(run)
        # Do not choose a winner when different jobs or attempts claim the same record.
        for claimants in owners.values():
            if len(claimants) > 1:
                for run in claimants:
                    run["jobs"] = _gap()
        return self._result(revision, items=items, truncated=truncated)

    def _releases(self, revision: str, deadline: float) -> dict:
        # A release's target_commitish may be a mutable branch. Require tag readback.
        releases = _rows(self._read("/releases", per_page=_DEPLOYMENTS, deadline=deadline), _DEPLOYMENTS)
        tags = _rows(self._read("/tags", per_page=_PAGE, deadline=deadline), _PAGE)
        _unique(releases)
        targets = {}
        for tag in tags:
            name = _text(tag.get("name"))
            if not name or name in targets:
                raise GitHubEvidenceError("Invalid release tag observation")
            commit = _object(tag.get("commit"))
            sha = git_revision(commit.get("sha"))
            if commit.get("url") != f"{self._api}/commits/{sha}":
                raise GitHubEvidenceError("Release tag belongs to another repository")
            targets[name] = sha
        items = []
        incomplete = len(releases) == _DEPLOYMENTS or len(tags) == _PAGE
        for row in releases:
            if row.get("draft") is True:
                continue
            if row.get("draft") is not False or type(row.get("prerelease")) is not bool:
                raise GitHubEvidenceError("Release publication status is unknown")
            identifier = _number(row.get("id"))
            if row.get("url") != f"{self._api}/releases/{identifier}":
                raise GitHubEvidenceError("Release belongs to another repository")
            tag = _text(row.get("tag_name"))
            published = _timestamp(row.get("published_at"))
            if tag not in targets or not published:
                incomplete = True
            elif targets[tag] == revision:
                items.append({
                    "id": identifier, "revision": revision, "published_at": published.isoformat(),
                    "prerelease": row["prerelease"],
                })
        return _page(items, incomplete)

    def get_deployment_evidence(self) -> dict:
        deadline = monotonic() + (1 + _DEPLOYMENTS) * _TIMEOUT
        revision = self._current()
        if revision is None:
            return {"state": "unavailable", "repository": self.repository, "revision": None, "items": []}
        try:
            rows = _rows(self._read(
                "/deployments", deadline=deadline, sha=revision, per_page=_DEPLOYMENTS
            ), _DEPLOYMENTS)
        except TimeoutError:
            return {"state": "unavailable", "repository": self.repository, "revision": revision, "items": []}
        _unique(rows)
        items = []
        observed_statuses = set()
        for row in rows:
            if row.get("sha") != revision:
                raise RuntimeError("GitHub deployment revision differs")
            identifier = _number(row.get("id"))
            environment = _text(row.get("environment"))
            deployment = f"{self._api}/deployments/{identifier}"
            _require_links(row, url=deployment, statuses_url=deployment + "/statuses", repository_url=self._api)
            try:
                statuses = _rows(self._read(
                    f"/deployments/{identifier}/statuses", deadline=deadline, per_page=1
                ), 1)
            except TimeoutError:
                return {"state": "unavailable", "repository": self.repository, "revision": revision, "items": []}
            status = statuses[0] if statuses else {}
            if status:
                status_id = _number(status.get("id"))
                _require_links(status, deployment_url=deployment, repository_url=self._api,
                               url=f"{deployment}/statuses/{status_id}")
                if "deployment" in status:
                    parent = _object(status["deployment"])
                    _require_links(parent, url=deployment)
                    if _number(parent.get("id")) != identifier:
                        raise GitHubEvidenceError("Deployment status parent differs")
                if (_number(status.get("deployment_id", identifier)) != identifier
                        or status_id in observed_statuses or status.get("environment") != environment):
                    raise GitHubEvidenceError("GitHub deployment status parent or environment differs")
                observed_statuses.add(status_id)
            items.append({
                "id": identifier, "revision": revision, "environment": environment,
                "status": _text(status.get("state")) or "unknown",
                "status_id": _number(status.get("id")) if status else None,
                "updated_at": _text(status.get("updated_at")),
                "url": evidence_link(status.get("environment_url"), self._deployment_hosts),
            })
        releases = (_supplement(lambda: self._releases(revision, deadline))
                    if len(rows) <= _DEPLOYMENTS - 2 else _gap("not_sampled"))
        return self._result(revision, items=items, truncated=len(rows) == _DEPLOYMENTS, releases=releases)
