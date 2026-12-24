"""Prospective fixed OffMenu ordinary Python/edge validation planner.

Not enrolled. No credentials/network/process execution. This is a pure planning
module for an existing authenticated owner projection and exact trusted Git
readback. Web v1 is intentionally not represented here; callers must preserve
the existing web validator and its original operation identities unchanged.
"""
import hashlib
import copy
import json
import re
from pathlib import PurePosixPath
from uuid import UUID

OWNER = "ba297b04-d7be-4b25-b9ae-27cecdf3d411"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"
PROJECT = "ce60c1ab-a732-4a71-8471-14c9dc393886"
REPO = "maldous/offmenu"
URL = "https://github.com/" + REPO + ".git"
IDENTITY = {"issue_id", "run_id", "repository", "branch", "public_branch", "base", "head", "tree", "paths"}
AUTHORITY = {"owner_id", "issue_id", "team_id", "project_id", "repository", "public", "ordinary_source", "description_sha256", "paths"}
SELECTION = {"version", "source_authority_sha256", "profile", "test_paths", "test_blob_sha1", "environment_sha256"}
PROFILES = {"python-affected", "edge-affected", "edge-built-affected"}
HEX = re.compile(r"[a-f0-9]+")
SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
PY_SOURCE = re.compile(r"(?:src/offmenu|tools/data-processing|tools/source-processing)/.+\.py")
PY_TEST = re.compile(r"(?:tests|tools/source-processing/tests)/test_[A-Za-z0-9_]+\.py")
EDGE_SOURCE = re.compile(r"apps/web/(?:src|server|assets)/.+\.(?:mjs|js|mts|html|css|json|svg|txt|md|webmanifest)")
EDGE_TEST = re.compile(r"tests/edge/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.test\.mjs")
DENIED = {"config", "configuration", "deployment", "deploy", "credentials", "secrets", "generated", "dist", "build", "node_modules", "archive", "data", "__pycache__"}
DENIED_FILE = {"agents.md", "claude.md", "gemini.md", "workflow.md", "opencode.json", "opencode.jsonc", "id_rsa", "id_ed25519", "package.json", "package-lock.json", "wrangler.json", "wrangler.jsonc", "netlify.toml", "credentials.json", "secrets.json", "conftest.py", "setup.py"}
NPM_LOCKED = ["npm", "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"]
# Actual disconnected UID1000 source-fixture qualification at OffMenu
# 4144b2b29f44b2f6077078c0bfdcfd7d998d39dc. These are candidate artifact
# contracts, NOT installed runtime enrollment. The actual owner supplies the
# same independently verified selected environment digest, never model input.
PYTHON_ENVIRONMENTS = frozenset((
    "2f04bdd77649912d4eaf0054a5ebbf04bcf671482322651fa97005e0fa87279b",  # SoupSieve 3.0.4
    "044f534896114956718be0948d5cdff133a050a1cd7c016019f78384b86f9c55",  # SoupSieve 3.0.3
))
EDGE_ENVIRONMENT = "f465d94eab6008dbcad912fe447cd910fec2aa2ebc4df89822f4ea934cfc3739"
QUALIFICATION_MANIFEST_SHA256 = "40bcc705e4517c89582f8b33841d3fc0df6a58ac9600fae09b15a5451dc6403e"

def known_environment(profile,digest):
    return digest in PYTHON_ENVIRONMENTS if profile=="python-affected" else profile in ("edge-affected","edge-built-affected") and digest==EDGE_ENVIRONMENT


def need(ok, message):
    if not ok:
        raise ValueError("OffMenu fixed validation held: " + message)


