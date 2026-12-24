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
WRAPPER = "u/admin/offmenu_native_validation"
OLD_HASHES={WRAPPER:"f5deb8a374795097",SCRIPT:"2e00349136840dcb",INNER:"0328c4f464b29cce"}
# Draft remains deliberately unqualified for successor RUN/STATUS until the
# authenticated owner pins the actual newly deployed project_checks hash.
# Historical readback always uses the exact immutable OLD_HASHES tuple.
CHILD_HASHES={SCRIPT:"11f4d4ab38fdd44e",INNER:"0328c4f464b29cce"}
REPAIRED_HELPER_SHA="d5c17be409e307a736a15cd79f61fcc476b2e019ef5ecf30ece557c51668035e"
CONTINUATION_FIELDS={"version","logical_operation_key","prior_host_sha256","prior_run_wrapper_job_id",
                     "prior_status_wrapper_job_id","helper_sha256","project_checks_hash","attempt_key"}
# Exact historical repaired wrapper generation used for the independent
# read-only reconciliation STATUS. A future wrapper deployment gets its own
# actual source/hash enrollment; this historical tuple never changes.
RECONCILIATION_HASHES={WRAPPER:"11852a63e3dcf6b6",SCRIPT:"11f4d4ab38fdd44e",INNER:"0328c4f464b29cce"}
RECONCILIATION_GENERATION=dict(helper_sha256=REPAIRED_HELPER_SHA,script_hashes=RECONCILIATION_HASHES,
    unit_source_review_sha256="042e9827e7d050bd506f2be429e077ba528509bcc3add9f89715c8f1e3f21e74")
RECONCILIATION_FIELDS={"version","logical_operation_key","prior_run_wrapper_job_id","missing_status0_wrapper_job_id",
    "reconciliation_status_wrapper_job_id","prior_host_sha256","current_generation_sha256","helper_sha256",
    "project_checks_hash","attempt_key"}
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


def prepare(action, original, operation_id, authority=None, continuation=None):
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
    if continuation is None:
        require(operation_id==current or (action=="status" and operation_id==legacy))
    elif type(continuation) is dict and continuation.get("version")==2:
        require(authority is not None)
        _verify_reconciliation_shape(original,authority,operation_id,continuation)
    else:
        # Shape and deterministic identity; independent historical refusal
        # observations are read below before invoking the current child.
        require(authority is not None and type(continuation) is dict and set(continuation)==CONTINUATION_FIELDS
                and type(continuation["version"]) is int and continuation["version"]==1
                and continuation["logical_operation_key"]==operation_key
                and hexsha(continuation["prior_host_sha256"],64)
                and continuation["prior_run_wrapper_job_id"]==str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+operation_key))
                and continuation["prior_status_wrapper_job_id"]==str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:status:"+operation_key+":0"))
                and continuation["helper_sha256"]==REPAIRED_HELPER_SHA
                and hexsha(CHILD_HASHES[SCRIPT],16) and CHILD_HASHES[SCRIPT]!=OLD_HASHES[SCRIPT]
                and CHILD_HASHES[INNER]==OLD_HASHES[INNER]
                and continuation["project_checks_hash"]==CHILD_HASHES[SCRIPT])
        core={k:v for k,v in continuation.items() if k!="attempt_key"}
        require(continuation["attempt_key"]==fingerprint(core)
                and operation_id=="uif-"+continuation["attempt_key"][:26]+"-test"
                and operation_id!=current)
    args=dict(action=action,project="offmenu",operation_id=operation_id)
    if action=="run":
        args.update(source_branch=original["public_branch"],expected_commit=original["head"],
                    target="test",install_locked=True)
    return args


def _uuid(value):
    require(isinstance(value,str))
    require(str(UUID(value))==value)
    return value


def _completed_child(wmill, job_id, path, parent, expected_args, *, historical=False, exact_hashes=None):
    """Owner-internal exact observation, never a caller-selected child ID.

    The dedicated external credential is wrapper-only. Its status API cannot
    read either child script. Expose only the fixed authenticated observation
    through this wrapper result, not job source/logs or arbitrary metadata.
    No cancellation/retry: a failed or uncertain child remains held.
    """
    _uuid(job_id)
    if parent is not None:_uuid(parent)
    else:require(historical and path==WRAPPER)
    expected_hash=(exact_hashes if exact_hashes is not None else (OLD_HASHES if historical else CHILD_HASHES))[path]
    deadline=time.monotonic()+30
    while True:
        try:body=wmill.get_job(job_id)
        except Exception:raise RuntimeError("OffMenu owner child observation unavailable; reconcile only") from None
        require(type(body) is dict and body.get("id")==job_id
                and body.get("script_path")==path and body.get("job_kind")=="script"
                and body.get("parent_job")==parent and body.get("workspace_id","foo")=="foo"
                and body.get("permissioned_as")=="u/admin"
                and body.get("script_hash")==expected_hash)
        if body.get("type")=="CompletedJob":break
        require(not historical and body.get("type")=="QueuedJob" and time.monotonic()<deadline)
        time.sleep(.2)
    require(body.get("success") is True and body.get("canceled") is False
            and body.get("is_skipped") is False and body.get("deleted") is not True
            and body.get("is_retry") is not True and isinstance(body.get("args"),dict)
            and (expected_args is None or body.get("args")==expected_args)
            and type(body.get("result")) is dict)
    result=dict(id=job_id,script_path=path,script_hash=body["script_hash"],job_kind="script",
                parent_job=parent,workspace_id="foo",permissioned_as="u/admin",type="CompletedJob",
                success=True,canceled=False,is_skipped=False,args=body["args"],result=body["result"])
    require(len(json.dumps(result,separators=(",",":"),allow_nan=False).encode())<=MAX_OBSERVATION)
    return result


