"""Dormant v2 preparation/settlement material; no publisher/Controller invocation.

The actual incumbent protected owner must independently authorize profile selection
and authenticate current canonical PR facts before invoking these pure projections.
Never transpose a v2 stage into the v1 web projection.
"""
from offmenu_profile_selection import (build_profile_reservation, retained_profile_material,
    profile_review_receipt)
from offmenu_validation_profiles import need, hexsha, fingerprint, REPO
from offmenu_enrollment import referenced
import json
from pathlib import Path


def prepared_profile_material(staged,pinned,fresh,enrollment,pr,*,owner_selected_profile,
                              trusted_head,trusted_tree,tracked_test_blobs):
    root,index,request=build_profile_reservation(staged,pinned,fresh,enrollment,
        owner_selected_profile=owner_selected_profile,trusted_head=trusted_head,
        trusted_tree=trusted_tree,tracked_test_blobs=tracked_test_blobs)
    original=request["identity"]
    need(type(pr) is dict and set(pr)=={"pr","head","base","tree","paths","public_branch"}
         and type(pr["pr"]) is int and pr["pr"]>0
         and all(pr[k]==original[k] for k in ("head","base","tree","paths","public_branch")),
         "independently observed exact original prepared PR differs")
    return dict(version="offmenu-prepared-profile/v2",operation_key=request["operation_key"],
                original=original,authority=request["authority"],selection=index["selection"],
                owner_config_sha256=index["owner_config_sha256"],request_sha256=index["request_sha256"],
                pr=pr)


def profile_full_acceptance(root,operation_key,stage,owner):
    """Same existing owner full-issue record, keyed by exact v2 original.

    Absence is legitimate merge-only. Never derive this from validation,
    review, tracker state or owner profile selection.
    """
    from offmenu_enrollment import private_json
    from offmenu_profile_selection import _root
    need(hexsha(operation_key,64),"exact profile acceptance original")
    path=_root(root)/("offmenu-full-acceptance-"+operation_key+".json")
    if not path.exists() and not path.is_symlink():return None
    a=private_json(path)
    need(set(a)=={"version","issue_id","project_id","owner","decision","scope","evidence_id"}
         and type(a["version"]) is int and a["version"]==1 and a["issue_id"]==stage["issue_id"]
         and a["project_id"]=="ce60c1ab-a732-4a71-8471-14c9dc393886"
         and a["owner"]==owner and a["decision"]=="accepted"
         and a["scope"]=="full-issue" and isinstance(a["evidence_id"],str)
         and bool(a["evidence_id"].strip()),"existing full issue acceptance original")
    return a


