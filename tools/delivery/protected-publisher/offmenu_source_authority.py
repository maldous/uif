"""Source-only OffMenu ordinary owner authority projection for UIF-1656.

This is an integration contract, not a deployed route or independent proof from
untrusted JSON. The caller is the existing protected owner: it must supply the
private native route record, the independently validated original source stage,
and a fresh owner authority obtained by the native existing tracker adapter.
The remote fixed validator can consume this projection only from its dedicated
authenticated owner transport; it never grants admission or merge authority.
"""
import hashlib
import json
import posixpath
import re

OWNER = "ba297b04-d7be-4b25-b9ae-27cecdf3d411"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"
PROJECT = "ce60c1ab-a732-4a71-8471-14c9dc393886"
REPO = "maldous/offmenu"
URL = "https://github.com/" + REPO + ".git"
AUTH = {"owner_id", "issue_id", "team_id", "project_id", "repository", "public",
        "ordinary_source", "description_sha256", "paths"}
# Same accepted public web/source inventory boundary as native OffMenu
# offmenu_owner_prose.go (never infer authority from this pattern alone).
WEB = re.compile(r"(?:(?:apps/web/(?:src|server|assets)|tests/web)/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*(?:\.[A-Za-z0-9_-]+)*\.(?:mjs|js|mts|html|css|json|svg|txt|md|webmanifest)|scripts/(?:mobile|web)-[A-Za-z0-9_-]+\.(?:mjs|js))")
DENIED_PART = {"config", "deployment", "deploy", "secrets", "credentials", "generated", "dist", "build", "node_modules"}
DENIED_FILE = {"agents.md", "claude.md", "gemini.md", "workflow.md", "opencode.json", "opencode.jsonc", "id_rsa", "id_ed25519", "package.json", "package-lock.json", "wrangler.json", "wrangler.jsonc", "netlify.toml", "credentials.json", "secrets.json"}
UUID_PATTERN = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
ISSUE = re.compile(r"UIF-[1-9][0-9]*")


def require(ok):
    if not ok:
        raise ValueError("OffMenu original ordinary source authority differs")


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def hexsha(value, n=40):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{%d}" % n, value))


def ordinary_web_path(path):
    if not isinstance(path, str) or not WEB.fullmatch(path):
        return False
    parts = path.lower().split("/")
    name = parts[-1]
    return (not set(parts) & DENIED_PART and name not in DENIED_FILE
            and ".config." not in name and ".env." not in name)


def paths(value):
    return (type(value) is list and bool(value) and all(ordinary_web_path(p) for p in value)
            and value == sorted(set(value)))


def authority_shape(value, uid):
    require(type(value) is dict and set(value) == AUTH
            and value["owner_id"] == OWNER and value["issue_id"] == uid
            and value["team_id"] == TEAM and value["project_id"] == PROJECT
            and value["repository"] == URL and value["public"] is True
            and value["ordinary_source"] is True and hexsha(value["description_sha256"], 64)
            and paths(value["paths"]))


