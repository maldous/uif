"""The distinct first-original v2 owner path, not a v1 recovery fallback."""
from pathlib import Path
import json,os
from offmenu_profile_selection import selection_name,_read,_reserve_profile_index
from offmenu_profile_selection_producer import prepare_reviewed_profile_reservation
from offmenu_source_authority import paths as web_paths
from offmenu_validation_profiles import need,hexsha
from offmenu_profile_enrollment import load_profile_enrollment,profile_unit_identity
from offmenu_profile_owner import local_profile_source_readback
from offmenu_profile_transport import ProfileTransport
from offmenu_owner import profile_transport_scope
from offmenu_enrollment import actor_for
from offmenu_profile_flow import begin_profile_original,settle_reviewed_profile_original
from offmenu_profile_generation import resolve_generation

def is_nonweb_original(pinned):
    a=pinned.get("source_authority") or {}
    return pinned.get("route",{}).get("key")=="offmenu" and bool(a.get("paths")) and not web_paths(a["paths"])

def ensure_profile_selection(state,item,staged,pinned,enrollment,unit,fresh,*,receiver,read_fresh_authority,check_scope,original_pinned=None,publisher_receipts=None):
    """Consume existing explicit selection or the adopted pure owner policy.

    A missing index is not an additional gate. If the existing independently
    reviewed unit-source receipt adopts the producer's exact applicability
    policy, compute the original selection and reserve through existing
    owner custody. Otherwise preserve explicit owner-selection behavior.
    """
    root=Path(enrollment["validation_root"])
    index_name=selection_name(staged["issue_id"],staged["run_id"],staged["head"])
    try:_read(root,index_name);return True
    except FileNotFoundError:pass
    description=item.get("Description")
    planned=prepare_reviewed_profile_reservation(staged,pinned,fresh,enrollment,description)
    if planned is None:return False
    selected_root,index,request=planned
    need(selected_root==root,"reviewed profile reservation root differs")
    # The existing index precedes PR preparation and validation RUN. Check
    # exact receiver create-ref and PR creation intent for this first-only
    # correction before entering the existing receiver egress transaction.
    correcting=original_pinned is not None and original_pinned!=pinned
    create_intent=None
    if correcting:
        need(publisher_receipts is not None,"existing publisher receipt namespace")
        create_intent=Path(publisher_receipts)/("create-"+staged["head"]+".json")
        public=request["identity"]["public_branch"]
        key=("github","maldous/offmenu",staged["run_id"],staged["head"],staged["branch"],"create-ref","refs/heads/"+public,staged["head"])
        need(receiver.inspect(key) is None and not os.path.lexists(create_intent),"prior original PR effect possible; no generation rebind")
    def authorize_selection():
        check_scope()
        need(load_profile_enrollment(state,pinned)==(enrollment,unit),"existing owner profile enrollment changed")
        current=read_fresh_authority()
        if correcting:need(not os.path.lexists(create_intent),"prior original PR creation intent possible")
        if original_pinned is not None:
            need(resolve_generation(state,item,staged,original_pinned,current,allow_first=True)==pinned,"reviewed validation generation changed before first reservation")
        need(current==fresh and prepare_reviewed_profile_reservation(staged,pinned,current,enrollment,description)==planned,
             "existing reviewed profile plan changed before reservation")
    with receiver.egress(authorize=authorize_selection):
        # Existing immutable original selection reservation. A concurrent
        # identical owner plan is readback; a differing plan is held, never
        # overwritten. Original RUN is still separately reserved later.
        _reserve_profile_index(root,index,request)
    return True

