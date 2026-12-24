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
from offmenu_toolchain_continuation import prior_toolchain_refusal,make_toolchain_successor,successor_status_id
# The existing protected entrypoint enrolls this private module directory
# only during its initial imports, then removes it from sys.path. Load the
# complete trusted status dependency while that exact source path is active;
# lazy imports during the historical prelude are not available under -I.
from offmenu_status_owner import (owner_observation_path,observe_status_only,_successor_generation,
                                  toolchain_status_successor,verify_status_successor_attempt,retained_status_only_candidate)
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


def _toolchain_successor(stage,root,transport,request,generation):
    """Reconcile old RUN/STATUS0 only. The known-refusal successor reservation
    is append-only; losing its submission acknowledgement can never rerun it."""
    key=request["operation_key"]
    original_path=root/f"offmenu-validation-{key}.json"
    old_status=_status_path(root,key,0)
    require(_retained(original_path)==request and old_status.exists(),
            "prior validation status not definitely retained")
    record=_retained(old_status)
    require(record==dict(operation_key=key,sequence=0,job_id=_status_id(key,0)),
            "prior validator status reservation differs")
    refusal_path=root/f"offmenu-validation-{key}.toolchain-refusal.json"
    owner_observation=owner_observation_path(root,key)
    if not (refusal_path.exists() or refusal_path.is_symlink()) and (owner_observation.exists() or owner_observation.is_symlink()):
        return toolchain_status_successor(stage,root,transport,request,record,generation)
    if refusal_path.exists() or refusal_path.is_symlink():
        proof=_retained(refusal_path)
        require(proof["request"]==request and proof["status_record"]==record,
                "retained prior toolchain refusal reservation differs")
        # make_toolchain_successor independently revalidates the full typed
        # old authenticated observation. No repeated external observations.
    else:
        def observe(job_id,action):
            outer=transport.get_prior_toolchain_job(job_id,path=WRAPPER)
            if outer["status"]=="pending":return None
            child=_submitted(outer,request,action)
            middle=transport.get_prior_toolchain_job(child,path=SCRIPT,parent=outer["job_id"])
            if middle["status"]=="pending":return None
            return outer,middle
        old=observe(request["wrapper_job_id"],"run")
        checked=observe(record["job_id"],"status")
        if old is None or checked is None:return None
        inner_id=checked[1]["result"].get("windmill_job_id")
        require(uuid(inner_id),"prior toolchain refusal host observation identity")
        inner=transport.get_prior_toolchain_job(inner_id,path=INNER,parent=checked[1]["job_id"])
        if inner["status"]=="pending":return None
        proof=prior_toolchain_refusal(stage,request,record,*old,*checked,inner)
        _reserve(refusal_path,proof)
    attempt_path=root/f"offmenu-validation-{key}.toolchain-successor.json"
    if attempt_path.exists() or attempt_path.is_symlink():
        generation=_retained(attempt_path)["generation"]
    successor=make_toolchain_successor(stage,proof,generation)
    return successor,attempt_path,dict(request=successor,refusal_sha256=fingerprint(proof),generation=generation)


