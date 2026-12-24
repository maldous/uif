"""Dormant additive owner-only lifecycle for separately observed missing STATUS0.

The existing root owner must supply authenticated direct/root job evidence in
the existing protected owner root. No model path, arbitrary external scope,
new credential, root execution or unknown replay. The current stock wrapper
STATUS can observe the old host once. A successor is not elected until the
actual newly reviewed wrapper source generation is installed.
"""
from pathlib import Path
from offmenu_validation import (_retained,_record,require,WRAPPER,wrapper_args,fingerprint,hexsha)
from offmenu_status_reconciliation import (OBSERVATION_GENERATION,CURRENT_HASHES,
    reconciliation_reservation,verify_reconciled_refusal,candidate_attempt,direct_corroboration,_chain,
    OLD_HASHES)

# Exact source-only standalone wrapper candidate bytes. The actual Windmill
# assigned hash is independently read back into existing owner enrollment.
SUCCESSOR_WRAPPER_SOURCE_SHA256="7da4ffbb99ee0448a580a82293d7f56891adf366225503e8898732dde99d8466"
PROFILE_WRAPPER_SOURCE_SHA256="9f08bcab933348a5f829d4a073a49378a7b61db6d02956d78db59ffab037b4e3"
ACTUAL_V1_PROFILE_WRAPPER_SOURCE_SHA256="8acb3a4a7dac318108e3ea7a7798bcca3a87dc3ac0ac6681058db1ae698cfe81"
OWNER_OBSERVATION_VERSION="offmenu-status-reconciliation-owner-observation/v2"


def _reserve(path,value):
    if path.exists() or path.is_symlink():
        require(_retained(path)==value,"immutable status-only reconciliation record differs")
        return False
    try:_record(path,value)
    except FileExistsError:
        require(_retained(path)==value,"concurrent status-only reconciliation record differs")
        return False
    return True


def _paths(root,key):
    root=Path(root);prefix="offmenu-validation-"+key+".status-reconciliation"
    return {k:root/(prefix+v) for k,v in dict(owner="-owner-observation.json",status="-status.json",
        observed="-observed.json",proof="-refusal.json").items()}


def owner_observation_path(root,key):return _paths(root,key)["owner"]


def _owner_observation(path,request,status0):
    d=_retained(path)
    require(type(d) is dict and set(d)=={"version","request_sha256","old_status0","missing","old_inner","direct"}
            and d["version"]==OWNER_OBSERVATION_VERSION and d["request_sha256"]==fingerprint(request)
            and d["old_status0"]==status0,"exact protected root owner observation")
    # The trusted existing root owner supplies exact independently read job
    # metadata+result. The protected publisher cannot call arbitrary root job.
    direct_corroboration(request,d["direct"])
    return d


def _reviewed_wrapper_generation(generation):
    if generation==OBSERVATION_GENERATION:return False
    require(type(generation) is dict and set(generation)=={"helper_sha256","script_hashes",
                "unit_source_review_sha256","wrapper_source_sha256"}
            and generation["helper_sha256"]==OBSERVATION_GENERATION["helper_sha256"]
            and generation["wrapper_source_sha256"] in (SUCCESSOR_WRAPPER_SOURCE_SHA256,PROFILE_WRAPPER_SOURCE_SHA256,ACTUAL_V1_PROFILE_WRAPPER_SOURCE_SHA256)
            and hexsha(generation["unit_source_review_sha256"],64)
            and set(generation["script_hashes"])==set(CURRENT_HASHES)
            and all(generation["script_hashes"][p]==h for p,h in CURRENT_HASHES.items() if p!=WRAPPER)
            and hexsha(generation["script_hashes"][WRAPPER],16)
            and generation["script_hashes"][WRAPPER] not in (CURRENT_HASHES[WRAPPER],OLD_HASHES[WRAPPER]),
            "actual reviewed successor wrapper generation unavailable")
    return True


def _successor_generation(generation):
    return (_reviewed_wrapper_generation(generation)
            and generation["wrapper_source_sha256"]!=ACTUAL_V1_PROFILE_WRAPPER_SOURCE_SHA256)


def _candidate(stage,request,status0,root,paths):
    observation=_owner_observation(paths["owner"],request,status0)
    reservation=_retained(paths["status"]);chains=_retained(paths["observed"])
    require(type(chains) is dict and set(chains)=={"old_chain","new_chain"}
            and chains["old_chain"][-1]==observation["old_inner"],"exact retained status chain")
    candidate=candidate_attempt(stage,request,status0,OBSERVATION_GENERATION,reservation,observation["missing"],
                            chains["old_chain"],chains["new_chain"],observation["direct"])
    require(_retained(paths["proof"])==candidate["proof"],"retained status-only refusal proof differs")
    return candidate