def fingerprint(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def hexsha(v, size):
    return isinstance(v, str) and len(v) == size and bool(HEX.fullmatch(v))


def exact_uuid(v):
    try:
        return str(UUID(v)) == v
    except (ValueError, TypeError, AttributeError):
        return False


def canonical_path(v):
    if not isinstance(v, str) or not v or len(v) > 260 or "\\" in v or v.startswith("/"):
        return False
    parts = v.split("/")
    return (all(SEGMENT.fullmatch(p) and p not in (".", "..") for p in parts)
            and not ({p.lower() for p in parts} & DENIED)
            and parts[-1].lower() not in DENIED_FILE
            and ".env." not in parts[-1].lower() and ".config." not in parts[-1].lower())


def declared_path(v, profile):
    if not canonical_path(v):
        return False
    if profile == "python-affected":
        return bool(PY_SOURCE.fullmatch(v) or PY_TEST.fullmatch(v))
    return bool(EDGE_SOURCE.fullmatch(v) or EDGE_TEST.fullmatch(v))


def normalized(values):
    return type(values) is list and bool(values) and all(isinstance(v, str) for v in values) and values == sorted(set(values))


def owner_authority(identity, authority, identifier):
    need(type(identity) is dict and set(identity) == IDENTITY and type(authority) is dict and set(authority) == AUTHORITY, "identity fields")
    need(exact_uuid(identity["issue_id"]) and authority["issue_id"] == identity["issue_id"], "original issue")
    need(authentic_owner(authority), "existing owner authority")
    need(identity["repository"] == REPO and re.fullmatch(r"UIF-[1-9][0-9]*", identifier or ""), "canonical public repository issue")
    need(isinstance(identity["run_id"], str) and re.fullmatch(r"run-(?:[a-f0-9]{16}|[0-9]{19,20})", identity["run_id"]), "original native run")
    need(all(hexsha(identity[k],40) for k in ("base","head","tree")) and identity["base"] != identity["head"], "exact changed revision")
    need(isinstance(identity["branch"],str) and re.fullmatch("feature/"+identifier.lower()+r"-[a-z0-9_-]+",identity["branch"]), "original native branch")
    need(identity["public_branch"] == "feature/"+identifier.lower()+"-"+identity["head"][:12], "original public branch")
    need(normalized(identity["paths"]) and normalized(authority["paths"]) and set(identity["paths"]) <= set(authority["paths"]), "exact changed owner scope")


def authentic_owner(a):
    return (a["owner_id"]==OWNER and a["team_id"]==TEAM and a["project_id"]==PROJECT and a["repository"]==URL
            and a["public"] is True and a["ordinary_source"] is True and hexsha(a["description_sha256"],64))


def plan(identity, authority, identifier, selection, *, trusted_head, trusted_tree, tracked_test_blobs, qualified_profile, qualified_environment_sha256):
    """Create a new-profile immutable plan from owner-bound inputs only.

    The caller is the existing protected owner, not the worker/model. Its
    trusted Git readback supplies head/tree and the selected test blob IDs.
    The selected environment digest must be independently qualified from the
    actual pinned local Python/npm closure; this planner does not prove that
    runtime or grant enrollment.
    """
    owner_authority(identity, authority, identifier)
    need(trusted_head == identity["head"] and trusted_tree == identity["tree"], "current trusted Git source differs")
    need(type(selection) is dict and set(selection) == SELECTION and selection["version"]=="offmenu-owner-validation-profile/v2", "typed fixed profile")
    profile=selection["profile"]
    need(isinstance(profile,str) and profile in PROFILES and profile==qualified_profile, "unsupported fixed profile; unchanged v1 web is separate")
    need(selection["source_authority_sha256"]==fingerprint(authority), "owner selection scope differs")
    need(all(declared_path(v,profile) for v in authority["paths"]), "outside bounded public Python/edge source")
    tests=selection["test_paths"]
    matcher=PY_TEST if profile=="python-affected" else EDGE_TEST
    need(normalized(tests) and all(canonical_path(v) and matcher.fullmatch(v) for v in tests), "only exact existing test file paths")
    need(set(tests) == {v for v in authority["paths"] if matcher.fullmatch(v)}, "test selection differs from exact current owner test scope")
    # Any test the actual changed files contain must be included in the
    # existing affected-test plan. This does not require an unrelated test.
    need({v for v in identity["paths"] if matcher.fullmatch(v)} <= set(tests), "affected changed test omitted")
    need(type(tracked_test_blobs) is dict and set(tracked_test_blobs)==set(tests) and all(hexsha(v,40) for v in tracked_test_blobs.values()), "trusted exact tracked test blobs")
    need(type(selection["test_blob_sha1"]) is dict and selection["test_blob_sha1"]==tracked_test_blobs, "test selection does not match trusted source")
    need(hexsha(selection["environment_sha256"],64) and selection["environment_sha256"]==qualified_environment_sha256 and known_environment(profile,qualified_environment_sha256), "exact qualified environment identity")
    if profile=="python-affected":
        # Same existing unittest discovery family, precise selected tracked
        # filename in an allowed test root. No caller argument, shell, or
        # executable; isolation and local test environment are incumbent.
        commands=[]
        for test in tests:
            p=PurePosixPath(test)
            commands.append(["python3","-m","unittest","discover","-s",str(p.parent),"-p",p.name,"-v"])
    else:
        # Existing package-lock install and existing local build (if the
        # actual owner-selected fixture requires built Worker), then exact
        # existing scripts/validate.mjs dev command family (node --test).
        commands=[list(NPM_LOCKED)]
        if profile=="edge-built-affected":
            commands.append(["npm","run","build"])
        commands.append(["node","--test",*tests])
    plan_body={"version":"offmenu-owner-validation-profile/v2","original":copy.deepcopy(identity),
               "owner_authority_sha256":fingerprint(authority),"selection":copy.deepcopy(selection),
               "commands":commands}
    key=fingerprint(plan_body)
    # Distinguishes all new typed validation profiles from prior v1 web
    # operation and legacy status IDs, while honoring existing max38.
    operation_id="uif-"+key[:26]+"-v2"
    return {"plan":plan_body,"operation_key":key,"operation_id":operation_id}


PROJECTION_VERSION = "offmenu-original-ordinary-source/v2"
PROJECTION_FIELDS = IDENTITY | {"version","identifier","handoff_sha256","source_authority","source_authority_sha256"}
PROFILE_TARGET = "offmenu-validation-profile"
WRAPPER = "u/admin/offmenu_native_validation"
SCRIPT = "u/admin/offmenu_nonweb_project_checks"
INNER = "u/admin/foo_root_jobs"
VALIDATOR = "foo-windmill/project_checks"

def verify_profile_projection(identity, projection):
    """Distinct v2 source projection, not legacy/web v1 authority."""
    need(type(projection) is dict and set(projection)==PROJECTION_FIELDS and projection["version"]==PROJECTION_VERSION and all(projection[k]==identity[k] for k in IDENTITY), "typed original profile source projection")
    owner_authority(identity,projection["source_authority"],projection["identifier"])
    need(hexsha(projection["handoff_sha256"],64) and projection["source_authority_sha256"]==fingerprint(projection["source_authority"]), "original profile source authority digest")
    return projection["identifier"],projection["source_authority"]

def project_profile_original(stage, fresh_authority):
    """Called by the existing protected owner only after fresh source readback.

    Native retained stage and exact current authenticated owner authority
    must independently agree; no issue text parsed or mutable scope broadened.
    """
    identity={k:stage[k] for k in IDENTITY}
    a=stage.get("source_authority")
    need(a==fresh_authority and stage.get("route_key")=="offmenu", "current exact owner source authority unavailable")
    projection={**identity,"version":PROJECTION_VERSION,"identifier":stage["identifier"],
                "handoff_sha256":stage["handoff_sha256"],"source_authority":copy.deepcopy(a),
                "source_authority_sha256":fingerprint(a)}
    verify_profile_projection(identity,projection)
    return projection

def profile_wire(request):
    """Private child request conveys typed source+profile only, no commands."""
    return {"version":"offmenu-native-validation-profile/v2","projection":copy.deepcopy(request["authority"]),
            "selection":copy.deepcopy(request["selection"]),"operation_key":request["operation_key"]}

def request_for_profile(stage,projection,selection,*,trusted_head,trusted_tree,tracked_test_blobs,qualified_profile,qualified_environment_sha256):
    from uuid import NAMESPACE_URL,uuid5
    identity={k:stage[k] for k in IDENTITY}
    identifier,a=verify_profile_projection(identity,projection)
    need(stage.get("identifier")==identifier and stage.get("route_key")=="offmenu" and stage.get("handoff_sha256")==projection["handoff_sha256"],"original native profile stage identity")
    planned=plan(identity,a,identifier,selection,trusted_head=trusted_head,trusted_tree=trusted_tree,
                 tracked_test_blobs=tracked_test_blobs,qualified_profile=qualified_profile,qualified_environment_sha256=qualified_environment_sha256)
    key=planned["operation_key"];op=planned["operation_id"]
    request=dict(version="offmenu-validation-request/v2",identity=identity,authority=copy.deepcopy(projection),selection=copy.deepcopy(selection),
                 operation_key=key,operation_id=op,commands=planned["plan"]["commands"],
                 wrapper_job_id=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation-profile:run:"+key)),host_job_id="pc1-offmenu-"+op)
    wire=profile_wire(request)
    request["run"]=dict(action="run",project="offmenu",source_branch=identity["public_branch"],expected_commit=identity["head"],target=PROFILE_TARGET,operation_id=op,install_locked=True,offmenu_profile=wire)
    request["status"]=dict(action="status",project="offmenu",operation_id=op,offmenu_profile=wire)
    return request

def wrapper_profile_args(request,action):
    need(action in ("run","status"),"profile action")
    return dict(action=action,original=copy.deepcopy(request["identity"]),operation_id=request["operation_id"],
                authority=copy.deepcopy(request["authority"]),profile_selection=copy.deepcopy(request["selection"]))

def verify_profile_child_wire(wire,*,trusted_head,trusted_tree,tracked_test_blobs,qualified_profile,qualified_environment_sha256):
    """Existing protected helper clone supplies actual head/tree/blob/runtime.

    Wrapper structural checks alone are not actual source/runtime readback.
    No arbitrary process command or executable is accepted from the wire.
    """
    need(type(wire) is dict and set(wire)=={"version","projection","selection","operation_key"} and wire["version"]=="offmenu-native-validation-profile/v2","profile child typed wire")
    p=wire["projection"];identity={k:p[k] for k in IDENTITY};identifier,a=verify_profile_projection(identity,p)
    selected=plan(identity,a,identifier,wire["selection"],trusted_head=trusted_head,trusted_tree=trusted_tree,
                  tracked_test_blobs=tracked_test_blobs,qualified_profile=qualified_profile,qualified_environment_sha256=qualified_environment_sha256)
    need(selected["operation_key"]==wire["operation_key"],"profile operation identity")
    return selected