def verify_toolchain_successor_receipt(stage,root,receipt,*,policy_sha256,capacity_policy_sha256,implementation_actors):
    """Bind a positive successor receipt to its exact old no-test refusal
    and distinct successful terminal. Ordinary originals keep their wire."""
    key=request_for(stage)["operation_key"]
    attempt_path=root/f"offmenu-validation-{key}.toolchain-successor.json"
    terminal_path=root/f"offmenu-validation-{key}.toolchain-terminal.json"
    if not (attempt_path.exists() or attempt_path.is_symlink()):
        require(not terminal_path.exists() and not terminal_path.is_symlink(),"successor terminal without original reservation")
        return
    attempt=_retained(attempt_path)
    if attempt.get("request",{}).get("continuation",{}).get("version")==2:
        original_path=root/f"offmenu-validation-{key}.json"
        original=retained_request(stage,original_path);old_status=_retained(_status_path(root,key,0))
        require(_retained(original_path)==original,"retained reconciled original changed")
        request=verify_status_successor_attempt(stage,root,original,old_status,attempt)
    else:
        old=_retained(root/f"offmenu-validation-{key}.toolchain-refusal.json")
        request=make_toolchain_successor(stage,old,attempt["generation"])
        require(attempt==dict(request=request,refusal_sha256=fingerprint(old),generation=attempt["generation"])
                and _retained(root/f"offmenu-validation-{key}.json")==old["request"]
                and _retained(_status_path(root,key,0))==old["status_record"],"retained successor lineage differs")
    terminal=_retained(terminal_path)
    require(set(terminal)=={"request","status","middle","inner","readback","sequence","receipt_sha256"} and terminal["request"]==request
            and type(terminal["sequence"]) is int and terminal["sequence"]>=0
            and terminal["status"]["job_id"]==successor_status_id(request,terminal["sequence"])
            and _retained(_status_path(root,request["continuation"]["attempt_key"],terminal["sequence"]))==
                dict(operation_key=key,sequence=terminal["sequence"],job_id=terminal["status"]["job_id"]),
            "exact successor terminal status reservation differs")
    for sequence in range(terminal["sequence"]):
        path=_status_path(root,request["continuation"]["attempt_key"],sequence)
        prior=dict(operation_key=key,sequence=sequence,job_id=successor_status_id(request,sequence))
        require(_retained(path)==prior and _retained(Path(str(path)+".observed"))==dict(prior,host_status="running"),
                "exact predecessor successor status observation differs")
    observed=terminal_readback_scoped(request,terminal["status"],terminal["middle"],terminal["inner"])
    expected=validation_receipt(request,observed,terminal["readback"],policy_sha256=policy_sha256,
        capacity_policy_sha256=capacity_policy_sha256,implementation_actors=implementation_actors)
    require(receipt==expected and terminal["receipt_sha256"]==fingerprint(receipt),"positive successor receipt differs")


def validation_step(stage,root,transport,*,policy_sha256,capacity_policy_sha256,
                    implementation_actors,unit_identity,source_readback=local_source_readback,toolchain_generation=None):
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
        verify_toolchain_successor_receipt(stage,root,receipt,policy_sha256=policy_sha256,
                capacity_policy_sha256=capacity_policy_sha256,implementation_actors=implementation_actors)
        return receipt
    original_exists=original_path.exists() or original_path.is_symlink()
    if toolchain_generation is not None:
        gen_path=root/f"offmenu-validation-{key}-generation.json"
        # Only newly reserved ordinary originals use the repaired generation
        # without a historical refusal. Existing pre-upgrade originals lack
        # this marker and must independently prove their exact old status0.
        if not original_exists:
            _reserve(gen_path,toolchain_generation)
        if gen_path.exists() or gen_path.is_symlink():
            require(_retained(gen_path)==toolchain_generation,"ordinary validator generation differs")
        else:
            successor=_toolchain_successor(stage,root,transport,request,toolchain_generation)
            if successor is None:return None
            request,attempt_path,reservation=successor
            if _reserve(attempt_path,reservation):
                transport.run_script(WRAPPER,wrapper_args(request,"run"),job_id=request["wrapper_job_id"])
                return None
    if "continuation" not in request and _reserve(original_path,request):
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
        attempt_key=request.get("continuation",{}).get("attempt_key")
        status_id=successor_status_id(request,sequence) if attempt_key else _status_id(key,sequence)
        record=dict(operation_key=key,sequence=sequence,job_id=status_id)
        path=_status_path(root,attempt_key or key,sequence)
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
    if "continuation" in request:
        _reserve(root/f"offmenu-validation-{key}.toolchain-terminal.json",
                 dict(request=request,status=status,middle=middle,inner=inner,readback=readback,
                      sequence=sequence,receipt_sha256=fingerprint(v)))
    _reserve(terminal_path,v)
    return v


def project_ordinary_stage(stage,original,fresh,*,continuation_run_id=None):
    """Existing protected owner only: never trust a worker-authored projection."""
    require("owner_source_projection" not in stage,"original source stage already carries authority")
    require(stage.get("repository") in (OFFMENU_REPO,OFFMENU_URL)
            and isinstance(stage.get("identifier"),str) and ISSUE.fullmatch(stage["identifier"])
            and hexsha(stage.get("head")),"original native OffMenu identity")
    public="feature/"+stage["identifier"].lower()+"-"+stage["head"][:12]
    require(stage.get("public_branch",public)==public,"original public PR branch differs")
    stage=dict(stage,repository=OFFMENU_REPO,public_branch=public)
    return dict(stage,owner_source_projection=project_original(stage,original,fresh,continuation_run_id=continuation_run_id))