def retained_status_only_candidate(stage,root,request,status0,generation):
    """Exact local old-generation refusal, without observing or reserving."""
    if generation!=OBSERVATION_GENERATION:return None
    paths=_paths(root,request["operation_key"])
    if not (paths["proof"].exists() or paths["proof"].is_symlink()):return None
    return _candidate(stage,request,status0,root,paths)


def observe_status_only(stage,root,transport,request,status0,generation):
    """Observe the preserved old host diagnostic, never produce/submit RUN.

    Exact existing current wrapper STATUS is submitted only on a new durable
    status reservation. The new future wrapper must not be installed before
    that historical observation is durably retained. This may be called
    before a current moving-base PR preparation only with independently
    verified existing original prepared custody and fresh owner authority.
    """
    paths=_paths(root,request["operation_key"])
    observation=_owner_observation(paths["owner"],request,status0)
    reservation=reconciliation_reservation(stage,request,status0,OBSERVATION_GENERATION)
    if paths["proof"].exists() or paths["proof"].is_symlink():
        candidate=_candidate(stage,request,status0,root,paths)
    else:
        if paths["observed"].exists() or paths["observed"].is_symlink():
            require(_retained(paths["status"])==reservation,"retained status-only reservation differs")
            chains=_retained(paths["observed"])
            require(chains["old_chain"][-1]==observation["old_inner"],"exact retained owner inner observation")
        else:
            old=transport.get_reconciliation_parent(request,reservation,action="run")
            if old is None:return None
            old_chain=[*old,observation["old_inner"]]
            _chain(request,"run",old_chain,request["wrapper_job_id"],OLD_HASHES)
            require(observation["missing"]==dict(version="offmenu-old-status-reservation-observation/v1",
                job_id=status0["job_id"],path=WRAPPER,workspace="foo",outcome="not-found"),
                "exact missing old STATUS0 owner observation; no unsent assertion")
            if not (paths["status"].exists() or paths["status"].is_symlink()):
                require(generation==OBSERVATION_GENERATION,
                        "historical current STATUS observation must precede successor wrapper deployment")
            if _reserve(paths["status"],reservation):
                transport.run_script(WRAPPER,wrapper_args(request,"status"),job_id=reservation["job_id"])
                return None
            current=transport.get_reconciliation_parent(request,reservation,action="status")
            if current is None:return None
            chains=dict(old_chain=old_chain,new_chain=current)
        proof=verify_reconciled_refusal(stage,request,status0,OBSERVATION_GENERATION,reservation,observation["missing"],
                                      chains["old_chain"],chains["new_chain"],observation["direct"])
        _reserve(paths["observed"],chains);_reserve(paths["proof"],proof)
        candidate=_candidate(stage,request,status0,root,paths)
    return candidate


def toolchain_status_successor(stage,root,transport,request,status0,generation):
    """Existing normal current-PR validation path only; no RUN sent here."""
    candidate=observe_status_only(stage,root,transport,request,status0,generation)
    if candidate is None:return None
    # Prior current wrapper deliberately cannot start the v2 successor.
    # Actual newly reviewed installed source/hash is required by existing owner
    # deployment acceptance, not an additional normal-operation condition.
    if not _successor_generation(generation):return None
    return _successor_request(root,request,candidate,generation)


def _successor_request(root,request,candidate,generation):
    require(_successor_generation(generation),"actual reconciled successor wrapper source unavailable")
    op=candidate["operation_id"]
    new=dict(request,operation_id=op,wrapper_job_id=candidate["wrapper_job_id"],host_job_id=candidate["host_job_id"],
             run=dict(request["run"],operation_id=op),status=dict(request["status"],operation_id=op),
             continuation=candidate["continuation"])
    attempt=Path(root)/f'offmenu-validation-{request["operation_key"]}.toolchain-successor.json'
    return new,attempt,dict(request=new,refusal_sha256=fingerprint(candidate["proof"]),generation=generation)


def verify_status_successor_attempt(stage,root,request,status0,attempt):
    """Reconstruct exact future attempt from immutable actual proof+owner records."""
    paths=_paths(root,request["operation_key"]);candidate=_candidate(stage,request,status0,root,paths)
    new,_,reservation=_successor_request(root,request,candidate,attempt["generation"])
    require(attempt==reservation,"retained status-only successor attempt differs")
    return new
