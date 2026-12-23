# requirements:
# wmill==1.850.0
"""Fixed Windmill job wrapper for existing OffMenu source validation.

Source-only candidate until protected owner deployment. Requires the existing Foo owner job
identity and explicitly approved tightly scoped native caller.
No arbitrary commands, path, project, target, secret or deployment argument.
No scheduler. It only invokes the existing deployed project_checks script
through the ephemeral Windmill job token; run IDs retain original custody.
"""
import hashlib
import json
import os
import re
import time
from uuid import UUID, NAMESPACE_URL, uuid5

SCRIPT = "u/admin/project_checks"
INNER = "u/admin/foo_root_jobs"
# Existing authenticated owner reviewed deployed Windmill versions, not source SHA256.
CHILD_HASHES={SCRIPT:"2e00349136840dcb",INNER:"0328c4f464b29cce"}
MAX_OBSERVATION = 1024*1024
REPO = "maldous/offmenu"
SCOPE = {
    "cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e": ("UIF-1614", ("scripts/mobile-preflight.mjs","tests/web/mobile-preflight.test.mjs")),
    "b882a9d0-8c1c-4a70-94cb-4308b8c55cb3": ("UIF-1611", ("apps/web/src/recall-scope-model.js","tests/web/recall-scope-model.test.mjs")),
}
FIELDS={"issue_id","run_id","repository","branch","public_branch","base","head","tree","paths"}


def require(ok):
    if not ok:raise ValueError("OffMenu original validation request outside existing scope")


# BEGIN identical protected owner projection verifier (standalone script)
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
# END identical protected owner projection verifier


def prepare(action, original, operation_id, authority=None):
    require(action in ("run","status") and isinstance(original,dict) and set(original)==FIELDS)
    require(original["repository"]==REPO)
    if authority is None:
        require(original["issue_id"] in SCOPE)
        key,paths=SCOPE[original["issue_id"]]
    else:
        key,paths=verify_projection(original,authority)
    require(all(isinstance(original[k],str) and re.fullmatch("[a-f0-9]{40}",original[k])
                for k in ("base","head","tree")) and original["head"]!=original["base"])
    require(isinstance(original["run_id"],str) and re.fullmatch(r"run-(?:[a-f0-9]{16}|[0-9]{19,20})",original["run_id"]))
    require(isinstance(original["branch"],str) and re.fullmatch("feature/"+key.lower()+r"-[a-z0-9_-]+",original["branch"]))
    require(original["public_branch"]=="feature/"+key.lower()+"-"+original["head"][:12])
    p=original["paths"]
    require(isinstance(p,list) and bool(p) and all(isinstance(x,str) for x in p)
            and p==sorted(set(p)) and set(p)<=set(paths))
    encoded=json.dumps(dict(original,target="test"),sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    operation_key=hashlib.sha256(encoded).hexdigest()
    current="uif-"+operation_key[:26]+"-test"
    legacy=key.lower()+"-"+original["head"][:12]+"-"+operation_key[:12]+"-test"
    # Never launch a historical long ID anew. Status is reserved solely for
    # the actual owner-authenticated retained original operation.
    require(operation_id==current or (action=="status" and operation_id==legacy))
    args=dict(action=action,project="offmenu",operation_id=operation_id)
    if action=="run":
        args.update(source_branch=original["public_branch"],expected_commit=original["head"],
                    target="test",install_locked=True)
    return args


def _uuid(value):
    require(isinstance(value,str))
    require(str(UUID(value))==value)
    return value


def _completed_child(wmill, job_id, path, parent, expected_args):
    """Owner-internal exact observation, never a caller-selected child ID.

    The dedicated external credential is wrapper-only. Its status API cannot
    read either child script. Expose only the fixed authenticated observation
    through this wrapper result, not job source/logs or arbitrary metadata.
    No cancellation/retry: a failed or uncertain child remains held.
    """
    _uuid(job_id);_uuid(parent)
    deadline=time.monotonic()+30
    while True:
        try:body=wmill.get_job(job_id)
        except Exception:raise RuntimeError("OffMenu owner child observation unavailable; reconcile only") from None
        require(type(body) is dict and body.get("id")==job_id
                and body.get("script_path")==path and body.get("job_kind")=="script"
                and body.get("parent_job")==parent and body.get("workspace_id","foo")=="foo"
                and body.get("permissioned_as")=="u/admin"
                and body.get("script_hash")==CHILD_HASHES[path])
        if body.get("type")=="CompletedJob":break
        require(body.get("type")=="QueuedJob" and time.monotonic()<deadline)
        time.sleep(.2)
    require(body.get("success") is True and body.get("canceled") is False
            and body.get("is_skipped") is False and body.get("deleted") is not True
            and body.get("is_retry") is not True and body.get("args")==expected_args
            and type(body.get("result")) is dict)
    result=dict(id=job_id,script_path=path,script_hash=body["script_hash"],job_kind="script",
                parent_job=parent,workspace_id="foo",permissioned_as="u/admin",type="CompletedJob",
                success=True,canceled=False,is_skipped=False,args=body["args"],result=body["result"])
    require(len(json.dumps(result,separators=(",",":"),allow_nan=False).encode())<=MAX_OBSERVATION)
    return result


def main(action: str, original: dict, operation_id: str, authority: dict = None):
    # Existing deployed project_checks executes as the verified admin owner.
    # New script must be explicitly bound to this same owner identity; a
    # separate service token only triggers this narrowly scoped wrapper.
    require(os.environ.get("WM_WORKSPACE")=="foo" and os.environ.get("WM_USERNAME")=="admin"
            and bool(os.environ.get("WM_JOB_ID")))
    args=prepare(action,original,operation_id,authority)
    # Existing stock Windmill API accepts a caller-reserved job UUID. Reject
    # a fresh UUID for the same RUN even if someone invokes this fixed token
    # again. Status is read-only reconciliation and may use a new job UUID.
    if action=="run":
        operation_key=hashlib.sha256(json.dumps(dict(original,target="test"),sort_keys=True,
            separators=(",",":"),allow_nan=False).encode()).hexdigest()
        require(os.environ["WM_JOB_ID"]==str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+operation_key)))
    import wmill
    job_id=wmill.run_script_by_path_async(SCRIPT,args=args)
    require(isinstance(job_id,str))
    job_id=job_id.strip().strip('"')
    require(str(UUID(job_id))==job_id)
    parent=_uuid(os.environ["WM_JOB_ID"])
    middle=_completed_child(wmill,job_id,SCRIPT,parent,args)
    mapped=middle["result"]
    host_job_id="pc1-offmenu-"+operation_id
    require(mapped.get("version")=="project-checks/1" and mapped.get("project")=="offmenu"
            and mapped.get("transport")==INNER and mapped.get("operation_id")==operation_id
            and mapped.get("host_job_id")==host_job_id)
    child_id=_uuid(mapped.get("windmill_job_id"))
    observed=[middle]
    if action=="status":
        inner=_completed_child(wmill,child_id,INNER,job_id,dict(action="status",job_id=host_job_id))
        require(inner["result"].get("job_id")==host_job_id)
        observed.append(inner)
    result=dict(version="offmenu-native-validation/1",operation_id=operation_id,
                project_checks_job_id=job_id,action=action,observed=observed)
    require(len(json.dumps(result,separators=(",",":"),allow_nan=False).encode())<=MAX_OBSERVATION)
    return result
