"""Project the incumbent OffMenu v4 independent review from protected facts.

This module does not start a review or install a native scheduler. The owner
attests a terminal validation before a fresh native review stage. Only its
actual receipt-bound completed run and structured verdict qualify.
"""
import json
from offmenu_validation import fingerprint, hexsha, request_for, require, sha, VALIDATOR

REPO = "https://github.com/maldous/offmenu.git"
PROJECT = "ce60c1ab-a732-4a71-8471-14c9dc393886"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"


def review_input(stage, validation):
    """Return bounded public evidence; never logs, credentials or local paths."""
    request = request_for(stage)
    require(validation["operation_key"] == request["operation_key"]
            and validation["status"] == "succeeded"
            and all(validation[k] == stage[k] for k in ("head", "base", "tree"))
            and validation["repository"] == stage["repository"]
            and validation["branch"] == stage["public_branch"]
            and validation["source_paths"] == stage["paths"]
            and set(validation["outputs"]) == set(stage["paths"])
            and all(hexsha(h,64) for h in validation["outputs"].values())
            and validation["route"] == "windmill"
            and validation["executor_actor"] == VALIDATOR
            and validation["independent"] is True
            and validation["child_tree_gone"] is True
            and validation["source_clone_after_clean"] is True
            and validation["reconcile_required"] is False,
            "exact terminal validation review input")
    keys=("operation_key","outputs","environment_sha256","dependencies_sha256",
          "original_receipt_sha256","cleanup_identity_sha256","policy_sha256",
          "capacity_policy_sha256")
    result={k:validation[k] for k in keys}
    require(all(hexsha(result[k],64) for k in keys if k!="outputs"),"validation evidence digests")
    checks=validation["checks"]
    require(isinstance(checks,list) and bool(checks)
            and all(c["required"] is True and c["status"]=="succeeded"
                    and type(c["exit_code"]) is int and c["exit_code"]==0
                    and c["skipped"] is False and hexsha(c["log_sha256"],64)
                    for c in checks),"actual successful checks")
    from offmenu_validation import COMMANDS
    require([c["argv"] for c in checks]==COMMANDS,"fixed source test checks")
    result.update(version="offmenu-post-validation/v1", original=request["identity"],
                  validation_receipt_sha256=fingerprint(validation),
                  checks=[{k:c[k] for k in ("id","argv","required","status","exit_code","log_sha256")} for c in checks],
                  source_clean=True, child_tree_gone=True,
                  coverage="Source npm ci and web tests only; no product or release acceptance.")
    return result


def _route(record, stage, pinned):
    route=record["repositoryRoute"]
    require(route["issue_id"]==stage["issue_id"]
            and route["identifier"]==stage["identifier"] and route["branch_name"]==stage["branch"]
            and route["route"]==pinned["route"]
            and (not ("owner_source_projection" in stage or "owner_profile_projection" in stage) or route.get("source_authority")==pinned.get("source_authority")),
            "exact native original route")
    return route


def review_receipt(stage, validation, history, pinned, verdict_raw, *, implementation_actors, continuation_run_id=None,host_source=None,terminal_registry=None):
    """Inputs are owner-read native history, pinned route and actual verdict.

    Native stage must have captured both owner hashes *before* its review
    invocation. This projection intentionally refuses old pre-validation
    reviews; it does not manufacture a reviewer identity or infer model use.
    """
    visible=review_input(stage,validation)
    return _review_receipt_with_input(stage,visible,history,pinned,verdict_raw,
                                      implementation_actors=implementation_actors,
                                      validation=validation,
                                      continuation_run_id=continuation_run_id,
                                      host_source=host_source,
                                      terminal_registry=terminal_registry)