def settlement_profile_material(staged,pinned,fresh,enrollment,prepared,history,verdict_raw,
                                *,actors,base_policy,base_capacity,base_workflows,head_workflows,
                                trusted_head,trusted_tree,tracked_test_blobs,outputs):
    kw=dict(trusted_head=trusted_head,trusted_tree=trusted_tree,tracked_test_blobs=tracked_test_blobs)
    m=retained_profile_material(staged,pinned,fresh,enrollment,**kw,outputs=outputs)
    expected=prepared_profile_material(staged,pinned,fresh,enrollment,prepared["pr"],
        owner_selected_profile=m["index"]["selection"]["profile"],**kw)
    need(prepared==expected,"retained v2 prepared PR/selection differs")
    stage=m["stage"];root=Path(enrollment["validation_root"])
    _,raw=referenced(root,enrollment["policy_material"]);policy=json.loads(raw)
    need(policy["publisher_owner"]==policy["policy_adoption"]["owner"]
         and policy["policy_sha256"]==enrollment["policy_sha256"]==fingerprint(policy["integration_policy"])==fingerprint(base_policy)
         and policy["capacity_policy_sha256"]==enrollment["capacity_policy_sha256"]==fingerprint(base_capacity)
         and policy["accepted_policy_at_base_sha256"]==enrollment["policy_sha256"],
         "existing owner policy adoption differs")
    need(policy["publication_triggers_actions"] is False and hexsha(enrollment["publication_workflow_tree"],40)
         and base_workflows==head_workflows==enrollment["publication_workflow_tree"],
         "existing no-Actions source qualification differs")
    review=profile_review_receipt(staged,pinned,fresh,enrollment,history,verdict_raw,
                                  implementation_actors=actors,**kw,outputs=outputs)
    # Preserve the exact raw v2 validation receipt. Only the existing
    # independently retained full acceptance for this v2 operation is used.
    result={k:policy[k] for k in ("publisher_owner","integration_policy","policy_adoption",
             "policy_sha256","capacity_policy_sha256","accepted_policy_at_base_sha256")}
    result.update(github=dict(repository=REPO,number=prepared["pr"]["pr"],head=stage["head"],
        base=stage["base"],head_branch=stage["public_branch"],base_branch="develop"),
        implementation_actors=actors,changed_paths=stage["paths"],source_tree=stage["tree"],
        source_clean=True,publication_triggers_actions=False,unresolved_findings=[],
        automatic_integration_enabled=policy["automatic_integration_enabled"],
        validation=m["validation"],review=review)
    key=m["request"]["operation_key"]
    acceptance=profile_full_acceptance(root,key,stage,result["publisher_owner"])
    if acceptance is not None:result["full_issue_acceptance"]=acceptance
    return dict(stage=dict(stage,owner_profile_projection=m["projection"]),
                material=result,operation_key=key)


def settle_reviewed_profile_original(runtime,staged,pinned,enrollment,prepared,history,verdict_raw,
        *,actors,base_policy,base_capacity,base_workflows,head_workflows,
        read_fresh_authority,api,linear_read,receiver,complete_issue=None,readback_only=False):
    """Dormant exact v2 entry for the existing protected owner only.

    No new effect receiver or Controller; no invocation from ordinary scans.
    Caller must have the actual reviewed profile enrollment, independent
    native review and original canonical prepared PR under incumbent custody.
    Full acceptance remains separate owner evidence, never synthesized.
    """
    from offmenu_owner import profile_transport_scope,_original_observation,run_profile_owner
    from offmenu_profile_selection import raw_sha,_root
    from offmenu_owner_flow import _reserve
    fresh=read_fresh_authority()
    transported=profile_transport_scope(staged,pinned,fresh,enrollment,settlement=True)
    stage=transported["stage"];proof=transported["proof"]
    from offmenu_profile_selection import _read
    saved,_=_read(enrollment["validation_root"],"offmenu-prepared-"+proof["request"]["operation_key"]+".json")
    need(saved==prepared,"exact independently retained prepared profile original absent")
    m=settlement_profile_material(staged,pinned,fresh,enrollment,prepared,history,verdict_raw,
        actors=actors,base_policy=base_policy,base_capacity=base_capacity,base_workflows=base_workflows,
        head_workflows=head_workflows,trusted_head=stage["head"],trusted_tree=stage["tree"],
        tracked_test_blobs=proof["tracked_test_blobs"],outputs=proof["validation"]["outputs"])
    need(m["stage"]==stage and m["operation_key"]==proof["request"]["operation_key"],
         "independently reviewed original transport mismatch")
    authority=stage["owner_profile_projection"]["source_authority"]
    obs=_original_observation(stage,m["material"],api,linear_read,(stage["identifier"],tuple(authority["paths"])))
    need(obs["github"]["head"]==stage["head"] and obs["github"]["base"]==stage["base"],
         "current original PR source changed")
    root=_root(runtime["claimRoot"]);key=m["operation_key"];material=m["material"]
    path=root/("offmenu-reviewed-"+key+".json")
    acceptance=material.get("full_issue_acceptance")
    need(acceptance is None or callable(complete_issue),"existing protected profile settlement receiver unavailable")
    if readback_only:
        need(acceptance is not None and path.is_file() and not path.is_symlink()
             and obs["github"]["merged"] is True and obs["linear"]["state"]=="Done",
             "profile Done without exact retained accepted original")
    # Existing reserve is equality-only on an old original; a later owner
    # receipt cannot upgrade a prior merge-only immutable Controller binding.
    _reserve(path,material)
    ref=dict(path=str(path),sha256=raw_sha(path.read_bytes()))
    def settle(original,meta,*,only=False):
        need(acceptance is not None and callable(complete_issue),"profile full issue acceptance unavailable")
        return complete_issue(stage,material,original,meta,readback_only=readback_only or only)
    result=run_profile_owner(runtime,staged,pinned,enrollment,ref,read_fresh_authority=read_fresh_authority,
        prepared=prepared,history=history,verdict_raw=verdict_raw,actors=actors,
        base_policy=base_policy,base_capacity=base_capacity,base_workflows=base_workflows,
        head_workflows=head_workflows,api=api,linear_read=linear_read,receiver=receiver,
        complete_issue=settle if acceptance is not None else None,readback_only=readback_only)
    if isinstance(result,dict) and result.get("status")=="accepted":
        need(acceptance is not None and linear_read(stage["issue_id"])["state"]=="Done",
             "profile accepted state not observed")
        settle(stage["issue_id"],dict(validation_operation_key=key,
               merge_commit_sha=result["merge_commit_sha"]),only=True)
        _reserve(Path(enrollment["validation_root"])/("offmenu-settled-"+key+".json"),
                 dict(operation_key=key,issue_id=stage["issue_id"],status="accepted",
                      controller_result_sha256=fingerprint(result)))
    return result