def _verify_prior_toolchain_refusal(wmill, original, authority, continuation):
    """Read only exact deterministic historical RUN and first STATUS0.
    Unknown/absent/pending/wrong parent or generation never elects a successor.
    No caller-selected job, child, command or raw observation is accepted.
    """
    logical=continuation["logical_operation_key"]
    legacy_op="uif-"+logical[:26]+"-test"
    legacy_host="pc1-offmenu-"+legacy_op
    def old_parent(action, parent_id):
        expected_outer=dict(action=action,original=original,operation_id=legacy_op,authority=authority)
        outer=_completed_child(wmill,parent_id,WRAPPER,None,expected_outer,historical=True)
        outer_result=outer["result"]
        child_id=_uuid(outer_result.get("project_checks_job_id"))
        expected_child=prepare(action,original,legacy_op,authority)
        middle=_completed_child(wmill,child_id,SCRIPT,parent_id,expected_child,historical=True)
        mapped=middle["result"]
        require(mapped.get("version")=="project-checks/1" and mapped.get("project")=="offmenu"
                and mapped.get("transport")==INNER and mapped.get("operation_id")==legacy_op
                and mapped.get("host_job_id")==legacy_host)
        inner_id=_uuid(mapped.get("windmill_job_id"))
        observed=[middle]
        inner=None
        if action=="status":
            inner=_completed_child(wmill,inner_id,INNER,child_id,
                        dict(action="status",job_id=legacy_host),historical=True)
            observed.append(inner)
        require(outer_result==dict(version="offmenu-native-validation/1",operation_id=legacy_op,
                    project_checks_job_id=child_id,action=action,observed=observed))
        return inner
    old_parent("run",continuation["prior_run_wrapper_job_id"])
    inner=old_parent("status",continuation["prior_status_wrapper_job_id"])
    host=inner["result"]
    require(host.get("unit")=="uif-foo-"+hashlib.sha256(legacy_host.encode()).hexdigest()+".service"
            and host.get("job_id")==legacy_host and host.get("status")=="succeeded"
            and type(host.get("exit_code")) is int and host["exit_code"]==0
            and host.get("output_truncated") is False and fingerprint(host)==continuation["prior_host_sha256"])
    body=host.get("output")
    if isinstance(body,str):
        require(len(body)<=MAX_OBSERVATION)
        body=json.loads(body)
    require(type(body) is dict and body==dict(status="unavailable_toolchain",
                identity=dict(repository=original["repository"],branch=original["public_branch"],
                              commit=original["head"],tree=original["tree"]),
                clean_checkout=True,required_node="v24.22.3",required_npm="11.19.1"))


def _reconciliation_original(original,authority):
    logical=fingerprint(dict(original,target="test"))
    operation_id="uif-"+logical[:26]+"-test"
    old_run=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+logical))
    old_status=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:status:"+logical+":0"))
    generation=fingerprint(RECONCILIATION_GENERATION)
    host_id="pc1-offmenu-"+operation_id
    body=dict(version="offmenu-status-reconciliation-reservation/v2",operation_key=logical,
              old_run_job_id=old_run,old_status0_job_id=old_status,generation_sha256=generation,
              action="status",host_job_id=host_id,wrapper_path=WRAPPER,
              wrapper_args_sha256=fingerprint(dict(action="status",original=original,operation_id=operation_id,authority=authority)))
    status_id=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:reconcile-status:"+fingerprint(body)))
    return logical,operation_id,old_run,old_status,generation,host_id,status_id