def project_original(stage, original, fresh, *, continuation_run_id=None):
    """Project existing native owner authority without admitting an issue.

    As in native currentOwnerCoversOriginal, a fresh owner observation may
    cover the original paths; its immutable original owner/description can't
    change. Broader fresh coverage is never used as writable stage scope.
    """
    require(type(stage) is dict and type(original) is dict)
    uid = original.get("issue_id")
    identifier = original.get("identifier")
    branch = original.get("branch_name")
    require(isinstance(uid, str) and UUID_PATTERN.fullmatch(uid)
            and isinstance(identifier, str) and ISSUE.fullmatch(identifier)
            and isinstance(branch, str) and re.fullmatch("feature/" + identifier.lower() + r"-[a-z0-9_-]+", branch))
    route = original.get("route")
    retained = original.get("source_authority")
    authority_shape(retained, uid)
    authority_shape(fresh, uid)
    require({k:v for k,v in retained.items() if k!="paths"} == {k:v for k,v in fresh.items() if k!="paths"}
            and set(retained["paths"]) <= set(fresh["paths"]))
    require(type(route) is dict and route.get("key") == "offmenu"
            and route.get("team_id") == TEAM and route.get("project_id") == PROJECT
            and route.get("source_owner_id") == OWNER and route.get("clone_url") == URL
            and route.get("base_branch") == "develop" and route.get("reviewer_profile") == "offmenu-reviewer"
            and not route.get("source_evidence_only", False) and not route.get("issue_ids", [])
            and not route.get("existing_labels", [])
            and isinstance(route.get("owner_validation_root"),str)
            and posixpath.isabs(route["owner_validation_root"])
            and posixpath.normpath(route["owner_validation_root"])==route["owner_validation_root"]
            and isinstance(route.get("staging_url"),str) and posixpath.isabs(route["staging_url"]))
    # Retain the exact source paths authorized by the existing route, not the
    # path set in the issue's text or in the candidate/model's handoff.
    bounds = route.get("source_paths", [])
    roots = route.get("source_roots", [])
    require(type(bounds) is list and type(roots) is list
            and all(isinstance(x,str) for x in bounds + roots)
            and all(p in bounds or any(p.startswith(r+"/") for r in roots) for p in retained["paths"]))
    launch = original.get("native_launch")
    require(type(launch) is dict and (launch.get("run_id") == stage.get("run_id") if continuation_run_id is None
            else continuation_run_id==stage.get("run_id") and continuation_run_id!=launch.get("run_id"))
            and stage.get("stage") == route["staging_url"]
            and stage.get("identifier") == identifier and stage.get("issue_id") == uid
            and stage.get("route_key") == "offmenu" and stage.get("repository") == REPO
            and stage.get("branch") == branch and hexsha(stage.get("base")) and hexsha(stage.get("head"))
            and hexsha(stage.get("tree")) and stage["base"] != stage["head"]
            and hexsha(stage.get("handoff_sha256"),64)
            and isinstance(stage.get("run_id"),str) and re.fullmatch(r"run-(?:[a-f0-9]{16}|[0-9]{19,20})",stage["run_id"])
            and stage.get("public_branch") == "feature/"+identifier.lower()+"-"+stage["head"][:12]
            and paths(stage.get("paths")) and set(stage["paths"]) <= set(retained["paths"]))
    return {"version":"offmenu-original-ordinary-source/v1", "issue_id":uid, "identifier":identifier,
            "run_id":stage["run_id"], "repository":REPO, "branch":branch, "public_branch":stage["public_branch"],
            "base":stage["base"], "head":stage["head"], "tree":stage["tree"], "paths":list(stage["paths"]),
            "handoff_sha256":stage["handoff_sha256"], "source_authority_sha256":fingerprint(retained),
            "source_authority":dict(retained, paths=list(retained["paths"]))}


IDENTITY = ("issue_id", "run_id", "repository", "branch", "public_branch", "base", "head", "tree", "paths")
PROJECTION_FIELDS = set(IDENTITY) | {"version", "identifier", "handoff_sha256", "source_authority", "source_authority_sha256"}

def verify_projection(identity, projection):
    """Recheck a protected owner projection at the private transport seam.

    This is a structural and exact original binding check, not provenance from
    untrusted input. Only the existing authenticated owner may supply it.
    """
    require(type(identity) is dict and set(IDENTITY) == set(identity)
            and type(projection) is dict and set(projection) == PROJECTION_FIELDS
            and projection["version"] == "offmenu-original-ordinary-source/v1"
            and all(projection[k] == identity[k] for k in IDENTITY))
    uid = identity["issue_id"]
    key = projection["identifier"]
    require(isinstance(uid,str) and UUID_PATTERN.fullmatch(uid) and isinstance(key,str) and ISSUE.fullmatch(key)
            and isinstance(identity["run_id"],str) and re.fullmatch(r"run-(?:[a-f0-9]{16}|[0-9]{19,20})", identity["run_id"])
            and identity["repository"] == REPO
            and isinstance(identity["branch"],str) and re.fullmatch("feature/"+key.lower()+r"-[a-z0-9_-]+",identity["branch"])
            and all(hexsha(identity[k]) for k in ("base","head","tree")) and identity["base"] != identity["head"]
            and identity["public_branch"] == "feature/"+key.lower()+"-"+identity["head"][:12]
            and hexsha(projection["handoff_sha256"],64) and paths(identity["paths"]))
    authority = projection["source_authority"]
    authority_shape(authority, uid)
    require(projection["source_authority_sha256"] == fingerprint(authority)
            and set(identity["paths"]) <= set(authority["paths"]))
    return key, tuple(authority["paths"])

def stage_projection(stage):
    projection=stage.get("owner_source_projection")
    if projection is None: return None
    require(stage.get("route_key") == "offmenu"
            and stage.get("identifier") == projection.get("identifier")
            and stage.get("handoff_sha256") == projection.get("handoff_sha256"))
    return verify_projection({k:stage[k] for k in IDENTITY},projection)
