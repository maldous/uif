"""Fixed v2 child planner for incumbent project_checks host execution.

No job/scheduler, credentials or command transport. Existing authenticated
host supplies exact source checkout and verified installed runtime receipt;
only deterministic approved commands are returned to its existing executor.
"""
import hashlib
from pathlib import Path
import subprocess
from offmenu_validation_profiles import verify_profile_child_wire,known_environment,need,fingerprint,hexsha,PROFILE_TARGET,REPO

def observe_profile_checkout(source,wire,*,command=subprocess.check_output):
    """Actual existing isolated public checkout, no external requests."""
    source=Path(source)
    need(source.is_absolute() and source.resolve()==source and source.is_dir(),"fixed isolated child checkout")
    env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","GIT_CONFIG_GLOBAL":"/dev/null","GIT_CONFIG_NOSYSTEM":"1","GIT_OPTIONAL_LOCKS":"0","GIT_ALLOW_PROTOCOL":"file","GIT_NO_LAZY_FETCH":"1"}
    def git(*a):return command(["/usr/bin/git","--no-replace-objects","-C",str(source),*a],env=env,timeout=5)
    p=wire["projection"];selection=wire["selection"]
    head=git("rev-parse","HEAD").decode().strip();tree=git("rev-parse","HEAD^{tree}").decode().strip()
    need(head==p["head"] and tree==p["tree"] and not git("status","--porcelain","--untracked-files=all"),"actual original profile checkout changed")
    blobs={}
    for path in selection["test_paths"]:
        # Pure wire verifier performs canonical path and test class checks;
        # Git path is passed as exact argv, never shell or user input command.
        rows=git("ls-tree","-z","HEAD","--",path).split(b"\0")
        need(len(rows)==2 and not rows[-1],"selected test absent or ambiguous")
        meta,name=rows[0].split(b"\t",1);mode,kind,digest=meta.decode().split()
        local=source/path
        need(mode in ("100644","100755") and kind=="blob" and name.decode()==path and hexsha(digest,40)
             and local.resolve()==local and local.is_file(),"selected tracked test is not regular exact file")
        data=local.read_bytes()
        need(hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()==digest,"selected test checkout bytes differ")
        blobs[path]=digest
    return dict(head=head,tree=tree,test_blob_sha1=blobs)

def verify_runtime(runtime,selection):
    base={"profile","environment_sha256","runtime_proof_sha256","dependencies_sha256","network","uid","private_home","offline_artifacts"}
    fields=base|({"python","system_site_packages"} if selection["profile"]=="python-affected" else {"node","npm","lifecycle_scripts"})
    need(type(runtime) is dict and set(runtime)==fields and runtime.get("profile")==selection["profile"]
         and runtime.get("environment_sha256")==selection["environment_sha256"]
         and known_environment(selection["profile"],runtime["environment_sha256"])
         and hexsha(runtime.get("runtime_proof_sha256"),64) and hexsha(runtime.get("dependencies_sha256"),64)
         and runtime.get("network")==["lo"] and runtime.get("uid")==1000
         and runtime.get("private_home") is True and runtime.get("offline_artifacts") is True,
         "actual installed qualified fixed profile runtime unavailable")
    if selection["profile"]=="python-affected":
        need(runtime.get("python")=="Python 3.12.3" and runtime.get("system_site_packages") is False,"exact Python artifact runtime")
    else:
        need(runtime.get("node")=="v24.22.3" and runtime.get("npm")=="11.19.1"
             and runtime.get("lifecycle_scripts") is False,"exact Node artifact runtime")
    return runtime

def prepare_child_profile(wire,source,runtime,*,command=subprocess.check_output):
    selection=wire["selection"]
    # Structural proof first ensures no path outside scoped regular tests.
    verify_profile_child_wire(wire,trusted_head=wire["projection"]["head"],trusted_tree=wire["projection"]["tree"],
         tracked_test_blobs=selection["test_blob_sha1"],qualified_profile=selection["profile"],qualified_environment_sha256=selection["environment_sha256"])
    actual=observe_profile_checkout(source,wire,command=command)
    verify_runtime(runtime,selection)
    plan=verify_profile_child_wire(wire,trusted_head=actual["head"],trusted_tree=actual["tree"],
         tracked_test_blobs=actual["test_blob_sha1"],qualified_profile=runtime["profile"],qualified_environment_sha256=runtime["environment_sha256"])
    return plan

def execute_child_profile(wire,source,runtime,*,execute,command=subprocess.check_output):
    """Use one existing owner systemd executor with network=False only.

    execute(argv, network=False) returns its actual per-step receipt. The
    protected helper owns artifact setup/runtime readback separately; never
    accept arbitrary argv, shell, test paths or environment from the worker.
    """
    planned=prepare_child_profile(wire,source,runtime,command=command)
    p=wire["projection"];steps=[]
    for argv in planned["plan"]["commands"]:
        result=execute(list(argv),network=False)
        need(type(result) is dict and result.get("argv")==argv and type(result.get("exit_code")) is int
             and type(result.get("timed_out")) is bool and type(result.get("output_limit_exceeded")) is bool
             and hexsha(result.get("log_sha256"),64),"actual existing child step receipt unavailable")
        steps.append(result)
        if result["exit_code"]!=0 or result["timed_out"] or result["output_limit_exceeded"] or result.get("cleanup")=="uncertain":break
    passed=(len(steps)==len(planned["plan"]["commands"]) and all(s["exit_code"]==0 and not s["timed_out"] and not s["output_limit_exceeded"] and s.get("cleanup")!="uncertain" for s in steps))
    return dict(version="project-checks/2",status="passed" if passed else "failed",identity=dict(repository=REPO,branch=p["public_branch"],commit=p["head"],tree=p["tree"]),
                target=PROFILE_TARGET,operation_key=planned["operation_key"],profile_selection=wire["selection"],
                clean_checkout=True,base_checkout_verified_clean=True,production_deployed=False,environment=runtime,steps=steps)