def observe_historical_status_before_prepare(authorized,root,validator,publisher,*,check_scope,toolchain_generation,local_observation_only=False):
    """Only old host STATUS observation from exact existing prepared custody.

    No new PR, RUN, source change or reviewer acceptance. Current source
    authorization is still checked by the same protected owner callback
    and every scoped validator egress. A moving develop tip cannot erase a
    historical host result; any future effectful validator RUN must pass
    the unchanged canonical current preparation below.
    """
    if toolchain_generation is None:return None
    request=request_for(authorized);key=request["operation_key"]
    owner_path=owner_observation_path(root,key)
    if not (owner_path.exists() or owner_path.is_symlink()):return None
    refusal=root/f"offmenu-validation-{key}.toolchain-refusal.json"
    positive=root/f"offmenu-validation-{key}.receipt.json"
    if refusal.exists() or refusal.is_symlink() or positive.exists() or positive.is_symlink():
        return None # preserve existing complete v1 / positive flow
    original_path=root/f"offmenu-validation-{key}.json"
    status0_path=_status_path(root,key,0)
    prepared_path=root/f"offmenu-prepared-{key}.json"
    # No speculative preparation. Missing original evidence stays held,
    # never a reason to make or replace a PR.
    require(all(p.exists() or p.is_symlink() for p in (original_path,status0_path,prepared_path)),
            "historical status original prepared custody unavailable")
    request=retained_request(authorized,original_path)
    require(_retained(original_path)==request,"historical status original request differs")
    status0=_retained(status0_path)
    require(status0==dict(operation_key=key,sequence=0,job_id=_status_id(key,0)),
            "historical status old reservation differs")
    prepared=_retained(prepared_path)
    require(type(prepared) is dict and set(prepared)=={"operation_key","original","authority","pr"}
            and prepared["operation_key"]==key and prepared["original"]==request["identity"]
            and prepared["authority"]==request["authority"],"historical status exact prepared original differs")
    pr=prepared["pr"];i=request["identity"]
    require(type(pr) is dict and set(pr)=={"awaiting_offmenu_validation","base","branch","head","issue","paths","pr","public_branch","tree"}
            and type(pr["pr"]) is int and pr["pr"]>0 and pr["awaiting_offmenu_validation"] is True
            and pr["issue"]==authorized["identifier"] and pr["base"]==i["base"] and pr["head"]==i["head"]
            and pr["tree"]==i["tree"] and pr["paths"]==i["paths"]
            and pr["public_branch"]==pr["branch"]==i["public_branch"],"historical status prepared numbered PR identity differs")
    require(publisher.get("REPO")==OFFMENU_REPO and publisher.get("PUBLIC_SELECTOR")=="offmenu"
            and publisher.get("ALLOW_REBASE") is False,"historical status existing owner transport differs")
    receipt_root=Path(publisher["RECEIPTS"]);number=pr["pr"]
    numbered=_retained(receipt_root/f"{number}.json")
    creation=_retained(receipt_root/f'create-{i["head"]}.json')
    binding=[i["run_id"],i["head"],i["branch"]]
    require(numbered["binding"]==creation["binding"]==binding
            and numbered["base"]==creation["base"]==i["base"] and numbered["head"]==i["head"]
            and numbered["tree"]==creation["tree"]==i["tree"] and numbered["owner"]==creation["owner"]
            and creation["repository"]==OFFMENU_REPO and bool(numbered["node"]),
            "historical status exact protected creation/numbered receipt differs")
    merge=receipt_root/f"merge-{number}.json"
    require(not merge.exists() and not merge.is_symlink(),"historical status original merge effect requires reconciliation")
    # The real ProtectedValidator separately rechecks check_scope for each
    # egress under the incumbent receiver's lock. This explicit check keeps
    # even a no-effect retained-proof return within current owner authority.
    if local_observation_only:
        # Scanner only: exact local original/prepared/numbered/creation custody
        # already matches. No remote authority or effect is inferred here.
        candidate=retained_status_only_candidate(authorized,root,request,status0,toolchain_generation)
        return dict(status="historical-no-test-refusal-reconciled",pr=pr,stage=authorized,validation=None) if candidate is not None else None
    check_scope()
    candidate=observe_status_only(authorized,root,validator,request,status0,toolchain_generation)
    if candidate is None:
        return dict(status="historical-validation-status-pending",pr=pr,stage=authorized,validation=None)
    if not _successor_generation(toolchain_generation):
        return dict(status="historical-no-test-refusal-reconciled",pr=pr,stage=authorized,validation=None)
    # Actual next enrolled wrapper generation available: caller must still
    # prepare original CURRENT PR before validation_step can elect a RUN.
    return None


