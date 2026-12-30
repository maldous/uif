"""Protected GitHub operations used by the coordinator's durable journal."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
from typing import TYPE_CHECKING
from urllib.parse import quote, urlencode
from uuid import UUID

if TYPE_CHECKING:
    from .github_app import GitHubApp


class PublicationError(RuntimeError):
    """Publication could not be verified."""


class PublicationBlocked(PublicationError):
    """Source, authorization or protected destination did not match."""


class PublicationPending(PublicationError):
    """GitHub has not produced a terminal decision for the exact source."""


class PublicationUnavailable(PublicationError):
    """A read or local preparation failed before any remote submission."""


class PublicationNotSubmitted(PublicationUnavailable):
    """The local CLI did not launch after the submission marker was recorded."""


class PublicationUncertain(PublicationError):
    """A remote mutation was attempted and requires authoritative readback."""


_SHA = re.compile(r"[a-f0-9]{40}")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*")
_REF_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_WORKFLOW = re.compile(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml")
_USER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*(?:\[bot\])?")
_GITHUB_ACTIONS = 15368
_REVIEW_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $cursor: String, $userAuth: Boolean!) {
  viewer @include(if: $userAuth) { login }
  repository(owner: $owner, name: $name) {
    nameWithOwner
    viewerPermission @include(if: $userAuth)
    pullRequest(number: $number) {
      number url headRefName headRefOid baseRefName baseRefOid state isDraft reviewDecision
      reviewThreads(first: 100, after: $cursor) {
        nodes { id isResolved }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""
_MARKER = "<!-- uif-publication:"
_APP_GIT_HELPER = ("!f() { if test \"$1\" = get; then "
                   "printf 'username=x-access-token\\npassword=%s\\n\\n' \"$GH_TOKEN\"; fi; }; f")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PublicationBlocked(message)


def _sha(value: object) -> str:
    _require(isinstance(value, str) and _SHA.fullmatch(value) is not None,
             "Invalid or missing Git object ID")
    return value


def _valid_ref(ref: str) -> bool:
    return (isinstance(ref, str) and ".." not in ref and not ref.endswith(".")
            and all(_REF_PART.fullmatch(part) and not part.endswith(".lock")
                    for part in ref.split("/")))


def _objects(value: object) -> list[dict]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise PublicationUnavailable("GitHub returned an invalid collection")
    return value


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise PublicationUnavailable("GitHub returned an invalid object")
    return value


def _positive_int(value: object) -> bool:
    return type(value) is int and value > 0


def project_rules_digest(rows: list[dict]) -> str:
    """Bind every rule field, ignoring only row ordering and JSON formatting."""
    encoded = sorted(
        json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False)
        for row in rows
    )
    return sha256(("[" + ",".join(encoded) + "]").encode()).hexdigest()


@dataclass(frozen=True)
class TrustedCheck:
    context: str
    app_id: int
    workflow_id: int | None = None
    workflow_path: str | None = None
    workflow_blob_sha: str | None = None
    purpose: str | None = None

    def __post_init__(self) -> None:
        _require(isinstance(self.context, str) and bool(self.context.strip())
                 and _positive_int(self.app_id), "Invalid trusted check binding")
        if (self.workflow_id, self.workflow_path, self.workflow_blob_sha) != (None, None, None):
            _require(_positive_int(self.workflow_id) and isinstance(self.workflow_path, str)
                     and _WORKFLOW.fullmatch(self.workflow_path) is not None,
                     "Invalid trusted workflow binding")
            _sha(self.workflow_blob_sha)
        _require(self.purpose in (None, "security", "engineering"), "Unsupported project check purpose")


@dataclass(frozen=True)
class RulesetWitness:
    ruleset_id: int
    updated_at: str
    bypass_actors: tuple | list

    def __post_init__(self) -> None:
        try:
            timestamp = datetime.fromisoformat(self.updated_at)
        except (TypeError, ValueError):
            raise PublicationBlocked("Invalid ruleset witness timestamp") from None
        _require(_positive_int(self.ruleset_id) and timestamp.tzinfo is not None
                 and isinstance(self.bypass_actors, (tuple, list)) and not self.bypass_actors,
                 "Ruleset witness must attest to an empty bypass list at an exact revision")
        object.__setattr__(self, "bypass_actors", ())


@dataclass(frozen=True)
class PublisherPolicy:
    repository: str
    repository_id: int
    base_branch: str
    actor: str
    checks: tuple[TrustedCheck, ...]
    ruleset_witnesses: tuple[RulesetWitness, ...] = ()
    project_rules_sha256: str | None = None

    def __post_init__(self) -> None:
        _require(isinstance(self.repository, str) and _REPOSITORY.fullmatch(self.repository),
                 "Invalid authorized GitHub repository")
        _require(_positive_int(self.repository_id) and _valid_ref(self.base_branch)
                 and isinstance(self.actor, str) and _USER.fullmatch(self.actor),
                 "Invalid publisher destination or identity")
        _require(len(self.checks) >= 2 and all(isinstance(check, TrustedCheck) for check in self.checks)
                 and len({check.context.casefold() for check in self.checks}) == len(self.checks),
                 "Unique trusted check bindings are required")
        if self.project_rules_sha256 is None:
            _require(all(check.purpose is None for check in self.checks)
                     and any(check.workflow_id is not None for check in self.checks)
                     and any(check.workflow_id is None for check in self.checks),
                     "Trusted security and engineering check bindings are required")
        else:
            self._validate_project_policy()
        _require(all(isinstance(row, RulesetWitness) for row in self.ruleset_witnesses)
                 and len({row.ruleset_id for row in self.ruleset_witnesses}) == len(self.ruleset_witnesses),
                 "Ruleset witness identities must be valid and unique")

    def _validate_project_policy(self) -> None:
        _require(isinstance(self.project_rules_sha256, str)
                 and re.fullmatch(r"[a-f0-9]{64}", self.project_rules_sha256)
                 and self.actor.endswith("[bot]") and self.base_branch == "develop",
                 "A project policy requires an exact rules digest, app actor and develop base")
        _require(all(check.app_id == _GITHUB_ACTIONS and check.workflow_id is not None
                     for check in self.checks), "Every project check requires a trusted Actions workflow")
        roles = [check for check in self.checks if check.purpose is not None]
        _require(len(roles) == 2 and {check.purpose for check in roles} == {"security", "engineering"}
                 and len({check.workflow_id for check in roles}) == 2
                 and len({check.workflow_path for check in roles}) == 2,
                 "Project policy must pin distinct named security and engineering workflows")


@dataclass(frozen=True)
class Publication:
    repository: str
    branch: str
    base_branch: str
    base_sha: str
    candidate_sha: str
    candidate_tree: str
    operation_id: str
    previous_sha: str | None = None

    def __post_init__(self) -> None:
        try:
            valid_id = isinstance(self.operation_id, str) and str(UUID(self.operation_id)) == self.operation_id
        except ValueError:
            valid_id = False
        _require(valid_id and _valid_ref(self.branch) and _valid_ref(self.base_branch)
                 and self.branch.startswith("feature/") and self.operation_id in self.branch
                 and self.branch != self.base_branch,
                 "Publication requires a unique, operation-bound feature branch")
        _require(_sha(self.base_sha) != _sha(self.candidate_sha), "Candidate must differ from the base")
        _sha(self.candidate_tree)
        if self.previous_sha is not None:
            _require(_sha(self.previous_sha) not in {self.base_sha, self.candidate_sha},
                     "A branch revision needs a distinct previous candidate")

    def parents(self) -> list[str]:
        return [self.base_sha] if self.previous_sha is None else [self.base_sha, self.previous_sha]


@dataclass(frozen=True)
class ReviewEvidence:
    candidate_sha: str
    base_sha: str
    reviewer: str
    open_findings: tuple[str, ...]


@dataclass(frozen=True)
class PullRequest:
    number: int
    url: str
    merged: bool


@dataclass(frozen=True)
class MergeReceipt:
    number: int
    url: str
    merge_sha: str
    tree: str
    base_tip: str


class GitHubPublisher:
    def __init__(self, policy: PublisherPolicy, *, gh: str = "gh", git: str = "git",
                 token: str | GitHubApp | None = None, timeout: float = 45.0) -> None:
        self.policy = policy
        self._gh = shutil.which(gh)
        self._git = shutil.which(git)
        if self._gh is None or self._git is None:
            raise PublicationUnavailable("Git and GitHub CLI are required")
        self._gh = os.path.abspath(self._gh)
        self._git = os.path.abspath(self._git)
        self._app_auth = token is not None and not isinstance(token, str)
        if self._app_auth:
            from .github_app import GitHubApp

            _require(isinstance(token, GitHubApp) and token.policy == policy,
                     "GitHub App credential is outside the enrolled publisher policy")
        else:
            _require(not policy.actor.endswith("[bot]"), "A GitHub App actor requires its verified installation credential")
        self._token = token
        self._timeout = timeout
        self._repo_path = f"repos/{policy.repository}"

    def _environment(self, *, authenticated: bool) -> dict[str, str]:
        env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("GIT_") and key not in {
                "GH_DEBUG", "GH_HOST", "GH_REPO", "GH_FORCE_TTY", "GITHUB_TOKEN",
                "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
            }
        }
        env.update({
            "GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1",
        })
        if authenticated:
            if self._app_auth:
                env["GH_TOKEN"] = self._token()
            elif self._token is not None:
                env["GH_TOKEN"] = self._token
            elif "GH_TOKEN" not in env and "GITHUB_TOKEN" in os.environ:
                env["GH_TOKEN"] = os.environ["GITHUB_TOKEN"]
        else:
            env.pop("GH_TOKEN", None)
        return env

    def _run(self, command: list[str], *, action: str, payload: dict | None = None,
             authenticated: bool = False, remote_mutation: bool = False,
             before_submit: Callable[[], None] | None = None) -> str:
        error_type = PublicationUncertain if remote_mutation else PublicationUnavailable
        env = self._environment(authenticated=authenticated)
        request_body = json.dumps(payload) if payload is not None else ""
        # A guard failure proves this invocation never submitted the remote write.
        if before_submit is not None:
            before_submit()
        stopping = getattr(self, "stopping", None)
        if remote_mutation and stopping is not None and stopping.is_set():
            raise PublicationNotSubmitted("Publisher is stopping before remote submission")
        try:
            result = subprocess.run(
                command, input=request_body,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=self._timeout, env=env, cwd="/",
                check=False,
            )
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            launch_error = PublicationNotSubmitted if remote_mutation else PublicationUnavailable
            raise launch_error(f"{action} could not launch its local CLI") from None
        except (OSError, subprocess.TimeoutExpired):
            raise error_type(f"{action} did not complete") from None
        if result.returncode != 0:
            status = re.search(r"\(HTTP ([1-5][0-9]{2})\)", result.stderr)
            if authenticated and self._app_auth and re.search(
                r"\(HTTP 401\)|Authentication failed|returned error: 401", result.stderr,
            ):
                self._token.invalidate(env["GH_TOKEN"])
            hint = f" (HTTP {status.group(1)})" if status else ""
            raise error_type(f"{action} failed{hint}")
        return result.stdout

    def _api(self, path: str, *, method: str = "GET", payload: dict | None = None,
             paginate: bool = False, before_submit: Callable[[], None] | None = None) -> object:
        command = [self._gh, "api", path, "--hostname", "github.com", "--method", method,
                   "--header", "Accept: application/vnd.github+json"]
        if paginate:
            command.extend(("--paginate", "--slurp"))
        if payload is not None:
            command.extend(("--input", "-"))
        mutation = method != "GET" and path != "graphql"
        raw = self._run(command, action="GitHub mutation" if mutation else "GitHub read",
                        payload=payload, authenticated=True, remote_mutation=mutation,
                        before_submit=before_submit)
        try:
            return json.loads(raw)
        except ValueError:
            error_type = PublicationUncertain if mutation else PublicationUnavailable
            raise error_type("GitHub returned an invalid response") from None

    def _pages(self, path: str, field: str | None = None) -> list[dict]:
        pages = self._api(path, paginate=True)
        if not isinstance(pages, list) or not pages:
            raise PublicationUnavailable("GitHub pagination produced no response")
        if field is None:
            return [row for page in pages for row in _objects(page)]
        rows = [row for page in pages for row in _objects(_object(page).get(field))]
        if any(_object(page).get("total_count") != len(rows) for page in pages):
            raise PublicationUnavailable("GitHub pagination did not return a consistent complete collection")
        return rows

    def _target(self, target: Publication) -> None:
        _require(target.repository == self.policy.repository and target.base_branch == self.policy.base_branch,
                 "Publication destination is outside the enrolled repository and branch")

    def _same_repo(self, value: object) -> bool:
        return (isinstance(value, dict) and value.get("full_name") == self.policy.repository
                and value.get("id") == self.policy.repository_id)

    def _repository(self, *, write: bool = False) -> None:
        repo = _object(self._api(self._repo_path))
        _require(self._same_repo(repo), "GitHub repository identity mismatch")
        _require(repo.get("private") is False and repo.get("visibility") == "public",
                 "Delivery requires verified public source")
        if write:
            _require(repo.get("allow_merge_commit") is True and repo.get("archived") is False
                     and repo.get("disabled") is False,
                     "Repository does not advertise the required publisher permissions")
            if not self._app_auth:
                user = _object(self._api("user"))
                _require(user.get("login") == self.policy.actor,
                         "Authenticated GitHub actor does not match publisher custody")
                _require(_object(repo.get("permissions")).get("push") is True,
                         "Authenticated GitHub user lacks repository push permission")

    def _base_tip(self) -> str:
        branch = _object(self._api(f"{self._repo_path}/branches/{quote(self.policy.base_branch, safe='')}"))
        _require(branch.get("name") == self.policy.base_branch and branch.get("protected") is True,
                 "Destination branch is missing or its protection changed")
        return _sha(_object(branch.get("commit")).get("sha"))

    def base_tip(self, repository: str, base_branch: str) -> str:
        _require(repository == self.policy.repository and base_branch == self.policy.base_branch,
                 "Base readback is outside the enrolled repository and branch")
        self._repository()
        return self._base_tip()

    def _ref_tip(self, target: Publication) -> str | None:
        path = quote(target.branch, safe="/")
        ref = f"refs/heads/{target.branch}"
        rows = self._pages(f"{self._repo_path}/git/matching-refs/heads/{path}?per_page=100")
        for row in rows:
            _require(isinstance(row.get("ref"), str) and row["ref"].startswith(ref),
                     "GitHub returned an unrelated feature ref")
        _require(len(rows) <= 1 and (not rows or rows[0].get("ref") == ref),
                 "Feature branch is ambiguous")
        if not rows:
            return None
        obj = _object(rows[0].get("object"))
        _require(obj.get("type") == "commit", "Feature branch does not point to a Git commit")
        return _sha(obj.get("sha"))

    def _branch(self, target: Publication) -> str | None:
        observed = self._ref_tip(target)
        _require(observed in (None, target.candidate_sha), "Feature branch points at a different candidate")
        return observed

    def lookup_branch(self, target: Publication) -> str | None:
        self._target(target)
        self._repository()
        return self._branch(target)

    def revision_branch(self, target: Publication) -> str:
        self._target(target)
        _require(target.previous_sha is not None, "Branch revision has no previous candidate")
        self._repository()
        observed = self._ref_tip(target)
        _require(observed in (target.previous_sha, target.candidate_sha),
                 "Original feature branch is absent or points at an unrelated candidate")
        return observed

    def _commit(self, sha: str, tree: str, parents: list[str]) -> None:
        commit = _object(self._api(f"{self._repo_path}/git/commits/{sha}"))
        observed_parents = [item.get("sha") for item in _objects(commit.get("parents"))]
        _require(commit.get("sha") == sha and _object(commit.get("tree")).get("sha") == tree
                 and observed_parents == parents, "GitHub commit parents or tree did not match")

    def _git_local(self, directory: Path, *args: str) -> str:
        return self._run([self._git, "-C", str(directory), *args], action="Local Git preparation")

    def push_branch(self, target: Publication, checkout: Path, *, before_submit: Callable[[], None]) -> None:
        _require(callable(before_submit), "GitHub branch publication requires a final authority guard")
        self._target(target)
        self._repository(write=True)
        _require(self._base_tip() == target.base_sha, "Integration base changed before branch publication")
        observed = self._ref_tip(target)
        if target.previous_sha is None:
            _require(observed is None, "Feature branch already exists; reconcile the original push")
        else:
            _require(observed == target.previous_sha, "Original feature branch changed before revision")
        try:
            checkout = checkout.resolve(strict=True)
        except OSError:
            raise PublicationUnavailable("Coordinator checkout is unavailable") from None
        expected = " ".join((target.candidate_sha, *target.parents()))
        commit = self._git_local(checkout, "rev-list", "--parents", "-n", "1", target.candidate_sha).strip()
        tree = self._git_local(checkout, "rev-parse", "--verify", f"{target.candidate_sha}^{{tree}}").strip()
        _require(commit == expected and tree == target.candidate_tree,
                 "Local candidate commit, tree or parent did not match")
        workflows = self._git_local(checkout, "diff-tree", "--no-commit-id", "--name-only", "-r",
                                    target.base_sha, target.candidate_sha, "--",
                                    ".github/workflows", ".github/actions")
        _require(not workflows, "Candidate changes GitHub workflow or local action definitions")
        for binding in self.policy.checks:
            if binding.workflow_id is not None:
                revision = f"{target.base_sha}:{binding.workflow_path}"
                blob = self._git_local(checkout, "rev-parse", "--verify", revision).strip()
                _require(blob == binding.workflow_blob_sha,
                         "Current base does not contain the reviewed engineering workflow")

        # Separate the authenticated push from the candidate checkout's Git configuration.
        # The fresh bare repository has no remote, hooks, aliases or credential helpers.
        with tempfile.TemporaryDirectory(prefix="uif-push-") as directory:
            staging = Path(directory)
            self._git_local(staging, "-c", "init.templateDir=", "init", "--bare", "--quiet")
            self._git_local(staging, "-c", "protocol.file.allow=always", "fetch", "--quiet", "--no-tags",
                            "--no-recurse-submodules", "--no-write-fetch-head", "--",
                            checkout.as_uri(), target.candidate_sha)
            if target.previous_sha is not None:
                staged = self._git_local(staging, "rev-list", "--parents", "-n", "1", target.candidate_sha).strip()
                _require(staged == expected, "Staged branch revision does not fast-forward the original candidate")
            _require(self._base_tip() == target.base_sha, "Integration base changed during branch preparation")
            ref = f"refs/heads/{target.branch}"
            expected_tip = target.previous_sha or ""
            helper = _APP_GIT_HELPER if self._app_auth else f"!{shlex.quote(self._gh)} auth git-credential"
            self._run([
                self._git, "-C", directory, "-c", f"core.hooksPath={os.devnull}",
                "-c", "credential.helper=", "-c", f"credential.helper={helper}",
                "-c", "http.followRedirects=false", "-c", "protocol.allow=never",
                "-c", "protocol.https.allow=always", "push", "--no-verify", "--no-follow-tags",
                "--recurse-submodules=no", f"--force-with-lease={ref}:{expected_tip}", "--",
                f"https://github.com/{target.repository}.git", f"{target.candidate_sha}:{ref}",
            ], action="GitHub branch push", authenticated=True, remote_mutation=True, before_submit=before_submit)

    @staticmethod
    def _marker(target: Publication) -> str:
        return f"{_MARKER} {target.operation_id} -->"

    def _pull(self, target: Publication, raw: dict) -> PullRequest:
        number = raw.get("number")
        _require(_positive_int(number), "GitHub pull request number is missing")
        url = f"https://github.com/{target.repository}/pull/{number}"
        _require(raw.get("html_url") == url, "Pull request destination URL changed")
        for side, branch in (("head", target.branch), ("base", target.base_branch)):
            ref = _object(raw.get(side))
            _require(ref.get("ref") == branch and self._same_repo(ref.get("repo")),
                     "Pull request head or base repository/branch changed")
        _require(_object(raw.get("head")).get("sha") == target.candidate_sha,
                 "Pull request candidate changed")
        author = _object(raw.get("user"))
        body = raw.get("body")
        _require(author.get("login") == self.policy.actor and isinstance(body, str)
                 and (not self._app_auth or author.get("type") == "Bot")
                 and [line for line in body.splitlines() if line.startswith(_MARKER)] == [self._marker(target)],
                 "Pull request does not match the original publication intent and owner")
        merged = raw.get("merged")
        _require(type(merged) is bool, "GitHub pull request merge state is missing")
        if merged:
            _require(raw.get("state") == "closed" and bool(raw.get("merged_at")),
                     "GitHub pull request merge state is inconsistent")
        else:
            _require(raw.get("state") == "open" and raw.get("draft") is False,
                     "Original pull request was closed without merging or is a draft")
        return PullRequest(number, url, merged)

    def _find_pr(self, target: Publication) -> tuple[PullRequest, dict] | None:
        owner = target.repository.split("/", 1)[0]
        params = urlencode({"state": "all", "head": f"{owner}:{target.branch}", "per_page": 100})
        rows = self._pages(f"{self._repo_path}/pulls?{params}")
        _require(len(rows) <= 1, "Multiple pull requests use the publication feature branch")
        if not rows:
            return None
        number = rows[0].get("number")
        _require(_positive_int(number), "GitHub pull request number is missing")
        raw = _object(self._api(f"{self._repo_path}/pulls/{number}"))
        pr = self._pull(target, raw)
        _require(pr.number == number, "GitHub returned a different pull request")
        return pr, raw

    def lookup_pr(self, target: Publication) -> PullRequest | None:
        self._target(target)
        self._repository()
        observed = self._find_pr(target)
        return observed[0] if observed else None

    def create_pr(self, target: Publication, title: str, body: str, *, before_submit: Callable[[], None]) -> None:
        _require(callable(before_submit), "GitHub pull request creation requires a final authority guard")
        self._target(target)
        self._repository(write=True)
        _require(isinstance(title, str) and bool(title.strip()) and isinstance(body, str)
                 and _MARKER not in body, "Invalid publication pull request title or description")
        _require(self._base_tip() == target.base_sha, "Integration base changed before pull request creation")
        _require(self._branch(target) == target.candidate_sha, "Candidate feature branch is unavailable")
        self._commit(target.candidate_sha, target.candidate_tree, target.parents())
        for binding in self.policy.checks:
            if binding.workflow_id is not None:
                self._workflow_blobs(binding, (target.base_sha, target.candidate_sha))
        _require(self._find_pr(target) is None, "Pull request already exists; reconcile the original creation")
        self._api(f"{self._repo_path}/pulls", method="POST", payload={
            "title": title, "body": f"{body.rstrip()}\n\n{self._marker(target)}",
            "head": target.branch, "base": target.base_branch, "draft": False,
        }, before_submit=before_submit)

    def _original_pr(self, target: Publication, pr_number: int) -> tuple[PullRequest, dict]:
        _require(_positive_int(pr_number), "Invalid original pull request number")
        item = self._find_pr(target)
        _require(item is not None and item[0].number == pr_number,
                 "Original pull request is missing or replaced")
        return item

    def pr_base(self, target: Publication, number: int) -> str:
        """Read the original open PR's base snapshot for this exact revised head."""
        self._target(target)
        _require(target.previous_sha is not None, "Expected a revised publication")
        self._repository()
        pr, raw = self._original_pr(target, number)
        _require(not pr.merged, "Original pull request is already merged")
        return _sha(_object(raw.get("base")).get("sha"))

    def refresh_base(self, target: Publication, number: int, history: list[Publication], *,
                     before_submit: Callable[[], None], before_transport: Callable[[], None]) -> None:
        """Reassert only the enrolled branch after a verified same-PR rebuild."""
        self._target(target)
        _require(history and callable(before_submit) and callable(before_transport),
                 "Missing revision or submission guard")
        successor = target
        for previous in reversed(history):
            self._target(previous)
            _require(previous.operation_id == target.operation_id and previous.branch == target.branch
                     and previous.candidate_sha == successor.previous_sha
                     and previous.base_sha != successor.base_sha, "Original revision binding changed")
            successor = previous
        self._repository(write=True)
        self._commit(target.candidate_sha, target.candidate_tree, target.parents())
        pr, raw = self._original_pr(target, number)
        snapshot = _sha(_object(raw.get("base")).get("sha"))
        _require(not pr.merged and snapshot != target.base_sha
                 and snapshot in {item.base_sha for item in history},
                 "Unrecognized pull request base snapshot")
        self._conversations(target, pr, None)
        self._rules()
        test_merge = _sha(raw.get("merge_commit_sha"))
        self._commit(test_merge, target.candidate_tree, [target.base_sha, target.candidate_sha])

        def guard() -> None:
            before_submit()
            _require(self._base_tip() == target.base_sha and self._branch(target) == target.candidate_sha,
                     "Publication changed before base refresh")
            latest = _object(self._api(f"{self._repo_path}/pulls/{number}"))
            _require(self._pull(target, latest) == pr and latest.get("merge_commit_sha") == test_merge
                     and _object(latest.get("base")).get("sha") == snapshot,
                     "Pull request changed before refresh")
            before_transport()


        self._api(f"{self._repo_path}/pulls/{number}", method="PATCH",
                  payload={"base": target.base_branch}, before_submit=guard)

    def check_revision(self, original: Publication, number: int | None) -> None:
        self._target(original)
        self._repository(write=True)
        _require(self._branch(original) == original.candidate_sha,
                 "Original feature branch is unavailable for revision")
        self._commit(original.candidate_sha, original.candidate_tree, original.parents())
        if number is None:
            _require(self._find_pr(original) is None, "Original branch already has a pull request")
            return
        pr, _ = self._original_pr(original, number)
        _require(not pr.merged, "Original pull request has already merged")
        self._conversations(original, pr, None)
        latest = _object(self._api(f"{self._repo_path}/pulls/{number}"))
        _require(self._pull(original, latest) == pr,
                 "Original pull request changed while checking revision authority")

    def _rules(self) -> list[int]:
        branch = quote(self.policy.base_branch, safe="")
        rows = self._pages(f"{self._repo_path}/rules/branches/{branch}?per_page=100")
        types = {row.get("type") for row in rows}
        project = self.policy.project_rules_sha256
        supported = {"deletion", "non_fast_forward", "pull_request", "required_status_checks"}
        if project is not None:
            supported.add("code_scanning")
        _require(types == supported,
                 "Effective branch rules differ from the supported protected merge policy")
        if project is not None:
            _require(project_rules_digest(rows) == project, "Effective project protection moved")
            scanning = [row.get("parameters") for row in rows if row["type"] == "code_scanning"]
            _require(scanning == [{"code_scanning_tools": [{
                "tool": "CodeQL", "alerts_threshold": "all", "security_alerts_threshold": "all",
            }]}], "Project protection requires the strict CodeQL branch rule")
        rulesets: dict[int, list[dict]] = {}
        required_checks: set[tuple[str, int]] = set()
        for row in rows:
            ruleset_id = row.get("ruleset_id")
            _require(_positive_int(ruleset_id) and row.get("ruleset_source_type") == "Repository"
                     and row.get("ruleset_source") == self.policy.repository,
                     "An effective rule has an unverified source")
            rulesets.setdefault(ruleset_id, []).append(row)
            if row["type"] == "pull_request":
                parameters = _object(row.get("parameters"))
                methods = parameters.get("allowed_merge_methods")
                merge_allowed = methods == ["merge"]
                if project is not None:
                    merge_allowed = (isinstance(methods, list) and "merge" in methods
                                     and all(method in ("merge", "squash", "rebase") for method in methods)
                                     and len(set(methods)) == len(methods)
                                     and parameters.get("dismiss_stale_reviews_on_push") is True)
                _require(type(parameters.get("required_approving_review_count")) is int
                         and parameters["required_approving_review_count"] == 0
                         and parameters.get("required_review_thread_resolution") is True
                         and parameters.get("require_code_owner_review") is False
                         and parameters.get("require_last_push_approval") is False
                         and parameters.get("require_extra_approval_for_unattributed_changes", False) is False
                         and parameters.get("required_reviewers", []) == []
                         and merge_allowed,
                         "Pull request protection differs from the enrolled review and merge policy")
            if row["type"] == "required_status_checks":
                parameters = _object(row.get("parameters"))
                _require(parameters.get("strict_required_status_checks_policy") is True
                         and parameters.get("do_not_enforce_on_create") is False,
                         "GitHub must strictly enforce the current base and required checks")
                for check in _objects(parameters.get("required_status_checks")):
                    context, app_id = check.get("context"), check.get("integration_id")
                    _require(isinstance(context, str) and _positive_int(app_id),
                             "A required status check has no trusted GitHub App binding")
                    required_checks.add((context, app_id))
        _require(required_checks == {(check.context, check.app_id) for check in self.policy.checks},
                 "GitHub's required checks do not match the trusted check bindings")

        witnesses = {row.ruleset_id: row for row in self.policy.ruleset_witnesses}
        _require(witnesses.keys() <= rulesets.keys(), "A witnessed ruleset no longer applies to the destination")
        for ruleset_id, applied in rulesets.items():
            detail = _object(self._api(f"{self._repo_path}/rulesets/{ruleset_id}?includes_parents=false"))
            _require(detail.get("id") == ruleset_id and detail.get("source_type") == "Repository"
                     and detail.get("source") == self.policy.repository and detail.get("target") == "branch"
                     and detail.get("enforcement") == "active"
                     and detail.get("current_user_can_bypass") == "never",
                     "An effective ruleset has bypass privileges or cannot be verified")
            witness = witnesses.get(ruleset_id)
            if witness is not None:
                _require(detail.get("updated_at") == witness.updated_at,
                         "An effective ruleset changed since its admin witness")
            if "bypass_actors" in detail:
                _require(detail["bypass_actors"] == [], "An effective ruleset allows bypass actors")
            else:
                _require(self._app_auth and witness is not None,
                         "An effective ruleset has no verified empty bypass list")
            declared = _objects(detail.get("rules"))
            effective = [
                {key: value for key, value in row.items() if not key.startswith("ruleset_")}
                for row in applied
            ]
            if project is None:
                _require(all(rule in declared for rule in effective),
                         "An effective rule changed during verification")
            else:
                _require(project_rules_digest(declared) == project_rules_digest(effective),
                         "Project ruleset detail differs from its exact effective rules")
        return sorted(rulesets)

    def _conversations(self, target: Publication, pr: PullRequest, base_sha: str | None) -> None:
        owner, name = target.repository.split("/", 1)
        variables = {"owner": owner, "name": name, "number": pr.number, "cursor": None,
                     "userAuth": not self._app_auth}
        observed_cursors = set()
        while True:
            response = _object(self._api("graphql", method="POST", payload={
                "query": _REVIEW_QUERY, "variables": variables,
            }))
            if response.get("errors"):
                raise PublicationUnavailable("GitHub could not verify pull request conversations")
            data = _object(response.get("data"))
            repo = _object(data.get("repository"))
            _require(repo.get("nameWithOwner") == self.policy.repository,
                     "GitHub conversation readback points to a different repository")
            if not self._app_auth:
                _require(_object(data.get("viewer")).get("login") == self.policy.actor
                         and repo.get("viewerPermission") in {"ADMIN", "MAINTAIN", "WRITE"},
                         "Authenticated viewer lacks verified GitHub publication permission")
            pull = _object(repo.get("pullRequest"))
            _require(pull.get("number") == pr.number and pull.get("url") == pr.url
                     and pull.get("headRefName") == target.branch and pull.get("baseRefName") == target.base_branch
                     and pull.get("headRefOid") == target.candidate_sha
                     and (base_sha is None or pull.get("baseRefOid") == base_sha) and pull.get("state") == "OPEN"
                     and pull.get("isDraft") is False,
                     "Pull request source or state changed while inspecting conversations")
            _require("reviewDecision" in pull and pull["reviewDecision"] in {None, "APPROVED", "REVIEW_REQUIRED"},
                     "GitHub review findings require attention")
            connection = _object(pull.get("reviewThreads"))
            _require(all(thread.get("isResolved") is True for thread in _objects(connection.get("nodes"))),
                     "Pull request has unresolved review threads")
            page = _object(connection.get("pageInfo"))
            if page.get("hasNextPage") is False:
                break
            cursor = page.get("endCursor")
            if page.get("hasNextPage") is not True or not isinstance(cursor, str) or not cursor or cursor in observed_cursors:
                raise PublicationUnavailable("GitHub review thread pagination could not be verified")
            observed_cursors.add(cursor)
            variables["cursor"] = cursor

        # An optional GitHub review can request changes without moving the aggregate decision.
        reviews = self._pages(f"{self._repo_path}/pulls/{pr.number}/reviews?per_page=100")
        latest: dict[str, str] = {}
        for review in reviews:
            state = review.get("state")
            _require(state in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED", "COMMENTED", "PENDING"},
                     "GitHub returned an unknown review state")
            if state in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
                login = _object(review.get("user")).get("login")
                _require(isinstance(login, str) and bool(login), "GitHub review attribution is missing")
                latest[login.casefold()] = state
        _require("CHANGES_REQUESTED" not in latest.values(), "Pull request has outstanding requested changes")

    def verify_project_workflows(self, revision: str) -> None:
        """Verify the registered producers before committing an additional route."""
        checked = set()
        for binding in self.policy.checks:
            pin = binding.workflow_id, binding.workflow_path, binding.workflow_blob_sha
            if binding.workflow_id is None or pin in checked:
                continue
            workflow = _object(self._api(f"{self._repo_path}/actions/workflows/{binding.workflow_id}"))
            _require(workflow.get("id") == binding.workflow_id
                     and workflow.get("path") == binding.workflow_path
                     and workflow.get("state") == "active",
                     "The approved project workflow is unavailable or changed")
            self._workflow_blobs(binding, (_sha(revision),))
            checked.add(pin)

    def _workflow_blobs(self, binding: TrustedCheck, revisions: tuple[str, ...]) -> None:
        path = quote(binding.workflow_path, safe="/")
        for sha in revisions:
            content = _object(self._api(f"{self._repo_path}/contents/{path}?ref={sha}"))
            _require(content.get("path") == binding.workflow_path and content.get("type") == "file"
                     and content.get("sha") == binding.workflow_blob_sha,
                     "Engineering workflow does not match the independently reviewed Git blob")

    def _workflow_association(self, observed: dict, target: Publication, pr_number: int) -> bool:
        if "pull_requests" not in observed:
            return False
        associations = _objects(observed["pull_requests"])
        if not associations:
            return False
        _require(len(associations) == 1, "Engineering check has ambiguous pull request associations")
        association = associations[0]
        repo_url = f"https://api.github.com/{self._repo_path}"
        pull_url = f"{repo_url}/pulls/{pr_number}"
        _require(association.get("number") == pr_number
                 and association.get("url", pull_url) == pull_url,
                 "Engineering check is associated with a different pull request")
        owner, name = target.repository.split("/", 1)
        for side, ref, sha in (("head", target.branch, target.candidate_sha),
                               ("base", target.base_branch, target.base_sha)):
            row = _object(association.get(side))
            repo = _object(row.get("repo"))
            _require(row.get("ref") == ref and row.get("sha") == sha
                     and repo.get("id") == self.policy.repository_id
                     and repo.get("name", name) == name and repo.get("full_name", target.repository) == target.repository
                     and repo.get("url", repo_url) == repo_url,
                     "Engineering check pull request head or base provenance differs")
            if "owner" in repo:
                _require(_object(repo["owner"]).get("login") == owner,
                         "Engineering check pull request repository owner differs")
        return True

    def _workflow(self, target: Publication, pr_number: int, test_merge: str,
                  binding: TrustedCheck, check: dict) -> tuple[str, int]:
        revisions = (target.base_sha, target.candidate_sha)
        if self.policy.project_rules_sha256 is not None:
            revisions += (test_merge,)
        self._workflow_blobs(binding, revisions)
        suite_id = _object(check.get("check_suite")).get("id")
        _require(_positive_int(suite_id), "Engineering check has no GitHub Actions suite identity")
        runs = self._pages(f"{self._repo_path}/actions/runs?check_suite_id={suite_id}&per_page=100",
                           "workflow_runs")
        if not runs:
            raise PublicationPending("Engineering workflow run is not available yet")
        _require(len(runs) == 1, "Engineering check does not have a unique GitHub Actions workflow run")
        run = runs[0]
        run_id = run.get("id")
        paths = (binding.workflow_path, f"{binding.workflow_path}@refs/pull/{pr_number}/merge")
        event = run.get("event")
        paired_push = (self.policy.project_rules_sha256 is not None and event == "push"
                       and check["head_sha"] == run.get("head_sha") == target.candidate_sha
                       and run.get("path") == binding.workflow_path)
        _require(_positive_int(run_id) and run.get("workflow_id") == binding.workflow_id
                 and run.get("check_suite_id") == suite_id and (event == "pull_request" or paired_push)
                 and run.get("head_branch") == target.branch
                 and run.get("head_sha") in (target.candidate_sha, test_merge)
                 and run.get("path") in paths
                 and self._same_repo(run.get("repository")) and self._same_repo(run.get("head_repository")),
                 "Engineering check did not come from the trusted pull request workflow")
        run_matches = self._workflow_association(run, target, pr_number)
        check_matches = self._workflow_association(check, target, pr_number)
        tested_merge = test_merge in (run.get("head_sha"), check.get("head_sha"))
        if not (paired_push or run_matches or check_matches or tested_merge):
            suite = _object(self._api(f"{self._repo_path}/check-suites/{suite_id}"))
            _require(suite.get("id") == suite_id and _object(suite.get("app")).get("id") == binding.app_id
                     and suite.get("head_branch") == target.branch
                     and suite.get("head_sha") in (target.candidate_sha, test_merge)
                     and self._same_repo(suite.get("repository")),
                     "Engineering check suite does not match the trusted workflow source")
            suite_matches = self._workflow_association(suite, target, pr_number)
            if not suite_matches and suite.get("head_sha") != test_merge:
                raise PublicationPending("GitHub has not corroborated the engineering run's pull request and base")
        if run.get("status") in {"queued", "in_progress", "pending", "requested", "waiting"}:
            raise PublicationPending("Engineering workflow run is in progress")
        _require(run.get("status") == "completed" and run.get("conclusion") == "success",
                 "Engineering workflow run did not succeed")
        return event, run_id

    def _checks(self, target: Publication, pr_number: int, test_merge: str) -> list[dict]:
        observations = []
        for sha in dict.fromkeys((test_merge, target.candidate_sha)):
            root = f"{self._repo_path}/commits/{sha}"
            checks = self._pages(f"{root}/check-runs?filter=latest&per_page=100", "check_runs")
            legacy = self._pages(f"{root}/statuses?per_page=100")
            _require(not ({binding.context.casefold() for binding in self.policy.checks}
                          & {str(status.get("context", "")).casefold() for status in legacy}),
                     "A legacy commit status conflicts with a trusted check run")
            observations.append((sha, checks))

        evidence = []
        for binding in self.policy.checks:
            matching = [(sha, check) for sha, checks in observations for check in checks
                        if str(check.get("name", "")).casefold() == binding.context.casefold()]
            if not matching:
                raise PublicationPending(f"Required GitHub check is missing: {binding.context}")
            for sha, check in matching:
                self._workflow_association(check, target, pr_number)
                app = check.get("app")
                _require(check.get("name") == binding.context and check.get("head_sha") == sha
                         and isinstance(app, dict) and app.get("id") == binding.app_id
                         and _positive_int(check.get("id")),
                         f"Untrusted source for GitHub check: {binding.context}")
            selected_sha = matching[0][0]
            # A project workflow can run on push and pull_request for the
            # same head, with the latter reported on the test merge or head.
            # Verify both successes. Only the corroborated PR can qualify.
            paired = self.policy.project_rules_sha256 is not None
            selected = [check for sha, check in matching if paired or sha == selected_sha]
            _require(len(selected) == 1 or (paired and len(selected) == 2
                     and selected[0]["id"] != selected[1]["id"]),
                     f"Ambiguous GitHub check: {binding.context}")
            runs = {}
            for check in selected:
                if check.get("status") in {"queued", "in_progress", "pending", "requested", "waiting"}:
                    raise PublicationPending(f"Required GitHub check is in progress: {binding.context}")
                _require(check.get("status") == "completed" and check.get("conclusion") == "success",
                         f"Required GitHub check did not succeed: {binding.context}")
                if binding.workflow_id is not None:
                    event, run = self._workflow(target, pr_number, test_merge, binding, check)
                    _require(event not in runs and all(prior != run for _, prior in runs.values()),
                             f"Ambiguous GitHub workflow: {binding.context}")
                    runs[event] = check, run
            if runs:
                if "pull_request" not in runs:
                    raise PublicationPending(f"Pull request check is missing: {binding.context}")
                check, run = runs["pull_request"]
            observed = {"context": binding.context, "app_id": binding.app_id, "check_id": check["id"],
                        "sha": check["head_sha"], "conclusion": "success"}
            if runs:
                observed["workflow_run_id"] = run
            if "push" in runs:
                push, run_id = runs["push"]
                observed["push"] = {"check_id": push["id"], "workflow_run_id": run_id,
                                    "sha": push["head_sha"]}
            evidence.append(observed)
        return evidence

    def _confirm_merge_target(self, target: Publication, pr_number: int, test_merge: str) -> None:
        _require(self._base_tip() == target.base_sha, "Integration base changed during merge verification")
        latest = _object(self._api(f"{self._repo_path}/pulls/{pr_number}"))
        pr = self._pull(target, latest)
        _require(pr.number == pr_number and not pr.merged and latest.get("merge_commit_sha") == test_merge
                 and _object(latest.get("base")).get("sha") == target.base_sha,
                 "Pull request candidate, test merge or integration base changed during verification")
        if latest.get("mergeable_state") in {"unknown", "blocked"}:
            raise PublicationPending("GitHub has not opened the protected merge gate")
        _require(latest.get("mergeable") is True and latest.get("mergeable_state") == "clean",
                 "GitHub did not report a clean protected merge")

    def preflight(self, target: Publication, pr_number: int, review: ReviewEvidence) -> dict:
        self._target(target)
        _require(review.candidate_sha == target.candidate_sha and review.base_sha == target.base_sha
                 and isinstance(review.reviewer, str) and bool(review.reviewer.strip())
                 and isinstance(review.open_findings, (tuple, list)) and not review.open_findings,
                 "Exact-base candidate review is missing or has outstanding findings")
        self._repository(write=True)
        _require(self._base_tip() == target.base_sha, "Integration base changed before merge")
        _require(self._branch(target) == target.candidate_sha, "Feature branch disappeared before merge")
        self._commit(target.candidate_sha, target.candidate_tree, target.parents())
        pr, raw = self._original_pr(target, pr_number)
        _require(not pr.merged and _object(raw.get("base")).get("sha") == target.base_sha,
                 "Original pull request was merged or its integration base changed")
        rulesets = self._rules()
        if raw.get("mergeable") is None:
            raise PublicationPending("GitHub is still calculating the exact pull request merge")
        _require(raw.get("mergeable") is True, "GitHub found conflicts in the exact pull request")
        test_merge = _sha(raw.get("merge_commit_sha"))
        self._commit(test_merge, target.candidate_tree, [target.base_sha, target.candidate_sha])
        checks = self._checks(target, pr.number, test_merge)
        self._conversations(target, pr, target.base_sha)
        _require(self._rules() == rulesets, "Effective rulesets changed during verification")
        self._confirm_merge_target(target, pr.number, test_merge)
        return {"number": pr.number, "url": pr.url, "candidate_sha": target.candidate_sha,
                "base_sha": target.base_sha, "test_merge_sha": test_merge, "ruleset_ids": rulesets,
                "checks": checks, "reviewer": review.reviewer}

    def merge_pr(self, target: Publication, pr_number: int, review: ReviewEvidence, *,
                 before_submit: Callable[[], None], on_verified: Callable[[dict], None] | None = None,
                 before_transport: Callable[[], None] | None = None) -> None:
        """Verify remote authority before the final GitHub read and mark submission locally after it."""
        _require(callable(before_submit), "GitHub merge requires a final authority guard")
        _require(on_verified is None or callable(on_verified), "GitHub merge evidence sink must be callable")
        evidence = self.preflight(target, pr_number, review)
        test_merge = evidence["test_merge_sha"]

        def confirm_before_submit() -> None:
            if on_verified is not None:
                on_verified(evidence)
            before_submit()
            if self.policy.project_rules_sha256 is not None:
                _require(self._rules() == evidence["ruleset_ids"],
                         "Effective project rules changed before merge submission")
            self._confirm_merge_target(target, pr_number, test_merge)
            if before_transport is not None:
                # Only local interruption checks and the durable marker belong here.
                before_transport()

        # GitHub's merge API compares only the head atomically. The final read
        # narrows the PR retargeting window; GitHub's strict branch rules and
        # the independently verified merge readback provide separate controls.
        result = self._api(f"{self._repo_path}/pulls/{pr_number}/merge", method="PUT", payload={
            "sha": target.candidate_sha, "merge_method": "merge",
        }, before_submit=confirm_before_submit)
        if not isinstance(result, dict) or result.get("merged") is not True:
            raise PublicationUncertain("GitHub merge mutation requires original pull request readback")

    def lookup_merge(self, target: Publication, pr_number: int) -> MergeReceipt | None:
        self._target(target)
        self._repository()
        pr, raw = self._original_pr(target, pr_number)
        if not pr.merged:
            return None
        merged_by = _object(raw.get("merged_by"))
        _require(merged_by.get("login") == self.policy.actor
                 and (not self._app_auth or merged_by.get("type") == "Bot"),
                 "Original pull request was merged by another actor")
        merge_sha = _sha(raw.get("merge_commit_sha"))
        self._commit(merge_sha, target.candidate_tree, [target.base_sha, target.candidate_sha])
        tip = self._base_tip()
        if tip != merge_sha:
            comparison = _object(self._api(f"{self._repo_path}/compare/{merge_sha}...{tip}?per_page=1"))
            _require(comparison.get("status") == "ahead" and comparison.get("behind_by") == 0
                     and _object(comparison.get("base_commit")).get("sha") == merge_sha
                     and _object(comparison.get("merge_base_commit")).get("sha") == merge_sha,
                     "Verified merge is missing from the protected destination branch")
        return MergeReceipt(pr.number, pr.url, merge_sha, target.candidate_tree, tip)
