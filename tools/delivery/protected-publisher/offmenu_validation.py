"""Incumbent OffMenu project_checks validation/receipt adapter (owner only).

The existing Foo Workspace authenticated transport is injected by the owner.
This module never reads or creates credentials and does not provide a new
dispatch route. Native source author success is not validation. A fresh
operation is reserved before exactly one submit; subsequent calls reconcile
the same original operation via status, never replay run. Project validation
does not grant publication or full issue acceptance.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from uuid import UUID, NAMESPACE_URL, uuid5
from offmenu_source_authority import stage_projection, verify_projection

REPO = "maldous/offmenu"
PROJECT = "offmenu"
SCRIPT = "u/admin/project_checks"
WRAPPER = "u/admin/offmenu_native_validation"
INNER = "u/admin/foo_root_jobs"
VALIDATOR = "foo-windmill/project_checks"
ROOT = Path("/var/lib/morgan-project-checks")
COMMANDS = [["npm","ci","--ignore-scripts","--no-audit","--no-fund"],["npm","test"]]
SCOPE = {
    "cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e": ("UIF-1614", ("scripts/mobile-preflight.mjs","tests/web/mobile-preflight.test.mjs")),
    "b882a9d0-8c1c-4a70-94cb-4308b8c55cb3": ("UIF-1611", ("apps/web/src/recall-scope-model.js","tests/web/recall-scope-model.test.mjs")),
}
MAX = 1024*1024


def require(ok, why):
    if not ok:
        raise ValueError("OffMenu validator held: "+why)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fingerprint(value):
    return sha(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode())


def hexsha(value,n=40):
    return isinstance(value,str) and bool(re.fullmatch(r"[a-f0-9]{"+str(n)+r"}",value))


def uuid(value):
    try:return str(UUID(value))==value
    except (ValueError,TypeError,AttributeError):return False


def request_for(stage,*,retained_operation_id=None):
    scoped=stage_projection(stage)
    key,paths=scoped if scoped is not None else SCOPE[stage["issue_id"]]
    require(stage["identifier"]==key and stage["repository"]==REPO and stage["route_key"]=="offmenu"
            and all(hexsha(stage[k]) for k in ("head","base","tree"))
            and stage["head"]!=stage["base"] and isinstance(stage["run_id"],str) and stage["run_id"]
            and stage["paths"]==sorted(set(stage["paths"])) and bool(stage["paths"])
            and set(stage["paths"])<=set(paths),"original native scope")
    public=stage["public_branch"]
    require(public=="feature/"+key.lower()+"-"+stage["head"][:12],"original public branch")
    identity={k:stage[k] for k in ("issue_id","run_id","repository","branch","public_branch","base","head","tree","paths")}
    operation_key=fingerprint(dict(identity,target="test"))
    # 35 characters, inside the incumbent documented 1–38 bound. Full
    # operation hash and every original identity field remain unchanged.
    # Legacy IDs may only come from exact existing immutable owner receipts.
    operation_id="uif-"+operation_key[:26]+"-test"
    if retained_operation_id is not None:
        legacy=key.lower()+"-"+stage["head"][:12]+"-"+operation_key[:12]+"-test"
        require(retained_operation_id in (operation_id,legacy),"retained operation identity differs")
        operation_id=retained_operation_id
    run=dict(action="run",project=PROJECT,source_branch=public,expected_commit=stage["head"],
             target="test",operation_id=operation_id,install_locked=True)
    request=dict(identity=identity,operation_key=operation_key,operation_id=operation_id,
                wrapper_job_id=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+operation_key)),
                host_job_id="pc1-offmenu-"+operation_id,run=run,
                status=dict(action="status",project=PROJECT,operation_id=operation_id))
    # Native Go and incumbent v4 already bind the nine-field operation hash.
    # Keep the source authority projection separately in the owner reservation.
    if scoped is not None:request["authority"]=stage["owner_source_projection"]
    return request


def wrapper_args(request,action):
    args=dict(action=action,original=request["identity"],operation_id=request["operation_id"])
    if "authority" in request:
        verify_projection(request["identity"],request["authority"])
        args["authority"]=request["authority"]
    if "continuation" in request:args["continuation"]=request["continuation"]
    return args


def _record(path,value):
    require(path.parent.resolve()==path.parent and path.parent.is_dir(),"owner private receipt root")
    info=path.parent.stat()
    require(info.st_uid==os.geteuid() and not(info.st_mode&0o077),"owner receipt permissions")
    raw=json.dumps(value,sort_keys=True,separators=(",",":")).encode()+b"\n"
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    dfd=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
    try:os.fsync(dfd)
    finally:os.close(dfd)


def _retained(path):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid()
            and info.st_nlink==1 and not(info.st_mode&0o077) and 0<info.st_size<=MAX,"private original receipt")
    return json.loads(path.read_bytes())


def retained_request(stage,path):
    """Choose a fresh bounded ID unless an exact prior immutable RUN exists."""
    current=request_for(stage)
    if path.exists() or path.is_symlink():
        saved=_retained(path)
        expected=request_for(stage,retained_operation_id=saved["operation_id"])
        require(saved==expected,"original validation identity changed")
        return expected
    return current


def launch_or_observe(stage, receipt_root, transport):
    """Use the current authorized Windmill API from trusted owner context only.

    transport.run_script(path,args,job_id=...) returns the actual wrapper UUID. An unknown
    submit outcome leaves the durable reservation; the next call only uses
    status(original). Never use the historical broad root credential.
    """
    request=request_for(stage)
    path=Path(receipt_root)/("offmenu-validation-"+request["operation_key"]+".json")
    request=retained_request(stage,path)
    def reconcile():
        require(_retained(path)==request,"original validation identity changed")
        # A 404 or lost reply is not evidence that RUN was unsent. Read the
        # exact reserved wrapper first, never replay it or start a new RUN.
        outer=transport.get_job(request["wrapper_job_id"],path=WRAPPER)
        if outer.get("status")=="pending":return None
        require(outer.get("status")=="success"
                and outer["args"]==wrapper_args(request,"run"),
                "original validation run readback differs")
        result=outer["result"]
        require(result.get("version")=="offmenu-native-validation/1"
                and result.get("operation_id")==request["operation_id"] and result.get("action")=="run"
                and uuid(result.get("project_checks_job_id")),"original run child unavailable")
        child=transport.get_job(result["project_checks_job_id"],path=SCRIPT,parent=request["wrapper_job_id"])
        if child.get("status")=="pending":return None
        require(child.get("status")=="success" and child["args"]==request["run"],
                "original project-checks run differs")
        return transport.run_script(WRAPPER,wrapper_args(request,"status"))
    if path.exists() or path.is_symlink():return reconcile()
    try:_record(path,request)
    except FileExistsError:return reconcile()
    return transport.run_script(WRAPPER,wrapper_args(request,"run"),
                                job_id=request["wrapper_job_id"])


def _object(value):
    if isinstance(value,str):
        require(len(value)<=MAX,"owner observation extent")
        value=json.loads(value)
    require(isinstance(value,dict),"owner observation schema")
    return value


def _job(job):
    job=_object(job)
    return _object(job.get("run",job))


def terminal_readback(request, wrapper_job, inner_job):
    """Consume exact authenticated get_run results, not model text."""
    outer=_job(wrapper_job);child=_job(inner_job)
    require(outer["path"]==SCRIPT and outer["status"]=="success" and uuid(outer["job_id"])
            and _object(outer["args"]) in (request["run"],request["status"]),
            "foreign project-checks wrapper")
    mapped=_object(outer["result"])
    require(mapped.get("version")=="project-checks/1" and mapped.get("project")==PROJECT
            and mapped.get("transport")==INNER and mapped.get("operation_id")==request["operation_id"]
            and mapped.get("host_job_id")==request["host_job_id"] and mapped.get("windmill_job_id")==child["job_id"],
            "foreign host operation")
    # Wrapper success by itself says nothing about the host operation. Require
    # the child's status readback of the exact original; running/unknown holds.
    require(child["path"]==INNER and child["status"]=="success" and uuid(child["job_id"])
            and _object(child["args"])=={"action":"status","job_id":request["host_job_id"]},
            "original terminal status job required")
    host=_object(child["result"])
    unit="uif-foo-"+sha(request["host_job_id"].encode())+".service"
    require(host.get("unit")==unit and host.get("job_id")==request["host_job_id"]
            and host.get("status")=="succeeded" and type(host.get("exit_code")) is int
            and host["exit_code"]==0 and host.get("output_truncated") is False,
            "host result incomplete or failed")
    body=_object(host["output"])
    identity=body["identity"];expected=request["identity"]
    require(body.get("version")=="project-checks/1" and body.get("status")=="passed"
            and identity["repository"]==REPO and identity["branch"]==expected["public_branch"]
            and identity["commit"]==expected["head"] and identity["tree"]==expected["tree"]
            and body["target"]=="test" and body["clean_checkout"] is True
            and body["base_checkout_verified_clean"] is True and body["production_deployed"] is False,
            "wrong source or target")
    steps=body["steps"]
    require([step["argv"] for step in steps]==COMMANDS and all(
            type(s.get("exit_code")) is int and s["exit_code"]==0 and s["timed_out"] is False
            and s["output_limit_exceeded"] is False and hexsha(s["log_sha256"],64) for s in steps),
            "actual required tests did not pass")
    env=body["environment"]
    require(env.get("node")=="v24.22.3" and env.get("npm")=="11.19.1",
            "existing pinned check toolchain drift")
    return dict(body=body,host=host,wrapper_id=outer["job_id"],child_id=child["job_id"],
                receipt_sha256=fingerprint(host))


def terminal_readback_scoped(request, scoped_job, wrapper_job, inner_job):
    """Require the authenticated fixed-scope wrapper's actual child identity."""
    outer=_job(scoped_job);middle=_job(wrapper_job)
    require(outer["path"]==WRAPPER and outer["status"]=="success" and uuid(outer["job_id"]),
            "wrong fixed validation wrapper")
    args=_object(outer["args"])
    require(args==wrapper_args(request,"status"),
            "original fixed status wrapper required")
    mapping=_object(outer["result"])
    require(mapping==dict(version="offmenu-native-validation/1",operation_id=request["operation_id"],
                          project_checks_job_id=middle["job_id"],action="status"),
            "foreign fixed wrapper child")
    return terminal_readback(request,wrapper_job,inner_job)


