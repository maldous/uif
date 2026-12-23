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

def main(action: str, original: dict, operation_id: str, authority: dict = None, continuation: dict = None):
    # Existing deployed project_checks executes as the verified admin owner.
    # New script must be explicitly bound to this same owner identity; a
    # separate service token only triggers this narrowly scoped wrapper.
    require(os.environ.get("WM_WORKSPACE")=="foo" and os.environ.get("WM_USERNAME")=="admin"
            and bool(os.environ.get("WM_JOB_ID")))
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
