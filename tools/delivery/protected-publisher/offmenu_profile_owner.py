"""Versioned, bounded OffMenu non-web owner validation adapter (source only).

Uses the incumbent protected owner and exactly the existing fixed Windmill
wrapper/child transport. Does not enable a route or install a runtime itself.
Web v1 requests/receipts/status/generation are deliberately untouched.
"""
import base64
import copy
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from uuid import NAMESPACE_URL,uuid5
from offmenu_validation import _record,_retained,_job,_object,uuid,sha,hexsha
from offmenu_profile_child import verify_runtime
from offmenu_validation_profiles import (
    PROFILE_TARGET,WRAPPER,SCRIPT,INNER,VALIDATOR,REPO,known_environment,
    fingerprint,need,request_for_profile,wrapper_profile_args,verify_profile_child_wire,
)

def status_uuid(key,sequence):
    need(type(sequence) is int and 0<=sequence<10000 and hexsha(key,64),"bounded original status sequence")
    return str(uuid5(NAMESPACE_URL,"uif:offmenu-validation-profile:status:"+key+":"+str(sequence)))

def _reserve(path,value):
    if path.exists() or path.is_symlink():
        need(_retained(path)==value,"retained nonweb original differs")
        return False
    try:_record(path,value)
    except FileExistsError:
        need(_retained(path)==value,"retained nonweb original changed")
        return False
    return True

def wrapper_profile_observation(request,action,outer,middle):
    """Exact authenticated get_job results; no model-supplied receipt."""
    outer=_job(outer);middle=_job(middle)
    need(outer["path"]==WRAPPER and outer["status"]=="success" and uuid(outer["job_id"])
         and outer["args"]==wrapper_profile_args(request,action),"exact nonweb wrapper original")
    if action=="run":
        need(outer["job_id"]==request["wrapper_job_id"],"reserved nonweb RUN UUID differs")
    output=_object(outer["result"])
    need(output["version"]=="offmenu-native-validation/2" and output["operation_id"]==request["operation_id"]
         and output["operation_key"]==request["operation_key"] and output["action"]==action
         and output["project_checks_job_id"]==middle["job_id"] and uuid(middle["job_id"]),"nonweb child mapping differs")
    need(middle["path"]==SCRIPT and middle["status"]=="success" and middle["args"]==request[action],"exact nonweb child request differs")
    mapped=_object(middle["result"])
    need(mapped["version"]=="project-checks/2" and mapped["project"]=="offmenu" and mapped["transport"]==INNER
         and mapped["operation_id"]==request["operation_id"] and mapped["operation_key"]==request["operation_key"]
         and mapped["host_job_id"]==request["host_job_id"] and uuid(mapped["windmill_job_id"]),"exact nonweb host operation differs")
    return mapped

def terminal_profile_readback(request,outer,middle,inner):
    """Require actual exact source/profile/command/environment receipt."""
    mapped=wrapper_profile_observation(request,"status",outer,middle)
    inner=_job(inner)
    need(inner["path"]==INNER and inner["status"]=="success" and inner["job_id"]==mapped["windmill_job_id"]
         and inner["args"]==dict(action="status",job_id=request["host_job_id"]),"exact nonweb terminal status child")
    host=_object(inner["result"])
    unit="uif-foo-"+sha(request["host_job_id"].encode())+".service"
    need(host.get("unit")==unit and host.get("job_id")==request["host_job_id"] and host.get("status")=="succeeded"
         and type(host.get("exit_code")) is int and host["exit_code"]==0 and host.get("output_truncated") is False,"nonweb original host result incomplete")
    body=_object(host["output"]); original=request["identity"];selection=request["selection"]
    identity=body["identity"]
    need(body.get("version")=="project-checks/2" and body.get("status")=="passed"
         and body.get("target")==PROFILE_TARGET and body.get("operation_key")==request["operation_key"]
         and body.get("profile_selection")==selection
         and identity==dict(repository=REPO,branch=original["public_branch"],commit=original["head"],tree=original["tree"])
         and body.get("clean_checkout") is True and body.get("base_checkout_verified_clean") is True
         and body.get("production_deployed") is False,"exact nonweb source/profile receipt differs")
    environment=verify_runtime(body["environment"],selection)
    setup=body.get("setup_steps")
    need(type(setup) is list and len(setup)==1 and type(setup[0].get("exit_code")) is int and setup[0]["exit_code"]==0
         and setup[0].get("timed_out") is False and setup[0].get("output_limit_exceeded") is False
         and hexsha(setup[0].get("log_sha256"),64) and hexsha(body.get("runtime_receipt_sha256"),64),"actual owner offline setup receipt unavailable")
    steps=body["steps"]
    need(type(steps) is list and [s["argv"] for s in steps]==request["commands"] and all(type(s.get("exit_code")) is int and s["exit_code"]==0
         and s.get("timed_out") is False and s.get("output_limit_exceeded") is False
         and hexsha(s.get("log_sha256"),64) for s in steps),"actual fixed nonweb checks failed")
    return dict(body=body,host=host,child_id=inner["job_id"],receipt_sha256=fingerprint(host))