def _review_receipt_with_input(stage,visible,history,pinned,verdict_raw,*,implementation_actors,
                               validation=None,continuation_run_id=None,host_source=None,terminal_registry=None):
    """Shared native review lineage; callers must independently validate the
    exact v1/v2 input first, never accept arbitrary caller/model projection."""
    receipt_sha=visible["validation_receipt_sha256"]
    input_sha=fingerprint(visible)
    require(pinned["issue_id"]==stage["issue_id"] and pinned["identifier"]==stage["identifier"]
            and pinned["branch_name"]==stage["branch"],"pinned OffMenu identity")
    route=pinned["route"]
    require(route["key"]=="offmenu" and route["team_id"]==TEAM
            and route["project_id"]==PROJECT and route["clone_url"]==REPO
            and route["base_branch"]=="develop" and isinstance(route.get("reviewer_profile"),str),
            "pinned OffMenu owner review route")
    if "owner_source_projection" in stage:
        require(pinned.get("source_authority")==stage["owner_source_projection"]["source_authority"],
                "pinned OffMenu owner source authority changed")
    if "owner_profile_projection" in stage:
        require(pinned.get("source_authority")==stage["owner_profile_projection"]["source_authority"]
                and visible.get("version")=="offmenu-post-validation/v2"
                and continuation_run_id is None and host_source is None,
                "pinned OffMenu profile owner source authority changed")
    original=[(i,a) for i,a in enumerate(history) if a.get("Identifier")==stage["identifier"]
              and (a.get("runID")==stage["run_id"] if host_source is None else a.get("nativeCommittedStageRecovery") is True
                   and a.get("nativeCommittedStageSourceRunID")==stage["run_id"]) and not a.get("Kind") and a.get("Status")=="succeeded"]
    require(len(original)==1,"exact original author history")
    index,author=original[0]
    source=author["publicationPending"]
    require(all(source[k]==stage[k] for k in ("issue_id","identifier","route_key","branch","run_id","head","base","tree","handoff_sha256"))
            and source["repository"]==REPO,"immutable original author source")
    ar=_route(author,stage,pinned)
    launch=pinned["native_launch"]
    if host_source is not None:
        from offmenu_enrollment import actor_for
        require(actor_for(stage,pinned,author,host_source=host_source)==implementation_actors
                and ar["native_launch"]==launch and continuation_run_id is None
                and any(a==host_source for a in history[:index]),"exact OffMenu committed source/host author")
    else:
        require(ar["native_launch"]==launch and (launch["run_id"]==stage["run_id"] if continuation_run_id is None
                else continuation_run_id==stage["run_id"]==author["runID"] and continuation_run_id!=launch["run_id"]
                and author.get("nativeVerifiedUnsent") is True and author.get("nativeOriginalRunID")==launch["run_id"]
                and not author.get("nativeResumed") and "native:"+author["runID"]+":"+launch["session"] in implementation_actors)
                and bool(launch["session"]) and author["agentSessionID"]==launch["session"]
                and author["nativeProviderProfile"]==launch["profile"],"exact author identity")
    reviews=[a for a in history[index+1:] if a.get("Identifier")==stage["identifier"]
             and a.get("Kind")=="reviewer"]
    require(bool(reviews),"no native post-validation review")
    review=reviews[-1]
    rr=_route(review,stage,pinned)
    stage_key="review:"+route["reviewer_profile"]
    if any(k.startswith(stage_key+":terminal:") for k in pinned["native_stages"]):
        from offmenu_review_terminal_archive import verify_terminal_review_archive
        require(validation is not None and terminal_registry is not None and host_source is not None and continuation_run_id is None,
                "terminal reviewer owner archive unavailable")
        stage_key=verify_terminal_review_archive(terminal_registry,pinned,stage,validation,history)
    claim=pinned["native_stages"][stage_key]
    if host_source is not None:
        require(claim.get("reviewed_validation_host_run_id")==author["runID"]
                and claim.get("reviewed_validation_host_evidence_sha256")==author.get("nativeCommittedStageEvidenceSHA256")
                and hexsha(claim["reviewed_validation_host_evidence_sha256"],64),"review launched with exact committed host evidence")
    else:
        require(not any(claim.get(k) for k in ("reviewed_validation_host_run_id","reviewed_validation_host_evidence_sha256")),
                "ordinary review cannot claim committed host")
    require((not claim.get("reviewed_validation_source_run_id") if continuation_run_id is None
            else claim.get("reviewed_validation_source_run_id")==continuation_run_id==author["runID"])
            and rr["native_stages"][stage_key]==claim
            and claim["stage"]==stage_key and claim["role_profile"]==route["reviewer_profile"]
            and claim["reviewed_validation_sha"]==receipt_sha
            and claim["reviewed_validation_input_sha"]==input_sha
            and review.get("reviewedValidationSHA")==receipt_sha
            and review.get("reviewedValidationInputSHA")==input_sha,
            "review launched with exact owner validation receipt")
    require(review["Status"]=="succeeded" and review["reviewVerdict"]=="approve"
            and not review.get("nativeSessionMismatch")
            and review["reviewedHead"]==stage["head"] and review["reviewedTree"]==stage["tree"]
            and review["nativeClaimStage"]==stage_key and review["profileName"]==claim["role_profile"]
            and review["nativeProviderProfile"]==claim["profile"]
            and review["nativeOriginalRunID"]==claim["run_id"]
            and bool(claim["session"]) and review["agentSessionID"]==claim["session"]
            and review["agentSessionID"]!=launch["session"] and claim["run_id"] not in (launch["run_id"],author["runID"])
            and review["runID"]!=author["runID"] and review["branchName"]==stage["branch"],
            "independent source-bound reviewer")
    # Capture actual intended transport/alias from the reviewed native stage.
    # These are host-observed fields, not the returned model's own claims.
    require(isinstance(claim.get("backend"),str) and bool(claim["backend"])
            and isinstance(claim.get("requested_model"),str) and bool(claim["requested_model"]),
            "native requested model identity unavailable")
    # Require an owner-observed native verdict digest captured at completion.
    require(isinstance(verdict_raw,bytes) and 0<len(verdict_raw)<=1024*1024, "actual native verdict file extent")
    verdict=json.loads(verdict_raw)
    require(isinstance(verdict,dict) and verdict.get("verdict")=="approve"
            and isinstance(verdict.get("reasons"),list) and bool(verdict["reasons"])
            and all(isinstance(x,str) and x for x in verdict["reasons"])
            and verdict.get("comments",[])==[] and verdict.get("findings",[])==[]
            and review.get("reviewedVerdictSHA")==sha(verdict_raw),
            "actual independent verdict with no unresolved findings")
    actor="native:"+claim["run_id"]+":"+claim["session"]
    require(actor not in implementation_actors and actor!=VALIDATOR,"review actor distinct")
    return dict(head=stage["head"],base=stage["base"],tree=stage["tree"],independent=True,
                reviewer=actor,provider=claim["backend"]+":"+claim["profile"],
                requested_model=claim["requested_model"],resolution_status="unknown",resolved_model=None,
                verdict="accept",findings=[],evidence_id=review["runID"],
                validation_receipt_sha256=receipt_sha,validation_input_sha256=input_sha,
                original_verdict_sha256=sha(verdict_raw))