def local_source_readback(request, terminal, *, unit_identity, root=ROOT, command=subprocess.check_output):
    """Read actual terminal unit/source state through the existing Foo user.

    No privileged command, file write or environment credential. The deployed
    helper does not itself certify child cleanup or post-run clean source.
    """
    op=request["operation_id"]
    require(bool(re.fullmatch(r"uif-(?:[a-f0-9]{26}|[0-9]+-[a-f0-9]{12}-[a-f0-9]{12})-test",op)),"operation identity")
    root=Path(root)
    path=root/("offmenu-"+op)/"work/source"
    require(path.resolve()==path and path.is_dir(),"original isolated source unavailable")
    env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null",
         "GIT_OPTIONAL_LOCKS":"0"}
    def git(*args):
        return command(["/usr/bin/git","--no-replace-objects","-C",str(path),*args],env=env,timeout=5)
    expected=request["identity"]
    require(git("rev-parse","HEAD").decode().strip()==expected["head"]
            and git("rev-parse","HEAD^{tree}").decode().strip()==expected["tree"]
            and not git("status","--porcelain","--untracked-files=all"),
            "post-run original source changed")
    outputs={}
    for relative in expected["paths"]:
        raw=git("show","HEAD:"+relative)
        file=path/relative
        require(file.resolve()==file and file.is_file() and raw==file.read_bytes(),"original source output mismatch")
        outputs[relative]=sha(raw)
    committed=git("show","HEAD:package-lock.json")
    lock=path/"package-lock.json";installed=path/"node_modules/.package-lock.json"
    require(lock.resolve()==lock and installed.resolve()==installed and lock.is_file() and installed.is_file()
            and lock.read_bytes()==committed,"original locked dependency readback unavailable")
    # This identifies exact committed lock and actual npm installation lock
    # observed after the successful npm ci, not a claim of arbitrary dependency
    # byte-level verification or coverage of optional platform packages.
    json.loads(committed);json.loads(installed.read_bytes())
    units=[terminal["host"]["unit"]]+["morgan-check-"+sha(("offmenu-"+op+str(i)).encode())[:24]+".service"
                                   for i in range(len(COMMANDS))]
    # Historical unit-name formula is corroborated by the incumbent owner
    # receipts. The actual current helper/admission must establish the same
    # original units; querying arbitrary absent names is not cleanup evidence.
    require(isinstance(unit_identity,dict) and unit_identity.get("units")==units
            and unit_identity.get("source") in ("original-admission-readback","current-deployed-source-review")
            and hexsha(unit_identity.get("evidence_sha256"),64),
            "actual original child unit identity unverified")
    cleanup={}
    for unit in units:
        raw=command(["/usr/bin/systemctl","show",unit,"-p","Id","-p","LoadState","-p","ActiveState",
            "-p","SubState","-p","MainPID","-p","ControlPID","-p","Result"],env=env,timeout=5).decode()
        fields=dict(x.split("=",1) for x in raw.splitlines() if "=" in x)
        require(fields["Id"]==unit and fields["MainPID"]=="0" and fields["ControlPID"]=="0"
                and fields["ActiveState"]=="inactive" and fields["SubState"]=="dead"
                and fields["Result"]=="success","original child cleanup unverified")
        cleanup[unit]=fields
    return dict(outputs=outputs,dependencies_sha256=fingerprint(dict(source_lock=sha(committed),
                installed_lock=sha(installed.read_bytes()))),source_clone_after=dict(head=expected["head"],
                tree=expected["tree"],clean=True),cleanup=cleanup,cleanup_identity_sha256=unit_identity["evidence_sha256"],child_tree_gone=True)