def profile_validation_receipt(request,terminal,readback,*,policy_sha256,capacity_policy_sha256,implementation_actors):
    """Consume independently read actual source/artifacts/child cleanup.

    The existing owner must produce this readback with its reviewed fixed
    local helper/OS observation. Body self-assertions cannot replace it.
    """
    original=request["identity"]; selection=request["selection"]; body=terminal["body"]; environment=body["environment"]
    need(VALIDATOR not in implementation_actors and all(hexsha(x,64) for x in (policy_sha256,capacity_policy_sha256,readback["dependencies_sha256"],
         readback["cleanup_identity_sha256"],readback["runtime_proof_sha256"],readback["environment_observation_sha256"],readback["installed_dependency_sha256"]))
         and readback["dependencies_sha256"]==environment["dependencies_sha256"]
         and readback["runtime_proof_sha256"]==environment["runtime_proof_sha256"]
         and readback["environment_observation_sha256"]==fingerprint(environment)
         and readback["test_blob_sha1"]==selection["test_blob_sha1"]
         and readback["source_clone_after"]==dict(head=original["head"],tree=original["tree"],clean=True)
         and readback["child_tree_gone"] is True and type(readback["cleanup"]) is dict and terminal["host"]["unit"] in readback["cleanup"]
         and all(type(row) is dict and row.get("Id")==unit and row.get("MainPID")==row.get("ControlPID")=="0"
                 and row.get("ActiveState")=="inactive" and row.get("SubState")=="dead" and row.get("Result")=="success"
                 for unit,row in readback["cleanup"].items())
         and set(readback["outputs"])==set(original["paths"]) and all(hexsha(h,64) for h in readback["outputs"].values()),
         "independently observed nonweb source/runtime/cleanup proof differs")
    # Incumbent Controller v4 consumes same fields and fingerprints complete
    # receipt, with exact variable check list; no new acceptance policy.
    return dict(version="offmenu-validation-receipt/v2",operation_key=request["operation_key"],status="succeeded",
        head=original["head"],base=original["base"],tree=original["tree"],branch=original["public_branch"],repository=REPO,
        source_paths=original["paths"],outputs=readback["outputs"],policy_sha256=policy_sha256,
        capacity_policy_sha256=capacity_policy_sha256,route="windmill",child_tree_gone=True,
        reconcile_required=False,validator_revision=original["base"],independent=True,executor_actor=VALIDATOR,
        evidence_id=terminal["child_id"],windmill_job_id=terminal["child_id"],
        environment_sha256=selection["environment_sha256"],environment_observation_sha256=readback["environment_observation_sha256"],
        runtime_proof_sha256=readback["runtime_proof_sha256"],dependencies_sha256=readback["dependencies_sha256"],installed_dependency_sha256=readback["installed_dependency_sha256"],
        profile_selection=copy.deepcopy(selection),
        checks=[dict(id="source-"+str(i),argv=s["argv"],required=True,status="succeeded",exit_code=0,skipped=False,log_sha256=s["log_sha256"]) for i,s in enumerate(body["steps"])],
        original_receipt_sha256=terminal["receipt_sha256"],source_clone_after_clean=True,
        cleanup_readback=readback["cleanup"],cleanup_identity_sha256=readback["cleanup_identity_sha256"],
        coverage_limit="Exact owner-selected fixed nonweb source validation; no release or live product acceptance.")