def _verify_reconciliation_shape(original,authority,operation_id,c):
    logical,legacy_op,old_run,old_status,generation,host_id,status_id=_reconciliation_original(original,authority)
    require(type(c) is dict and set(c)==RECONCILIATION_FIELDS and type(c["version"]) is int and c["version"]==2
            and c["logical_operation_key"]==logical and c["prior_run_wrapper_job_id"]==old_run
            and c["missing_status0_wrapper_job_id"]==old_status and c["reconciliation_status_wrapper_job_id"]==status_id
            and c["current_generation_sha256"]==generation and hexsha(c["prior_host_sha256"],64)
            and c["helper_sha256"]==REPAIRED_HELPER_SHA and c["project_checks_hash"]==CHILD_HASHES[SCRIPT]
            and CHILD_HASHES[SCRIPT]==RECONCILIATION_HASHES[SCRIPT] and CHILD_HASHES[INNER]==RECONCILIATION_HASHES[INNER])
    core={k:v for k,v in c.items() if k!="attempt_key"}
    require(c["attempt_key"]==fingerprint(core) and operation_id=="uif-"+c["attempt_key"][:26]+"-test"
            and operation_id!=legacy_op)
    return logical,legacy_op,old_run,old_status,generation,host_id,status_id


def _verify_prior_status_reconciliation(wmill,original,authority,c):
    """Independently re-read fixed old RUN and distinct historical STATUS-only.

    Protected owner separately retains direct root status corroboration; that
    raw serialization is deliberately not a caller-varying wrapper attempt
    key. The wrapper reads no arbitrary direct root job: every job is either
    a deterministic exact original/status UUID or its authenticated mapped child.
    """
    logical,legacy_op,old_run,old_status,generation,host_id,status_id=_verify_reconciliation_shape(
        original,authority,"uif-"+c["attempt_key"][:26]+"-test",c)
    def parent(action,jid,hashes):
        outer=_completed_child(wmill,jid,WRAPPER,None,dict(action=action,original=original,
                          operation_id=legacy_op,authority=authority),historical=True,exact_hashes=hashes)
        result=outer["result"];middle_id=_uuid(result.get("project_checks_job_id"))
        middle=_completed_child(wmill,middle_id,SCRIPT,jid,prepare(action,original,legacy_op,authority),
                                historical=True,exact_hashes=hashes)
        mapped=middle["result"]
        require(mapped.get("version")=="project-checks/1" and mapped.get("project")=="offmenu"
                and mapped.get("transport")==INNER and mapped.get("operation_id")==legacy_op
                and mapped.get("host_job_id")==host_id)
        inner_id=_uuid(mapped.get("windmill_job_id"))
        inner=_completed_child(wmill,inner_id,INNER,middle_id,
            dict(action="status",job_id=host_id) if action=="status" else None,
            historical=True,exact_hashes=hashes)
        host=inner["result"]
        if action=="run":
            a=inner["args"]
            require(set(a)=={"action","job_id","command","cwd","timeout_seconds"} and a["action"]=="run"
                    and a["job_id"]==host_id and a["cwd"]=="/tmp"
                    and type(a["timeout_seconds"]) is int and a["timeout_seconds"]==1800
                    and type(a["command"]) is str and 0<len(a["command"])<=MAX_OBSERVATION
                    and host.get("job_id")==host_id and host.get("status")=="running")
        require(result==dict(version="offmenu-native-validation/1",operation_id=legacy_op,
                    project_checks_job_id=middle_id,action=action,
                    observed=[middle,inner] if action=="status" else [middle]))
        require(len({jid,middle_id,inner_id})==3)
        return host,[jid,middle_id,inner_id]
    _,old_ids=parent("run",old_run,OLD_HASHES)
    host,new_ids=parent("status",status_id,RECONCILIATION_HASHES)
    require(len(set(old_ids+new_ids+[old_status]))==7)
    require(host.get("unit")=="uif-foo-"+hashlib.sha256(host_id.encode()).hexdigest()+".service"
            and host.get("job_id")==host_id and host.get("status")=="succeeded"
            and type(host.get("exit_code")) is int and host["exit_code"]==0
            and host.get("output_truncated") is False and fingerprint(host)==c["prior_host_sha256"])
    body=host.get("output");require(type(body) is str and 0<len(body.encode())<=MAX_OBSERVATION)
    def unique(pairs):
        value={}
        for k,v in pairs:
            require(k not in value);value[k]=v
        return value
    def no_constant(value):require(False)
    body=json.loads(body,object_pairs_hook=unique,parse_constant=no_constant)
    require(body==dict(status="unavailable_toolchain",
            identity=dict(repository=original["repository"],branch=original["public_branch"],
                          commit=original["head"],tree=original["tree"]),
            clean_checkout=True,required_node="v24.22.3",required_npm="11.19.1"))

# Dormant nonweb v2 source only. Actual independently authorized assigned
# helper hash required after historical status proof; None must fail before
# any child call. Existing previous/status generations retained verbatim.
PROFILE_SCRIPT="u/admin/offmenu_nonweb_project_checks"
PROFILE_CHILD_HASHES={PROFILE_SCRIPT:"0072760779a36d6b",INNER:CHILD_HASHES[INNER]}