def validation_receipt(request, terminal, readback, *, policy_sha256,capacity_policy_sha256,implementation_actors):
    """Map verified owner facts to the existing v4 validation receipt.

    Semantic review must independently bind this receipt's fingerprint. This
    receipt never supplies independent review or full issue acceptance.
    """
    expected=request["identity"]
    require(VALIDATOR not in implementation_actors and all(hexsha(x,64) for x in (policy_sha256,capacity_policy_sha256,
            readback["dependencies_sha256"])) and readback["child_tree_gone"] is True
            and readback["source_clone_after"]==dict(head=expected["head"],tree=expected["tree"],clean=True),
            "independent validation identity")
    return dict(operation_key=request["operation_key"],status="succeeded",head=expected["head"],
        base=expected["base"],tree=expected["tree"],branch=expected["public_branch"],repository=REPO,
        source_paths=expected["paths"],outputs=readback["outputs"],policy_sha256=policy_sha256,
        capacity_policy_sha256=capacity_policy_sha256,route="windmill",child_tree_gone=True,
        reconcile_required=False,validator_revision=expected["base"],independent=True,executor_actor=VALIDATOR,
        evidence_id=terminal["child_id"],windmill_job_id=terminal["child_id"],
        environment_sha256=fingerprint(terminal["body"]["environment"]),dependencies_sha256=readback["dependencies_sha256"],
        checks=[dict(id="source-"+str(i),argv=step["argv"],required=True,status="succeeded",exit_code=0,
                     skipped=False,log_sha256=step["log_sha256"]) for i,step in enumerate(terminal["body"]["steps"])],
        original_receipt_sha256=terminal["receipt_sha256"],source_clone_after_clean=True,
        cleanup_readback=readback["cleanup"],cleanup_identity_sha256=readback["cleanup_identity_sha256"],coverage_limit="Exact original npm ci and web source tests; no release or live product acceptance.")