def profile_review_input(request,validation):
    """Exact bounded v2 post-validation reviewer projection; no old v1 reuse."""
    original=request["identity"];selection=request["selection"]
    need(validation["version"]=="offmenu-validation-receipt/v2" and validation["operation_key"]==request["operation_key"]
         and validation["profile_selection"]==selection and validation["environment_sha256"]==selection["environment_sha256"]
         and validation["status"]=="succeeded" and all(validation[k]==original[k] for k in ("head","base","tree"))
         and validation["repository"]==original["repository"] and validation["branch"]==original["public_branch"]
         and validation["source_paths"]==original["paths"] and set(validation["outputs"])==set(original["paths"])
         and all(hexsha(h,64) for h in validation["outputs"].values()) and validation["route"]=="windmill"
         and validation["executor_actor"]==VALIDATOR and validation["independent"] is True
         and validation["child_tree_gone"] is True and validation["source_clone_after_clean"] is True
         and validation["reconcile_required"] is False,"exact v2 review source/validator proof differs")
    keys=("operation_key","outputs","environment_sha256","environment_observation_sha256","runtime_proof_sha256","dependencies_sha256","installed_dependency_sha256",
          "original_receipt_sha256","cleanup_identity_sha256","policy_sha256","capacity_policy_sha256")
    result={k:validation[k] for k in keys}
    need(all(hexsha(result[k],64) for k in keys if k!="outputs"),"v2 reviewer evidence digests")
    checks=validation["checks"]
    need(type(checks) is list and [c["argv"] for c in checks]==request["commands"]
         and all(c["required"] is True and c["status"]=="succeeded" and type(c["exit_code"]) is int and c["exit_code"]==0
                 and c["skipped"] is False and hexsha(c["log_sha256"],64) for c in checks),"actual v2 fixed validation checks")
    result.update(version="offmenu-post-validation/v2",original=copy.deepcopy(original),profile_selection=copy.deepcopy(selection),
                  validation_receipt_sha256=fingerprint(validation),
                  checks=[{k:c[k] for k in ("id","argv","required","status","exit_code","log_sha256")} for c in checks],
                  source_clean=True,child_tree_gone=True,coverage="Exact owner-selected fixed nonweb source validation; no product or release acceptance.")
    return result