def begin_ordinary_validation(stage,original,fresh,root,validator,publisher,*,check_scope,linear_read,receiver,
                              policy_sha256,capacity_policy_sha256,implementation_actors,unit_identity,
                              source_readback=local_source_readback,continuation_run_id=None,toolchain_generation=None):
    """One existing publisher-owned pre-review continuation; no new scheduler.

    The caller has independently observed the original native stage and fresh
    existing owner authority; only this projection enters the private owner
    reservation and fixed scoped validator. Existing Controller settlement is
    separate after native independent review. No merge, Done or fake review.
    """
    authorized=project_ordinary_stage(stage,original,fresh,continuation_run_id=continuation_run_id)
    root=Path(root)
    require(str(root)==original["route"]["owner_validation_root"],"existing owner validation namespace")
    # Read-only historical old-host observation is separate from a new
    # validation launch. It must not be blocked by develop advancing after
    # that original already acquired exact protected prepared custody.
    historical=observe_historical_status_before_prepare(authorized,root,validator,publisher,
                        check_scope=check_scope,toolchain_generation=toolchain_generation)
    if historical is not None:return historical
    # Existing protected publisher custody and exact canonical current open
    # PR readback still precede every new validation RUN. Re-entry returns
    # the same PR; an unknown GitHub effect is never replaced.
    pr=prepare_original_pr(authorized,publisher,check_scope=check_scope,linear_read=linear_read,receiver=receiver)
    request=request_for(authorized)
    retained=root/("offmenu-prepared-"+request["operation_key"]+".json")
    _reserve(retained,dict(operation_key=request["operation_key"],original=request["identity"],
                           authority=request["authority"],pr=pr))
    receipt=validation_step(authorized,root,validator,policy_sha256=policy_sha256,
        capacity_policy_sha256=capacity_policy_sha256,implementation_actors=implementation_actors,
        unit_identity=unit_identity,source_readback=source_readback,toolchain_generation=toolchain_generation)
    return dict(status="awaiting-independent-review" if receipt is not None else "validation-pending",
                pr=pr,stage=authorized,validation=receipt)


def review_stage_input(stage,validation):
    """Exact input to existing native review. Never a prevalidation approval."""
    sanitized=review_input(stage,validation)
    return dict(validation_receipt_sha256=sanitized["validation_receipt_sha256"],
                validation_input_sha256=fingerprint(sanitized),validation_input=sanitized)


def settle_reviewed_original(runtime,stage,owner_material,validation,history,pinned,verdict_raw,
                            *,api,linear_read,complete_issue,receiver,complete_issue_owns_custody=False,continuation_run_id=None,host_source=None,terminal_registry=None):
    """Compose actual incumbent v4 owner qualification and existing Controller.

    owner_material is independently observed accepted policy/adoption and
    original PR evidence, not generated by a worker. Full issue acceptance
    is never synthesized: retain only the actual owner-supplied receipt.
    """
    require("validation" not in owner_material and "review" not in owner_material,
            "do not overwrite prior owner material")
    review=review_receipt(stage,validation,history,pinned,verdict_raw,
                          implementation_actors=owner_material["implementation_actors"],continuation_run_id=continuation_run_id,host_source=host_source,terminal_registry=terminal_registry)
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
