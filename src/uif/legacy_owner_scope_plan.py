"""Pure proposals for the existing owner workflow. Never dispatch or write.

The authenticated caller supplies Enrollment, Grant and Custody independently
of issue text and model output. Re-read all three before applying a proposal.
Only the native parser can attest an existing scope or qualify amended text.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import re

from uif.linear_scope import native_scope_sha256


class Disposition(Enum):
    NATIVE = "already-native"
    AMEND = "additive-scope"
    REPORT = "report-only-child"
    RETAIN = "original-recovery"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True)
class Enrollment:
    owner: str
    project: str
    repository: str  # canonical owner/name
    route: str
    roots: tuple[str, ...]
    public: bool
    single_repository: bool
    files: tuple[str, ...] = ()
    team: str = ""
    team_key: str = ""
    public_repository: str = ""
    worker_roots: tuple[str, ...] = ()
    worker_files: tuple[str, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    issue_id: str
    scope_digest: str
    author: str
    assignee: str | None
    dependencies: tuple[str, ...]
    revision: str  # owner workflow snapshot including relations


@dataclass(frozen=True)
class Grant:
    enrollment: Enrollment
    snapshot: Snapshot
    mode: str  # native, implementation, report-only
    public_only: bool
    explicit_repository: bool
    paths: tuple[str, ...] = ()
    new_files: tuple[str, ...] = ()
    source_commit: str = ""
    inquiry: str = ""  # affirmative, separable public question only


@dataclass(frozen=True)
class NativeAuthority:
    """Only from current authenticated parser readback, never issue or model data."""
    owner_id: str
    issue_id: str
    team_id: str
    project_id: str
    repository: str
    public: bool
    ordinary_source: bool
    description_sha256: str
    paths: tuple[str, ...] = ()
    roots: tuple[str, ...] = ()
    evidence_only: bool = False


@dataclass(frozen=True)
class PublicSource:
    repository: str
    commit: str
    files: frozenset[str]
    parents: frozenset[str]
    absent: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Custody:
    snapshot: Snapshot
    effect: str
    recovery_path: str | None = None
    dependencies_clear: bool = False
    duplicates_clear: bool = False


@dataclass(frozen=True)
class Plan:
    disposition: Disposition
    detail: str
    original: Snapshot
    title: str
    description: str | None = None
    new_digest: str | None = None
    marker: str | None = None
    child_identity: str | None = None
    child_title: str | None = None
    recovery_path: str | None = None
    paths: tuple[str, ...] = ()


_PART = r"[A-Za-z0-9_-]+(?:[.][A-Za-z0-9_-]+)*"
_DENIED = {
    "agents.md", "claude.md", "gemini.md", "workflow.md", "opencode.json",
    "opencode.jsonc", "package.json", "package-lock.json", "netlify.toml",
    "wrangler.toml", "wrangler.jsonc", "id_rsa", "id_ed25519", "config",
    "deployment", "deploy", "generated", "dist", "build", "node_modules",
    "infra", "infrastructure", "private", "operations", "terraform",
}
_SENSITIVE = re.compile(r"(?:^|[._-])(?:secrets?|credentials?|tokens?|passwords?|"
                        r"pem|key|p12|pfx|env|kubeconfig)(?:[._-]|$)")


def _safe(path: str) -> bool:
    return (isinstance(path, str) and len(path) <= 512
            and bool(re.fullmatch(rf"{_PART}(?:/{_PART})*", path))
            and all(p not in _DENIED and not _SENSITIVE.search(p)
                    for p in path.lower().split("/")))


def is_canonical_public_path(path: str) -> bool:
    return _safe(path) and ("." in path.rsplit("/", 1)[-1] or path.rsplit("/", 1)[-1] == "Makefile")


def _exact_paths(value) -> bool:
    return (isinstance(value, tuple) and all(isinstance(v, str) for v in value)
            and len(value) == len(set(value))
            and all(is_canonical_public_path(path) for path in value))


def _roots(value) -> bool:
    return (isinstance(value, tuple) and all(isinstance(v, str) for v in value)
            and len(value) == len(set(value))
            and all(isinstance(root, str) and _safe(root) for root in value))


def _source_evidence(source: PublicSource) -> bool:
    return (isinstance(source.files, frozenset)
            and isinstance(source.parents, frozenset)
            and isinstance(source.absent, frozenset)
            and all(is_canonical_public_path(path) for path in source.files | source.absent)
            and all(isinstance(path, str) and _safe(path) for path in source.parents))


def plan_legacy_owner_authority(*, enrollment: Enrollment, issue: dict,
                                current: Snapshot, grant: Grant | None,
                                source: PublicSource | None, custody: Custody,
                                native: NativeAuthority | None = None) -> Plan:
    """Return an inert proposal bound to the original and observed revision."""
    def result(kind, reason, **values):
        return Plan(kind, reason, current, issue.get("title", ""), **values)

    def missing(reason):
        return result(Disposition.UNRESOLVED, reason)

    if not current.issue_id or current.issue_id != issue.get("id") or custody.snapshot != current:
        return missing("original custody identity or snapshot differs")
    if custody.effect != "clear" or custody.recovery_path is not None:
        if custody.effect in ("unknown", "retained") and custody.recovery_path:
            return result(Disposition.RETAIN, "reconcile original only",
                          recovery_path=custody.recovery_path)
        return missing("exact original recovery evidence required")
    if grant is None or grant.snapshot != current or grant.enrollment != enrollment:
        return missing("current authenticated owner grant required")
    if (not current.revision or not enrollment.owner or not enrollment.project
            or not enrollment.team or issue.get("team") != enrollment.team
            or not enrollment.route or current.author != enrollment.owner
            or issue.get("project") != enrollment.project
            or issue.get("author") != current.author or "assignee" not in issue
            or issue["assignee"] != current.assignee
            or issue.get("dependencies") != current.dependencies
            or not isinstance(issue.get("identifier"), str)
            or not isinstance(enrollment.team_key, str)
            or not re.fullmatch(r"[A-Z][A-Z0-9]*", enrollment.team_key)
            or not re.fullmatch(rf"{enrollment.team_key}-[1-9][0-9]*", issue["identifier"])):
        return missing("current issue ownership or dependencies differ")
    try:
        if native_scope_sha256(issue) != current.scope_digest:
            return missing("stale issue scope")
    except ValueError:
        return missing("invalid native scope")
    repo = enrollment.repository
    if (enrollment.public is not True or grant.public_only is not True
            or not isinstance(repo, str) or not re.fullmatch(rf"{_PART}/{_PART}", repo)
            or not _roots(enrollment.roots) or not _exact_paths(enrollment.files)
            or not _exact_paths(grant.paths) or not _exact_paths(grant.new_files)
            or enrollment.public_repository != repo
            or not _roots(enrollment.worker_roots) or not _exact_paths(enrollment.worker_files)
            or (enrollment.single_repository is not True and grant.explicit_repository is not True)):
        return missing("unambiguous public repository and objective required")
    if native is not None or grant.mode == "native":
        # Historical regression ancestry, uniqueness and unchanged preimages
        # are checked by the native parser before it issues this record.
        digest = sha256((issue["description"] or "").encode("utf-8")).hexdigest()
        if (not isinstance(native, NativeAuthority) or not enrollment.team
                or native.owner_id != current.author or native.issue_id != current.issue_id
                or native.team_id != enrollment.team or issue.get("team") != enrollment.team
                or native.project_id != enrollment.project
                or native.repository != f"https://github.com/{repo}.git"
                or native.public is not True or native.ordinary_source is not True
                or native.evidence_only is not False or native.description_sha256 != digest
                or not (native.paths or native.roots)
                or not _exact_paths(native.paths) or not _roots(native.roots)
                or not set(native.roots).issubset(enrollment.roots)
                or any(path not in enrollment.files and not any(
                    path.startswith(root + "/") for root in enrollment.roots)
                    for path in native.paths)):
            return missing("current native parser record required")
        return result(Disposition.NATIVE, "already native-authorized")
    if custody.dependencies_clear is not True or custody.duplicates_clear is not True:
        return missing("dependency or duplicate check outstanding")
    marker = "uif-legacy-authority-plan-v1-" + sha256(current.issue_id.encode()).hexdigest()
    old = issue["description"] or ""
    if marker in old:
        return missing("existing owner proposal marker")
    if grant.mode == "report-only":
        if (grant.paths or grant.new_files or not isinstance(grant.inquiry, str)
                or not grant.inquiry.strip()
                or len(grant.inquiry.splitlines()) != 1
                or re.search(r"(?i)(requested tracked files|delivery mode|repository)\s*:", grant.inquiry)):
            return missing("separable zero-edit inquiry required")
        body = (f"Repository: {repo}\nDelivery mode: report-only\n"
                f"Parent: {issue['identifier']} ({current.issue_id})\n"
                f"{grant.inquiry}\n\n{marker}")
        return result(Disposition.REPORT, "separate child only, leave parent open",
                      description=body, marker=marker,
                      child_identity=f"public-report/{current.issue_id}",
                      child_title=f"Public inquiry for {issue['identifier']}")
    if (grant.mode != "implementation" or grant.inquiry or not grant.paths
            or not isinstance(source, PublicSource) or source.repository != repo
            or not isinstance(grant.source_commit, str)
            or not re.fullmatch("[0-9a-f]{40}", grant.source_commit)
            or source.commit != grant.source_commit or not _source_evidence(source)):
        return missing("exact public implementation grant and source required")
    repositories = re.findall(r"(?im)^[ \t]*repository[ \t]*:([^\r\n]*)", old)
    if repositories and [line.strip() for line in repositories] != [repo]:
        return missing("existing repository declaration differs")
    if re.search(r"(?im)^\s*(?:delivery mode|requested tracked files)\s*:", old):
        return missing("existing contract requires native reconciliation")
    if not set(grant.new_files).issubset(grant.paths):
        return missing("exact unique file grants required")
    for path in grant.paths:
        # Both worker and route must allow the path. New files require both roots.
        if not any(path.startswith(root + "/") for root in enrollment.worker_roots) and (
                path not in enrollment.worker_files or path in grant.new_files):
            return missing("outside enrolled worker scope")
        rooted = any(path.startswith(root + "/") for root in enrollment.roots)
        if not rooted and (path in grant.new_files or path not in enrollment.files):
            return missing("path outside enrolled scope")
        if path in grant.new_files:
            if (path in source.files or path not in source.absent
                    or path.rsplit("/", 1)[0] not in source.parents):
                return missing("new path requires observed absence and exact parent")
        elif path not in source.files or path in source.absent:
            return missing("tracked file preimage required")
    paths = tuple(sorted(grant.paths))
    prefix = "" if repositories else f"Repository: {repo}\n"
    body = (old + "\n\n" + prefix + "Delivery mode: implementation\n"
            f"Requested tracked files: {', '.join(paths)}\n\n{marker}")
    return result(Disposition.AMEND, "same original description amendment only",
                  description=body, new_digest=native_scope_sha256(dict(issue, description=body)),
                  marker=marker, paths=paths)