def local_profile_source_readback(request,terminal,*,unit_identity,root=Path("/var/lib/morgan-project-checks"),command=subprocess.check_output):
    """Existing Foo owner local readback; no privileged action or credentials.

    Actual helper receipt hash is retained outside task-writable work by the
    incumbent root host. Independent owner re-reads that exact work copy,
    selected test blobs, installed dependency closure, source and child units.
    """
    op=request["operation_id"];selection=request["selection"];original=request["identity"]
    need(bool(re.fullmatch(r"uif-[a-f0-9]{26}-v2",op)),"fixed v2 original operation path")
    work=Path(root)/("offmenu-"+op)/"work";source=work/"source"
    need(source.resolve()==source and source.is_dir(),"actual isolated profile source unavailable")
    env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_OPTIONAL_LOCKS":"0","GIT_ALLOW_PROTOCOL":"file","GIT_NO_LAZY_FETCH":"1"}
    def git(*args):return command(["/usr/bin/git","--no-replace-objects","-C",str(source),*args],env=env,timeout=5)
    need(git("rev-parse","HEAD").decode().strip()==original["head"] and git("rev-parse","HEAD^{tree}").decode().strip()==original["tree"]
         and not git("status","--porcelain","--untracked-files=all"),"actual post-validation profile source changed")
    outputs={};test_blobs={}
    for rel in sorted(set(original["paths"])|set(selection["test_paths"])):
        data=git("show","HEAD:"+rel);file=source/rel
        need(file.resolve()==file and file.is_file() and data==file.read_bytes(),"actual profile source/test bytes differ")
        if rel in original["paths"]:outputs[rel]=sha(data)
        if rel in selection["test_paths"]:
            test_blobs[rel]=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    need(test_blobs==selection["test_blob_sha1"],"actual selected test blobs differ")
    receipt_path=work/"offmenu-profile-runtime.json"
    need(receipt_path.resolve()==receipt_path,"actual runtime receipt path escaped")
    fd=os.open(receipt_path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as file:
        st=os.fstat(file.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and st.st_nlink==1
             and not st.st_mode&0o077 and 0<st.st_size<=262144,"actual private runtime receipt shape")
        raw=file.read(262145);after=os.fstat(file.fileno())
        need(os.path.samestat(st,after) and st.st_size==len(raw)==after.st_size and st.st_mtime_ns==after.st_mtime_ns
             and sha(raw)==terminal["body"]["runtime_receipt_sha256"],"actual protected setup receipt changed")
    observed=json.loads(raw);runtime=verify_runtime(observed["runtime"],selection)
    need(runtime==terminal["body"]["environment"] and fingerprint(observed["proof"])==runtime["dependencies_sha256"]
         and fingerprint(dict(proof=observed["proof"],steps=observed["setup_steps"]))==runtime["runtime_proof_sha256"],"actual runtime observation differs")
    # Exact owner setup argv derived from the fixed operation root; no
    # command supplied by model/issue is ever executed by this reader.
    expected=["python3",str(work.parent/"profile-artifacts/offmenu_nonweb_runtime.py"),str(work),str(work.parent/"profile-artifacts"),selection["profile"],selection["environment_sha256"]]
    if selection["profile"]!="python-affected":expected.append(str(work.parent/"toolchain/node-v24.22.3-linux-x64"))
    need(terminal["body"]["setup_steps"][0]["argv"]==expected,"actual fixed setup command differs")
    if selection["profile"]=="python-affected":
        venv=work/"profile-venv";site=venv/"lib/python3.12/site-packages"
        need(venv.resolve()==venv and site.is_dir(),"actual private Python runtime absent")
        # Read only exact pinned metadata/RECORDs, never import project code.
        root_lock=work.parent/"profile-artifacts/offmenu-nonweb-artifact-lock.json"
        need(root_lock.resolve()==root_lock and root_lock.is_file(),"actual staged artifact lock path")
        lockraw=root_lock.read_bytes()
        need(sha(lockraw)=="44db740b570ea691624f0aef634988d3aee0d513ca2457bd9c42184944f60b0b","actual staged artifact lock differs")
        variants=json.loads(lockraw)["python_variants"]
        selected=[v for v in variants.values() if v["environment_sha256"]==selection["environment_sha256"]]
        need(len(selected)==1,"exact selected Python variant")
        expected_versions={name:x["version"] for name,x in selected[0]["wheels"].items()};verified={}
        for dist in metadata.distributions(path=[str(site)]):
            name=dist.metadata["Name"].lower().replace("_","-")
            if name not in expected_versions:continue
            need(dist.version==expected_versions[name] and dist.files is not None,"actual Python installed pin differs")
            count=0
            for file in dist.files:
                if file.hash is None:continue
                path=Path(dist.locate_file(file)).resolve();need(venv in path.parents,"actual installed RECORD escaped")
                data=path.read_bytes();digest=base64.urlsafe_b64encode(hashlib.new(file.hash.mode,data).digest()).decode().rstrip("=")
                need(digest==file.hash.value and (file.size is None or file.size==len(data)),"actual post-validation RECORD bytes differ")
                count+=1
            need(count>0,"actual installed RECORD unavailable");verified[name]=dict(version=dist.version,hashed_record_files=count)
        installed_sha=sha(json.dumps(verified,indent=2,sort_keys=True).encode())
        need(set(verified)==set(expected_versions) and installed_sha==observed["proof"]["installed_record_sha256"],"actual post-validation Python closure differs")
    else:
        committed=git("show","HEAD:package-lock.json");lockfile=source/"package-lock.json";installed=source/"node_modules/.package-lock.json"
        need(lockfile.resolve()==lockfile and installed.resolve()==installed and lockfile.is_file() and installed.is_file()
             and lockfile.read_bytes()==committed and sha(committed)==observed["proof"]["source_lock_sha256"],"actual npm locked source differs")
        src=json.loads(committed)["packages"];iraw=installed.read_bytes();current=json.loads(iraw)["packages"]
        need(all(k in src and all(row.get(x)==src[k].get(x) for x in ("version","integrity")) for k,row in current.items() if k)
             and all(k in current or row.get("optional") is True for k,row in src.items() if k),"actual npm installed lock entries differ")
        installed_sha=sha(iraw)
    units=[terminal["host"]["unit"]]+["morgan-check-"+sha(("offmenu-"+op+str(i)).encode())[:24]+".service"
                                   for i in range(len(terminal["body"]["setup_steps"])+len(terminal["body"]["steps"]))]
    need(type(unit_identity) is dict and unit_identity.get("units")==units
         and unit_identity.get("source") in ("original-admission-readback","current-deployed-source-review")
         and hexsha(unit_identity.get("evidence_sha256"),64),"actual nonweb original child unit identity unverified")
    cleanup={}
    for unit in units:
        raw=command(["/usr/bin/systemctl","show",unit,"-p","Id","-p","LoadState","-p","ActiveState","-p","SubState","-p","MainPID","-p","ControlPID","-p","Result"],env=env,timeout=5).decode()
        row=dict(x.split("=",1) for x in raw.splitlines() if "=" in x)
        need(row.get("Id")==unit and row.get("MainPID")==row.get("ControlPID")=="0" and row.get("ActiveState")=="inactive" and row.get("SubState")=="dead" and row.get("Result")=="success","actual original child cleanup unavailable")
        cleanup[unit]=row
    return dict(outputs=outputs,test_blob_sha1=test_blobs,dependencies_sha256=runtime["dependencies_sha256"],installed_dependency_sha256=installed_sha,
                runtime_proof_sha256=runtime["runtime_proof_sha256"],environment_observation_sha256=fingerprint(runtime),
                source_clone_after=dict(head=original["head"],tree=original["tree"],clean=True),cleanup=cleanup,cleanup_identity_sha256=unit_identity["evidence_sha256"],child_tree_gone=True)

def validation_profile_step(request,root,transport,*,policy_sha256,capacity_policy_sha256,implementation_actors,source_readback):
    """Existing owner lifecycle, distinct v2 original IDs; never replay RUN.

    source_readback is existing protected owner observation of actual child
    unit cleanup, Git source/blob readback and qualified runtime receipt.
    This adapter is source-only until actual owner helper/route enrollment.
    """
    root=Path(root);key=request["operation_key"]
    original=root/f"offmenu-validation-{key}.json";receipt_path=root/f"offmenu-validation-{key}.receipt.json"
    if receipt_path.exists() or receipt_path.is_symlink():
        need(_retained(original)==request,"retained nonweb validator original changed")
        receipt=_retained(receipt_path);profile_review_input(request,receipt)
        need(receipt["policy_sha256"]==policy_sha256 and receipt["capacity_policy_sha256"]==capacity_policy_sha256,"retained nonweb policy differs")
        return receipt
    if _reserve(original,request):
        transport.run_script(WRAPPER,wrapper_profile_args(request,"run"),job_id=request["wrapper_job_id"])
        return None
    launch=transport.get_job(request["wrapper_job_id"],path=WRAPPER)
    if launch["status"]=="pending":return None
    need(launch["status"]=="success","original nonweb RUN remains unknown/failed; no replay")
    child_id=launch["result"]["project_checks_job_id"];need(uuid(child_id),"nonweb RUN child identity")
    middle=transport.get_job(child_id,path=SCRIPT,parent=request["wrapper_job_id"])
    if middle["status"]=="pending":return None
    wrapper_profile_observation(request,"run",launch,middle)
    sequence=0
    while sequence<10000:
        status_id=status_uuid(key,sequence);intent=root/f"offmenu-validation-{key}-status-{sequence}.json";observed=Path(str(intent)+".observed")
        record=dict(operation_key=key,sequence=sequence,job_id=status_id)
        if observed.exists() or observed.is_symlink():
            need(_retained(intent)==record and _retained(observed)==dict(record,host_status="running"),"retained nonweb prior status differs")
            sequence+=1;continue
        if _reserve(intent,record):
            transport.run_script(WRAPPER,wrapper_profile_args(request,"status"),job_id=status_id)
            return None
        status=transport.get_job(status_id,path=WRAPPER)
        if status["status"]=="pending":return None
        need(status["status"]=="success" and status["job_id"]==status_id,"nonweb status remains unknown/failed")
        mid_id=status["result"]["project_checks_job_id"];need(uuid(mid_id),"nonweb status child identity")
        middle=transport.get_job(mid_id,path=SCRIPT,parent=status_id)
        if middle["status"]=="pending":return None
        mapped=wrapper_profile_observation(request,"status",status,middle)
        inner=transport.get_job(mapped["windmill_job_id"],path=INNER,parent=middle["job_id"])
        if inner["status"]=="pending":return None
        need(inner["status"]=="success" and inner["args"]==dict(action="status",job_id=request["host_job_id"]),"nonweb host status arguments differ")
        host=inner["result"]
        if host.get("status")=="running":
            need(host.get("job_id")==request["host_job_id"],"nonweb running original differs")
            _reserve(observed,dict(record,host_status="running"))
            return None
        terminal=terminal_profile_readback(request,status,middle,inner)
        observed_source=source_readback(request,terminal)
        receipt=profile_validation_receipt(request,terminal,observed_source,policy_sha256=policy_sha256,
                      capacity_policy_sha256=capacity_policy_sha256,implementation_actors=implementation_actors)
        _reserve(receipt_path,receipt)
        return receipt
    need(False,"bounded original status sequence exhausted; retain custody")