def begin_profile_original(staged,pinned,enrollment,publisher,validator,*,read_fresh_authority,
        check_scope,linear_read,receiver,implementation_actors,source_readback):
    """Dormant v2 pre-review entry; first immutable owner selection required.

    Requires existing protected owner lock and actual reviewed dedicated
    validation transport at caller. Original RUN reservation, lost response
    handling and status polling remain exclusively validation_profile_step's.
    No new scheduler or inferred owner profile/selection.
    """
    from offmenu_owner import profile_transport_scope,prepare_profile_original_pr
    from offmenu_owner_flow import _reserve
    from offmenu_profile_owner import validation_profile_step
    from offmenu_profile_selection import _root
    fresh=read_fresh_authority()
    initial=profile_transport_scope(staged,pinned,fresh,enrollment)
    proof=initial["proof"];request=proof["request"];stage=initial["stage"]
    pr=prepare_profile_original_pr(staged,pinned,enrollment,publisher,
        read_fresh_authority=read_fresh_authority,check_scope=check_scope,linear_read=linear_read,receiver=receiver)
    fresh=read_fresh_authority()
    current=profile_transport_scope(staged,pinned,fresh,enrollment)
    need(current==initial,"profile owner transport changed after preparation")
    prepared=prepared_profile_material(staged,pinned,fresh,enrollment,
        {k:pr[k] for k in ("pr","head","base","tree","paths","public_branch")},
        owner_selected_profile=request["selection"]["profile"],trusted_head=stage["head"],trusted_tree=stage["tree"],
        tracked_test_blobs=proof["tracked_test_blobs"])
    root=_root(enrollment["validation_root"])
    _reserve(root/("offmenu-prepared-"+request["operation_key"]+".json"),prepared)
    receipt=validation_profile_step(request,root,validator,policy_sha256=enrollment["policy_sha256"],
        capacity_policy_sha256=enrollment["capacity_policy_sha256"],implementation_actors=implementation_actors,
        source_readback=source_readback)
    return dict(status="awaiting-independent-review" if receipt is not None else "validation-pending",
                prepared=prepared,stage=stage,validation=receipt)
