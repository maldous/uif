"""Existing protected owner continuation for validated OffMenu originals.

No schedule, authentication discovery or production invocation. Called under
the incumbent protected receiver's per-original custody. All effectful
callbacks are the trusted publisher's existing owner APIs; this module binds
the original validator operation, review material and Controller settlement.
"""
from pathlib import Path
from uuid import uuid5, NAMESPACE_URL
from offmenu_validation import (request_for, require, WRAPPER, SCRIPT, INNER, uuid,
    _record,_retained,terminal_readback_scoped,validation_receipt,local_source_readback,
    fingerprint,sha)
from offmenu_review_receipt import review_input,review_receipt
from offmenu_owner import original_observation,run_owner


def _submitted(job, expected, action):
    require(job["status"]=="success" and job["args"]==dict(action=action,original=expected["identity"],
            operation_id=expected["operation_id"]),"exact original wrapper result")
    result=job["result"]
    child=result.get("project_checks_job_id")
    require(result==dict(version="offmenu-native-validation/1",operation_id=expected["operation_id"],
                          project_checks_job_id=child,action=action) and uuid(child),
            "exact original child identity")
    return child


def _reserve(path,value):
    """True only for the process which durably creates the exact reservation."""
    if path.exists() or path.is_symlink():
        require(_retained(path)==value,"owner immutable reservation differs")
        return False
    try:
        _record(path,value)
        return True
    except FileExistsError:
        require(_retained(path)==value,"owner concurrent reservation differs")
        return False


def _status_path(root,key,sequence):
    return root/f"offmenu-validation-{key}-status-{sequence}.json"


def _status_id(key,sequence):
    return str(uuid5(NAMESPACE_URL,f"uif:offmenu-validation:status:{key}:{sequence}"))


def _observe_child(transport,parent,request,action):
    child_id=_submitted(parent,request,action)
    child=transport.get_job(child_id,path=SCRIPT,parent=parent["job_id"])
    if child["status"]=="pending":return None
    require(child["status"]=="success" and child["args"]==request[action],"exact project checks child")
    return child


def validation_step(stage,root,transport,*,policy_sha256,capacity_policy_sha256,
                    implementation_actors,unit_identity,source_readback=local_source_readback):
    """One bounded continuation; original RUN and each STATUS have durable IDs.

    Return pending on known in-flight job; an unreadable original remains
    held by the transport. Never reissue the RUN or an unknown status job.
    """
    request=request_for(stage);root=Path(root);key=request["operation_key"]
    terminal_path=root/f"offmenu-validation-{key}.receipt.json"
    original_path=root/f"offmenu-validation-{key}.json"
    if terminal_path.exists():
        require(_retained(original_path)==request,"retained validator original differs")
        receipt=_retained(terminal_path)
        review_input(stage,receipt)
        require(receipt["policy_sha256"]==policy_sha256
                and receipt["capacity_policy_sha256"]==capacity_policy_sha256,
                "retained original policy differs")
        return receipt
    if _reserve(original_path,request):
        transport.run_script(WRAPPER,dict(action="run",original=request["identity"],operation_id=request["operation_id"]),
                             job_id=request["wrapper_job_id"])
        return None
    launch=transport.get_job(request["wrapper_job_id"],path=WRAPPER)
    if launch["status"]=="pending":return None
    child=_observe_child(transport,launch,request,"run")
    if child is None:return None
    # A successful script submission is not host success; reconcile status
    # using the same host operation. Keep one original status job in flight.
    sequence=0
    # Retained status receipts carry exact parent UUID and known host state.
    # Replay no status submission after a lost acknowledgement.
    while True:
        status_id=_status_id(key,sequence)
        record=dict(operation_key=key,sequence=sequence,job_id=status_id)
        path=_status_path(root,key,sequence)
        completed=Path(str(path)+".observed")
        if completed.exists():
            previous=_retained(completed)
            require(previous==dict(record,host_status="running"),"retained prior status differs")
            require(_retained(path)==record,"retained prior status intent differs")
            sequence+=1
            continue
        break
    if _reserve(path,record):
        transport.run_script(WRAPPER,dict(action="status",original=request["identity"],operation_id=request["operation_id"]),
                             job_id=status_id)
        return None
    status=transport.get_job(status_id,path=WRAPPER)
    if status["status"]=="pending":return None
    middle=_observe_child(transport,status,request,"status")
    if middle is None:return None
    mapped=middle["result"]
    inner_id=mapped.get("windmill_job_id")
    require(mapped.get("version")=="project-checks/1" and mapped.get("project")=="offmenu"
            and mapped.get("transport")==INNER and mapped.get("operation_id")==request["operation_id"]
            and mapped.get("host_job_id")==request["host_job_id"] and uuid(inner_id),
            "exact status host operation")
    inner=transport.get_job(inner_id,path=INNER,parent=middle["job_id"])
    if inner["status"]=="pending":return None
    require(inner["status"]=="success" and inner["args"]==dict(action="status",job_id=request["host_job_id"]),
            "exact host status arguments")
    host=inner["result"]
    require(host.get("job_id")==request["host_job_id"],"foreign host status")
    if host.get("status")=="running":
        _reserve(completed,dict(record,host_status="running"))
        return None
    # Other states (including not_found and unknown) cannot authorize any
    # repeat. Terminal qualification retains all original host checks.
    terminal=terminal_readback_scoped(request,status,middle,inner)
    readback=source_readback(request,terminal,unit_identity=unit_identity)
    v=validation_receipt(request,terminal,readback,policy_sha256=policy_sha256,
                         capacity_policy_sha256=capacity_policy_sha256,
                         implementation_actors=implementation_actors)
    _reserve(terminal_path,v)
    return v


def review_stage_input(stage,validation):
    """Exact input to existing native review. Never a prevalidation approval."""
    sanitized=review_input(stage,validation)
    return dict(validation_receipt_sha256=sanitized["validation_receipt_sha256"],
                validation_input_sha256=fingerprint(sanitized),validation_input=sanitized)


def settle_reviewed_original(runtime,stage,owner_material,validation,history,pinned,verdict_raw,
                            *,api,linear_read,complete_issue,receiver):
    """Compose actual incumbent v4 owner qualification and existing Controller.

    owner_material is independently observed accepted policy/adoption and
    original PR evidence, not generated by a worker. Full issue acceptance
    is never synthesized: retain only the actual owner-supplied receipt.
    """
    require("validation" not in owner_material and "review" not in owner_material,
            "do not overwrite prior owner material")
    review=review_receipt(stage,validation,history,pinned,verdict_raw,
                          implementation_actors=owner_material["implementation_actors"])
    material=dict(owner_material,validation=validation,review=review)
    obs=original_observation(stage,material,api,linear_read)
    require(obs["github"]["head"]==stage["head"] and obs["github"]["base"]==stage["base"],
            "current original PR source changed")
    path=Path(runtime["claimRoot"])/("offmenu-reviewed-"+validation["operation_key"]+".json")
    _reserve(path,material)
    return run_owner(runtime,stage,dict(path=str(path),sha256=sha(path.read_bytes())),
                     api=api,linear_read=linear_read,complete_issue=complete_issue,receiver=receiver)
