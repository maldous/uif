"""Existing owner-only distinct validator attempt after exact no-test refusal.

No fetch, service calls or publication. The protected caller must supply
authenticated observations from the exact reserved original Windmill jobs.
The original logical operation, prepared PR, source and review wire stay fixed.
"""
from uuid import NAMESPACE_URL,uuid5
from offmenu_validation import (WRAPPER,SCRIPT,INNER,MAX,require,uuid,sha,fingerprint,hexsha,
                                wrapper_args,_object,request_for)
OLD_HASHES={WRAPPER:"f5deb8a374795097",SCRIPT:"2e00349136840dcb",INNER:"0328c4f464b29cce"}
HELPER_SHA="d5c17be409e307a736a15cd79f61fcc476b2e019ef5ecf30ece557c51668035e"
REPAIRED_PROJECT_CHECKS_HASH="11f4d4ab38fdd44e"
REPAIRED_WRAPPER_HASH="11852a63e3dcf6b6"
NODE="v24.22.3"
NPM="11.19.1"

def status0_id(key):
    return str(uuid5(NAMESPACE_URL,f"uif:offmenu-validation:status:{key}:0"))

def _wrapper(request,job,action,parent_id):
    require(job["job_id"]==parent_id and job["path"]==WRAPPER and job["status"]=="success"
            and job["args"]==wrapper_args(request,action),"retained refusal wrapper original")
    child=job["result"].get("project_checks_job_id")
    require(uuid(child) and job["result"]==dict(version="offmenu-native-validation/1",
            operation_id=request["operation_id"],project_checks_job_id=child,action=action),
            "retained refusal wrapper child identity")
    return child

def _middle(request,job,action,child_id):
    require(job["job_id"]==child_id and job["path"]==SCRIPT and job["status"]=="success"
            and job["args"]==request[action],"retained refusal project-checks child")
    mapped=job["result"];inner=mapped.get("windmill_job_id")
    require(mapped.get("version")=="project-checks/1" and mapped.get("project")=="offmenu"
            and mapped.get("transport")==INNER and mapped.get("operation_id")==request["operation_id"]
            and mapped.get("host_job_id")==request["host_job_id"] and uuid(inner),"retained refusal host identity")
    return inner

def prior_toolchain_refusal(stage,request,status_record,run,run_middle,status,status_middle,inner):
    """Only exact first status0 terminal setup refusal, not error/unknown.

    Later status sequences require their own explicit known-running history;
    the current recovery scope is the three observed initial status0 refusals.
    Transport must have independently verified all old generation parent/job
    identities before these normalized observations enter this function.
    """
    require("authority" in request and request==request_for(stage,retained_operation_id=request["operation_id"])
            and status_record==dict(operation_key=request["operation_key"],sequence=0,
                                    job_id=status0_id(request["operation_key"])),
            "retained refusal original status reservation")
    child=_wrapper(request,run,"run",request["wrapper_job_id"])
    _middle(request,run_middle,"run",child)
    child=_wrapper(request,status,"status",status_record["job_id"])
    inner_id=_middle(request,status_middle,"status",child)
    require(inner["job_id"]==inner_id and inner["path"]==INNER and inner["status"]=="success"
            and inner["args"]==dict(action="status",job_id=request["host_job_id"]),"retained refusal host observation")
    host=inner["result"];expected=request["identity"]
    unit="uif-foo-"+sha(request["host_job_id"].encode())+".service"
    require(host.get("unit")==unit and host.get("job_id")==request["host_job_id"]
            and host.get("status")=="succeeded" and type(host.get("exit_code")) is int and host["exit_code"]==0
            and host.get("output_truncated") is False,"retained refusal host outcome incomplete")
    body=_object(host["output"])
    require(body==dict(status="unavailable_toolchain",identity=dict(repository=expected["repository"],
            branch=expected["public_branch"],commit=expected["head"],tree=expected["tree"]),
            clean_checkout=True,required_node=NODE,required_npm=NPM),
            "not exact known toolchain refusal before tests")
    return dict(version=1,phase="original-validator-toolchain-refused-before-tests",
                request=request,status_record=status_record,script_hashes=dict(OLD_HASHES),
                run=run,run_middle=run_middle,status=status,status_middle=status_middle,inner=inner,
                host_sha256=fingerprint(host))

def make_toolchain_successor(stage,refusal,generation):
    """Produce distinct IDs without changing logical stage/receipt identity.
    Generation comes only from actual reviewed owner enrollment readback,
    never from model text or an external request.
    """
    require(refusal==prior_toolchain_refusal(stage,refusal["request"],refusal["status_record"],
                    refusal["run"],refusal["run_middle"],refusal["status"],refusal["status_middle"],refusal["inner"]),
            "retained toolchain refusal changed")
    if isinstance(generation,dict) and "wrapper_source_sha256" in generation:
        # New actual reviewed wrapper may retain the exact old v1 proof
        # behavior. The original helper and old refusal hashes are unchanged;
        # old v1 receipts keep their original generation verbatim.
        from offmenu_status_owner import _reviewed_wrapper_generation
        require(_reviewed_wrapper_generation(generation),"actual repaired enrolled wrapper generation unavailable")
    else:
        require(type(generation) is dict and set(generation)=={"helper_sha256","script_hashes","unit_source_review_sha256"}
                and generation["helper_sha256"]==HELPER_SHA and hexsha(generation["unit_source_review_sha256"],64)
                and set(generation["script_hashes"])==set(OLD_HASHES)
                and all(isinstance(v,str) and v for v in generation["script_hashes"].values())
                and generation["script_hashes"][WRAPPER]==REPAIRED_WRAPPER_HASH
                and generation["script_hashes"][SCRIPT]==REPAIRED_PROJECT_CHECKS_HASH
                and generation["script_hashes"][INNER]==OLD_HASHES[INNER],
                "actual repaired enrolled helper generation unavailable")
    original=refusal["request"];key=original["operation_key"]
    # The wrapper cannot embed its own future service revision hash; its
    # authenticated publisher enrollment still retains that exact revision.
    core=dict(version=1,logical_operation_key=key,prior_host_sha256=refusal["host_sha256"],
              prior_run_wrapper_job_id=original["wrapper_job_id"],prior_status_wrapper_job_id=refusal["status_record"]["job_id"],
              helper_sha256=HELPER_SHA,project_checks_hash=generation["script_hashes"][SCRIPT])
    attempt=fingerprint(core);op="uif-"+attempt[:26]+"-test"
    require(op!=original["operation_id"],"distinct validator operation ID")
    return dict(original,operation_id=op,wrapper_job_id=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+attempt)),
                host_job_id="pc1-offmenu-"+op,run=dict(original["run"],operation_id=op),
                status=dict(original["status"],operation_id=op),
                continuation=dict(core,attempt_key=attempt))

def successor_status_id(request,sequence):
    require(type(sequence) is int and sequence>=0,"successor status sequence")
    return str(uuid5(NAMESPACE_URL,f"uif:offmenu-validation:status:{request['continuation']['attempt_key']}:{sequence}"))
