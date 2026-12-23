# requirements:
# wmill==1.850.0
"""Proposed fixed Windmill job wrapper for existing OffMenu source validation.

Source-only candidate, not installed. Requires the existing Foo owner job
identity and a future explicitly approved tightly scoped native caller.
No arbitrary commands, path, project, target, secret or deployment argument.
No scheduler. It only invokes the existing deployed project_checks script
through the ephemeral Windmill job token; run IDs retain original custody.
"""
import hashlib
import json
import os
import re
from uuid import UUID, NAMESPACE_URL, uuid5

SCRIPT = "u/admin/project_checks"
REPO = "maldous/offmenu"
SCOPE = {
    "cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e": ("UIF-1614", ("scripts/mobile-preflight.mjs","tests/web/mobile-preflight.test.mjs")),
    "b882a9d0-8c1c-4a70-94cb-4308b8c55cb3": ("UIF-1611", ("apps/web/src/recall-scope-model.js","tests/web/recall-scope-model.test.mjs")),
}
FIELDS={"issue_id","run_id","repository","branch","public_branch","base","head","tree","paths"}


def require(ok):
    if not ok:raise ValueError("OffMenu original validation request outside existing scope")


def prepare(action, original, operation_id):
    require(action in ("run","status") and isinstance(original,dict) and set(original)==FIELDS)
    require(original["issue_id"] in SCOPE and original["repository"]==REPO)
    key,paths=SCOPE[original["issue_id"]]
    require(all(isinstance(original[k],str) and re.fullmatch("[a-f0-9]{40}",original[k])
                for k in ("base","head","tree")) and original["head"]!=original["base"])
    require(isinstance(original["run_id"],str) and re.fullmatch(r"run-[a-f0-9]{16}",original["run_id"]))
    require(isinstance(original["branch"],str) and re.fullmatch("feature/"+key.lower()+r"-[a-z0-9_-]+",original["branch"]))
    require(original["public_branch"]=="feature/"+key.lower()+"-"+original["head"][:12])
    p=original["paths"]
    require(isinstance(p,list) and bool(p) and all(isinstance(x,str) for x in p)
            and p==sorted(set(p)) and set(p)<=set(paths))
    encoded=json.dumps(dict(original,target="test"),sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    operation_key=hashlib.sha256(encoded).hexdigest()
    require(operation_id==key.lower()+"-"+original["head"][:12]+"-"+operation_key[:12]+"-test")
    args=dict(action=action,project="offmenu",operation_id=operation_id)
    if action=="run":
        args.update(source_branch=original["public_branch"],expected_commit=original["head"],
                    target="test",install_locked=True)
    return args


def main(action: str, original: dict, operation_id: str):
    # Existing deployed project_checks executes as the verified admin owner.
    # New script must be explicitly bound to this same owner identity; a
    # separate service token only triggers this narrowly scoped wrapper.
    require(os.environ.get("WM_WORKSPACE")=="foo" and os.environ.get("WM_USERNAME")=="admin"
            and bool(os.environ.get("WM_JOB_ID")))
    args=prepare(action,original,operation_id)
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
    return dict(version="offmenu-native-validation/1",operation_id=operation_id,
                project_checks_job_id=job_id,action=action)
