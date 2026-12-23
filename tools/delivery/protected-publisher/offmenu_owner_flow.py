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
    fingerprint,sha,wrapper_args,retained_request)
from offmenu_review_receipt import review_input,review_receipt
from offmenu_owner import original_observation,run_owner,prepare_original_pr
from offmenu_source_authority import project_original, REPO as OFFMENU_REPO, URL as OFFMENU_URL, ISSUE, hexsha


def _submitted(job, expected, action):
    require(job["status"]=="success" and job["args"]==wrapper_args(expected,action),"exact original wrapper result")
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
    request=retained_request(stage,original_path)
    if terminal_path.exists():
        require(_retained(original_path)==request,"retained validator original differs")
        receipt=_retained(terminal_path)
        review_input(stage,receipt)
        require(receipt["policy_sha256"]==policy_sha256
                and receipt["capacity_policy_sha256"]==capacity_policy_sha256,
                "retained original policy differs")
        return receipt
    if _reserve(original_path,request):
        transport.run_script(WRAPPER,wrapper_args(request,"run"),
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
        transport.run_script(WRAPPER,wrapper_args(request,"status"),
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
    identity=unit_identity(request,terminal) if callable(unit_identity) else unit_identity
    readback=source_readback(request,terminal,unit_identity=identity)
    v=validation_receipt(request,terminal,readback,policy_sha256=policy_sha256,
                         capacity_policy_sha256=capacity_policy_sha256,
                         implementation_actors=implementation_actors)
    _reserve(terminal_path,v)
    return v


def project_ordinary_stage(stage,original,fresh):
    """Existing protected owner only: never trust a worker-authored projection."""
    require("owner_source_projection" not in stage,"original source stage already carries authority")
    require(stage.get("repository") in (OFFMENU_REPO,OFFMENU_URL)
            and isinstance(stage.get("identifier"),str) and ISSUE.fullmatch(stage["identifier"])
            and hexsha(stage.get("head")),"original native OffMenu identity")
    public="feature/"+stage["identifier"].lower()+"-"+stage["head"][:12]
    require(stage.get("public_branch",public)==public,"original public PR branch differs")
    stage=dict(stage,repository=OFFMENU_REPO,public_branch=public)
    return dict(stage,owner_source_projection=project_original(stage,original,fresh))


def begin_ordinary_validation(stage,original,fresh,root,validator,publisher,*,check_scope,linear_read,receiver,
                              policy_sha256,capacity_policy_sha256,implementation_actors,unit_identity,
                              source_readback=local_source_readback):
    """One existing publisher-owned pre-review continuation; no new scheduler.

    The caller has independently observed the original native stage and fresh
    existing owner authority; only this projection enters the private owner
    reservation and fixed scoped validator. Existing Controller settlement is
    separate after native independent review. No merge, Done or fake review.
    """
    authorized=project_ordinary_stage(stage,original,fresh)
    root=Path(root)
    require(str(root)==original["route"]["owner_validation_root"],"existing owner validation namespace")
    # Existing protected publisher custody and exact canonical open PR readback
    # must succeed before any original validation launch. Re-entry returns the
    # same PR; an unknown GitHub effect is never replaced by another original.
    pr=prepare_original_pr(authorized,publisher,check_scope=check_scope,linear_read=linear_read,receiver=receiver)
    request=request_for(authorized)
    retained=root/("offmenu-prepared-"+request["operation_key"]+".json")
    _reserve(retained,dict(operation_key=request["operation_key"],original=request["identity"],
                           authority=request["authority"],pr=pr))
    receipt=validation_step(authorized,root,validator,policy_sha256=policy_sha256,
        capacity_policy_sha256=capacity_policy_sha256,implementation_actors=implementation_actors,
        unit_identity=unit_identity,source_readback=source_readback)
    return dict(status="awaiting-independent-review" if receipt is not None else "validation-pending",
                pr=pr,stage=authorized,validation=receipt)


def review_stage_input(stage,validation):
    """Exact input to existing native review. Never a prevalidation approval."""
    sanitized=review_input(stage,validation)
    return dict(validation_receipt_sha256=sanitized["validation_receipt_sha256"],
                validation_input_sha256=fingerprint(sanitized),validation_input=sanitized)


def settle_reviewed_original(runtime,stage,owner_material,validation,history,pinned,verdict_raw,
                            *,api,linear_read,complete_issue,receiver,complete_issue_owns_custody=False):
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
    options=dict(api=api,linear_read=linear_read,complete_issue=complete_issue,receiver=receiver)
    if complete_issue_owns_custody:
        options["complete_issue_owns_custody"]=True
    return run_owner(runtime,stage,dict(path=str(path),sha256=sha(path.read_bytes())),**options)