# BEGIN identical v2 profile library (local namespace; v1 unaffected)
def _nonweb_profile_library():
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
    return request_for_profile, wrapper_profile_args, verify_profile_child_wire
# END identical v2 profile library

def prepare_profile(action,original,operation_id,authority,profile_selection):
    require(action in ("run","status") and authority is not None and profile_selection is not None)
    request_for_profile,_,_= _nonweb_profile_library()
    stage=dict(original,identifier=authority["identifier"],route_key="offmenu",handoff_sha256=authority["handoff_sha256"])
    # Outer wrapper validates immutable owner authority and operation shape.
    # Child project_checks independently verifies actual cloned head/tree,
    # tracked selected test blobs and deployed qualified artifact runtime.
    request=request_for_profile(stage,authority,profile_selection,trusted_head=original["head"],
        trusted_tree=original["tree"],tracked_test_blobs=profile_selection["test_blob_sha1"],
        qualified_profile=profile_selection["profile"],qualified_environment_sha256=profile_selection["environment_sha256"])
    require(request["operation_id"]==operation_id)
    return request,request[action]

def _main_profile(action,original,operation_id,authority,profile_selection):
    request,args=prepare_profile(action,original,operation_id,authority,profile_selection)
    # Same incumbent script-hash custody constraint as v1. Actual owner must
    # install and pin new helper source before any attempt, not this draft.
    require(hexsha(PROFILE_CHILD_HASHES[PROFILE_SCRIPT],16) and PROFILE_CHILD_HASHES[PROFILE_SCRIPT]!=CHILD_HASHES[SCRIPT]
            and PROFILE_CHILD_HASHES[INNER]==CHILD_HASHES[INNER])
    if action=="run":require(os.environ["WM_JOB_ID"]==request["wrapper_job_id"])
    import wmill
    job_id=wmill.run_script_by_path_async(PROFILE_SCRIPT,args=args)
    require(isinstance(job_id,str))
    job_id=_uuid(job_id.strip().strip('"'));parent=_uuid(os.environ["WM_JOB_ID"])
    middle=_completed_child(wmill,job_id,PROFILE_SCRIPT,parent,args,exact_hashes=PROFILE_CHILD_HASHES)
    mapped=middle["result"]
    require(mapped.get("version")=="project-checks/2" and mapped.get("project")=="offmenu"
            and mapped.get("transport")==INNER and mapped.get("operation_id")==operation_id
            and mapped.get("operation_key")==request["operation_key"] and mapped.get("host_job_id")==request["host_job_id"])
    inner_id=_uuid(mapped.get("windmill_job_id"));observed=[middle]
    if action=="status":
        inner=_completed_child(wmill,inner_id,INNER,job_id,dict(action="status",job_id=request["host_job_id"]),exact_hashes=PROFILE_CHILD_HASHES)
        require(inner["result"].get("job_id")==request["host_job_id"]);observed.append(inner)
    result=dict(version="offmenu-native-validation/2",operation_id=operation_id,operation_key=request["operation_key"],
                project_checks_job_id=job_id,action=action,observed=observed)
    require(len(json.dumps(result,separators=(",",":"),allow_nan=False).encode())<=MAX_OBSERVATION)
    return result

def main(action: str, original: dict, operation_id: str, authority: dict = None, continuation: dict = None, profile_selection: dict = None):
    # Existing deployed project_checks executes as the verified admin owner.
    # New script must be explicitly bound to this same owner identity; a
    # separate service token only triggers this narrowly scoped wrapper.
    require(os.environ.get("WM_WORKSPACE")=="foo" and os.environ.get("WM_USERNAME")=="admin"
            and bool(os.environ.get("WM_JOB_ID")))
    if profile_selection is not None:
        require(continuation is None)
        return _main_profile(action,original,operation_id,authority,profile_selection)
    args=prepare(action,original,operation_id,authority,continuation)
    # Existing stock Windmill API accepts a caller-reserved job UUID. Reject
    # a fresh UUID for the same RUN even if someone invokes this fixed token
    # again. Status is read-only reconciliation and may use a new job UUID.
    if action=="run":
        operation_key=(continuation["attempt_key"] if continuation is not None else
            hashlib.sha256(json.dumps(dict(original,target="test"),sort_keys=True,
            separators=(",",":"),allow_nan=False).encode()).hexdigest())
        require(os.environ["WM_JOB_ID"]==str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+operation_key)))
    import wmill
    if continuation is not None:
        if continuation["version"]==2:
            _verify_prior_status_reconciliation(wmill,original,authority,continuation)
        else:
            _verify_prior_toolchain_refusal(wmill,original,authority,continuation)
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