def continue_profile_original(state,item,run,staged,pinned,*,receiver,publisher,read_fresh_authority,
                              check_scope,linear_read,read_history,read_verdict,git,
                              complete_issue=None,readback_only=False):
    """Existing selected publisher owns all effects. No inference of owner choice.

    A distinct original profile index is the output of the authenticated
    protected owner's reviewed task/test selection. Absence does not permit
    filename-based selection, a v1 fallback, PR creation, or validation RUN.
    """
    route=pinned["route"];launch=pinned["native_launch"]
    need(is_nonweb_original(pinned) and hexsha(route.get("owner_profile_config_sha256"),64)
         and run["runID"]==staged["run_id"]==launch["run_id"]
         and not any(run.get(k) for k in ("nativeVerifiedUnsent","nativeCommittedStageRecovery","nativeOffMenuPreparedRebind","nativeResumed","nativeSessionMismatch"))
         and item["State"]==("Done" if readback_only else "In Review"),"exact first v2 source original required")
    original_pinned=pinned
    fresh=read_fresh_authority();pinned=resolve_generation(state,item,staged,original_pinned,fresh,allow_first=not readback_only)
    enrollment,unit=load_profile_enrollment(state,pinned);root=Path(enrollment["validation_root"])
    if readback_only:
        _read(root,selection_name(staged["issue_id"],staged["run_id"],staged["head"]))
    else:
        if not ensure_profile_selection(state,item,staged,pinned,enrollment,unit,fresh,
                  receiver=receiver,read_fresh_authority=read_fresh_authority,check_scope=check_scope,original_pinned=original_pinned,publisher_receipts=publisher.get("RECEIPTS")):
            return dict(issue=item["Identifier"],status="awaiting-existing-owner-profile-selection")
    initial=profile_transport_scope(staged,pinned,fresh,enrollment)
    stage=initial["stage"];request=initial["proof"]["request"];key=request["operation_key"]
    actors=actor_for(stage,pinned,run)
    def current_scope():
        check_scope()
        live_fresh=read_fresh_authority()
        need(resolve_generation(state,item,staged,original_pinned,live_fresh)==pinned,"retained validation generation changed")
        now=load_profile_enrollment(state,pinned)
        need(now==(enrollment,unit) and profile_transport_scope(staged,pinned,live_fresh,enrollment)==initial,
             "existing reviewed profile selection changed")
    try:validation,_=_read(root,"offmenu-validation-"+key+".receipt.json")
    except FileNotFoundError:validation=None
    if validation is None:
        need(not readback_only,"profile Done without exact retained validation")
        # Existing dedicated token reads only wrapper parents; child proof is
        # the authenticated wrapper's bounded observation, never another API.
        validator=ProfileTransport.from_owner_file(request=request,root=root,script_hashes=enrollment["script_hashes"])
        class ProtectedProfile:
            def run_script(self,path,args,*,job_id):
                with receiver.egress(authorize=current_scope):
                    return validator.run_script(path,args,job_id=job_id)
            def get_job(self,job_id,*,path,parent=None):
                with receiver.egress(authorize=current_scope):
                    return validator.get_job(job_id,path=path,parent=parent)
        def source_readback(req,terminal):
            need(req==request,"profile source readback original differs")
            current_scope()
            return local_profile_source_readback(req,terminal,unit_identity=profile_unit_identity(enrollment,unit,req,terminal))
        return begin_profile_original(staged,pinned,enrollment,publisher,ProtectedProfile(),
              read_fresh_authority=read_fresh_authority,check_scope=current_scope,linear_read=linear_read,
              receiver=receiver,implementation_actors=actors,source_readback=source_readback)
    prepared,_=_read(root,"offmenu-prepared-"+key+".json")
    claim=pinned.get("native_stages",{}).get("review:offmenu-reviewer")
    history=read_history()
    exact=[r for r in history if r.get("Identifier")==item["Identifier"] and r.get("Kind")=="reviewer"
           and claim and r.get("nativeOriginalRunID")==claim.get("run_id")]
    if not exact:
        need(not readback_only,"profile Done without independent reviewer")
        return dict(issue=item["Identifier"],status="awaiting-independent-review")
    need(len(exact)==1,"profile repeated reviewer original")
    verdict=read_verdict(exact[0])
    # Existing full issue acceptance remains a separate owner original;
    # merge-only behavior is unchanged when the record is absent.
    return settle_reviewed_profile_original(enrollment["runtime"],staged,pinned,enrollment,prepared,history,verdict,
        actors=actors,base_policy=json.loads(git("show",stage["base"]+":tools/delivery/integration-policy.json")),
        base_capacity=json.loads(git("show",stage["base"]+":tools/delivery/capacity-policy.json")),
        base_workflows=git("rev-parse",stage["base"]+":.github/workflows").decode().strip(),
        head_workflows=git("rev-parse",stage["head"]+":.github/workflows").decode().strip(),
        read_fresh_authority=read_fresh_authority,api=publisher["api"],linear_read=linear_read,receiver=receiver,
        complete_issue=complete_issue,readback_only=readback_only)
