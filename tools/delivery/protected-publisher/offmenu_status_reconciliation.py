"""Dormant pure owner proof for a missing old STATUS0 with known host refusal.

No transport, no external effect, no replay and no authority grant. The caller
must be the existing protected owner, independently fetching exact authenticated
job observations through established owner custody. A direct root status read
corroborates but never substitutes for the current scoped wrapper STATUS chain.
Existing v1 toolchain continuation remains unchanged and does not admit this.
"""
import copy
import json
from uuid import NAMESPACE_URL, uuid5
from offmenu_validation import (WRAPPER, SCRIPT, INNER, MAX, require, uuid,
                                sha, fingerprint, hexsha, wrapper_args,
                                request_for)
from offmenu_toolchain_continuation import (OLD_HASHES, HELPER_SHA,
    REPAIRED_PROJECT_CHECKS_HASH, REPAIRED_WRAPPER_HASH, NODE, NPM, status0_id)

CURRENT_HASHES={WRAPPER:REPAIRED_WRAPPER_HASH,SCRIPT:REPAIRED_PROJECT_CHECKS_HASH,INNER:OLD_HASHES[INNER]}
OBSERVATION_REVIEW_SHA256="042e9827e7d050bd506f2be429e077ba528509bcc3add9f89715c8f1e3f21e74"
OBSERVATION_GENERATION=dict(helper_sha256=HELPER_SHA,script_hashes=CURRENT_HASHES,unit_source_review_sha256=OBSERVATION_REVIEW_SHA256)
RESERVATION_VERSION="offmenu-status-reconciliation-reservation/v2"
RECEIPT_VERSION="offmenu-toolchain-status-reconciliation/v2"
DIRECT_VERSION="offmenu-owner-direct-status-corroboration/v1"
MISSING_VERSION="offmenu-old-status-reservation-observation/v1"


def generation_check(generation):
    require(type(generation) is dict and set(generation)=={"helper_sha256","script_hashes","unit_source_review_sha256"}
            and generation["helper_sha256"]==HELPER_SHA and generation["script_hashes"]==CURRENT_HASHES
            and generation["unit_source_review_sha256"]==OBSERVATION_REVIEW_SHA256,
            "actual enrolled current repaired owner generation")
    return generation


def reconciliation_reservation(stage,request,status0,generation):
    """Reserve only a new read-only STATUS observation, never the old UUID."""
    generation_check(generation)
    key=request["operation_key"]
    require("authority" in request and request==request_for(stage,retained_operation_id=request["operation_id"])
            and request["operation_id"]=="uif-"+key[:26]+"-test"
            and status0==dict(operation_key=key,sequence=0,job_id=status0_id(key)),
            "exact old original and preserved STATUS0 reservation")
    body=dict(version=RESERVATION_VERSION,operation_key=key,
              old_run_job_id=request["wrapper_job_id"],old_status0_job_id=status0["job_id"],
              generation_sha256=fingerprint(generation),action="status",
              host_job_id=request["host_job_id"],wrapper_path=WRAPPER,
              wrapper_args_sha256=fingerprint(wrapper_args(request,"status")))
    jid=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:reconcile-status:"+fingerprint(body)))
    require(jid not in (request["wrapper_job_id"],status0["job_id"]),"distinct status-only identity")
    return dict(body,job_id=jid)


def _completed(job,jid,path,parent,hashes,expected_args=None):
    # Exact authenticated owner job readback, not raw caller/model assertion.
    require(type(job) is dict and uuid(jid) and job.get("id")==jid and job.get("script_path")==path
            and job.get("script_hash")==hashes[path] and job.get("job_kind")=="script"
            and job.get("parent_job")==parent and (parent is None or uuid(parent))
            and job.get("workspace_id","foo")=="foo" and job.get("permissioned_as")=="u/admin"
            and job.get("type")=="CompletedJob" and job.get("success") is True
            and job.get("canceled") is False and job.get("is_skipped") is False
            and job.get("deleted") is not True and job.get("is_retry") is not True
            and type(job.get("args")) is dict and type(job.get("result")) is dict
            and (expected_args is None or job["args"]==expected_args),
            "exact completed independently authenticated owner job")
    return job["result"]


def _projection(job):
    # Existing wrapper exposes this bounded projection, not arbitrary API
    # metadata. Compare independently fetched child to exactly that wire shape.
    return dict(id=job["id"],script_path=job["script_path"],script_hash=job["script_hash"],
                job_kind="script",parent_job=job["parent_job"],workspace_id="foo",
                permissioned_as="u/admin",type="CompletedJob",success=True,
                canceled=False,is_skipped=False,args=job["args"],result=job["result"])


def _chain(request,action,jobs,jid,hashes):
    require(type(jobs) is list and len(jobs)==3,"exact wrapper, helper and inner observation chain")
    outer,middle,inner=jobs
    result=_completed(outer,jid,WRAPPER,None,hashes,wrapper_args(request,action))
    child=result.get("project_checks_job_id")
    mapped=_completed(middle,child,SCRIPT,jid,hashes,request[action])
    inner_id=mapped.get("windmill_job_id")
    require(mapped.get("version")=="project-checks/1" and mapped.get("project")=="offmenu"
            and mapped.get("transport")==INNER and mapped.get("operation_id")==request["operation_id"]
            and mapped.get("host_job_id")==request["host_job_id"],"exact original host mapping")
    host_id=request["host_job_id"]
    if action=="status":
        host=_completed(inner,inner_id,INNER,child,hashes,dict(action="status",job_id=host_id))
        # The actual current wrapper returns both normalized observed children.
        expected_children=[_projection(middle),_projection(inner)]
    else:
        host=_completed(inner,inner_id,INNER,child,hashes)
        args=inner["args"]
        require(set(args)=={"action","job_id","command","cwd","timeout_seconds"}
                and args["action"]=="run" and args["job_id"]==host_id and args["cwd"]=="/tmp"
                and type(args["timeout_seconds"]) is int and args["timeout_seconds"]==1800
                and type(args["command"]) is str and 0<len(args["command"])<=MAX
                and host.get("job_id")==host_id and host.get("status")=="running",
                "exact old inner original RUN submission (not terminal host proof)")
        # Historical wrapper returned only middle; old fixed helper's exact
        # authenticated hash and request bind the inner submission.
        expected_children=[_projection(middle)]
    require(result==dict(version="offmenu-native-validation/1",operation_id=request["operation_id"],
            project_checks_job_id=child,action=action,observed=expected_children),
            "exact wrapper result and independently fetched child evidence")
    require(len({jid,child,inner_id})==3,"distinct actual parent-chain job IDs")
    return host,[jid,child,inner_id]


def _strict_json(raw):
    def unique(pairs):
        value={}
        for k,v in pairs:
            require(k not in value,"duplicate JSON key")
            value[k]=v
        return value
    def no_constant(value):
        require(False,"invalid JSON constant")
    require(type(raw) is str and 0<len(raw.encode())<=MAX,"bounded owner JSON")
    return json.loads(raw,object_pairs_hook=unique,parse_constant=no_constant)


def _terminal_refusal(request,host):
    identity=request["identity"];unit="uif-foo-"+sha(request["host_job_id"].encode())+".service"
    require(type(host) is dict and host.get("unit")==unit and host.get("job_id")==request["host_job_id"]
            and host.get("status")=="succeeded" and type(host.get("exit_code")) is int
            and host["exit_code"]==0 and host.get("output_truncated") is False,
            "exact terminal host result, not a submission")
    body=_strict_json(host["output"])
    require(body==dict(status="unavailable_toolchain",identity=dict(repository=identity["repository"],
            branch=identity["public_branch"],commit=identity["head"],tree=identity["tree"]),
            clean_checkout=True,required_node=NODE,required_npm=NPM),
            "exact no-test refusal; never infer from missing status or exit0 alone")
    return host


def direct_corroboration(request,observation):
    """Project separate authenticated existing root-owner get_run readback.

    The protected owner supplies normalized exact job metadata and original raw
    result, fetched through its established owner authorization (not model).
    No direct receipt is treated as a wrapper observation.
    """
    require(type(observation) is dict and set(observation)=={"job_id","path","workspace","created_by","outcome","raw_result"}
            and uuid(observation["job_id"]) and observation["path"]==INNER
            and observation["workspace"]=="foo" and observation["created_by"]=="admin"
            and observation["outcome"]=="success" and type(observation["raw_result"]) is str
            and 0<len(observation["raw_result"].encode())<=MAX,
            "actual separately authenticated root owner status observation")
    raw=observation["raw_result"]
    host=_terminal_refusal(request,_strict_json(raw))
    output=host["output"]
    require(type(output) is str and 0<len(output.encode())<=MAX,"exact root result output")
    return dict(version=DIRECT_VERSION,job_id=observation["job_id"],path=INNER,workspace="foo",created_by="admin",
                outcome="success",host_job_id=request["host_job_id"],raw_result_sha256=sha(raw.encode()),
                host_sha256=fingerprint(host),host_output_sha256=sha(output.encode()),host_output_length=len(output.encode()))


def verify_reconciled_refusal(stage,request,status0,generation,reservation,
                             missing,old_chain,new_chain,direct):
    """Return sanitized exact typed proof from independently authenticated inputs.

    Missing STATUS0 is preserved, not converted to unsent. Fresh STATUS-only
    chain is mandatory. Direct separately authorized root status is additional
    evidence, never substituted for that current scoped STATUS chain.
    """
    require(reservation==reconciliation_reservation(stage,request,status0,generation),
            "exact independent STATUS-only reservation changed")
    require(missing==dict(version=MISSING_VERSION,job_id=status0["job_id"],path=WRAPPER,
                          workspace="foo",outcome="not-found"),
            "old STATUS0 exact missing readback, no assertion of unsent")
    _,old_ids=_chain(request,"run",old_chain,request["wrapper_job_id"],OLD_HASHES)
    host,new_ids=_chain(request,"status",new_chain,reservation["job_id"],CURRENT_HASHES)
    _terminal_refusal(request,host)
    require(len(set(old_ids+new_ids+[status0["job_id"]]))==7,"old/new status and RUN identities reused")
    direct=direct_corroboration(request,direct)
    expected_keys={"version","job_id","path","workspace","created_by","outcome","host_job_id",
                   "raw_result_sha256","host_sha256","host_output_sha256","host_output_length"}
    require(type(direct) is dict and set(direct)==expected_keys
            and direct["version"]==DIRECT_VERSION and uuid(direct["job_id"])
            and direct["job_id"] not in old_ids+new_ids+[status0["job_id"]]
            and direct["path"]==INNER and direct["workspace"]=="foo"
            and direct["created_by"]=="admin" and direct["outcome"]=="success"
            and direct["host_job_id"]==request["host_job_id"]
            and hexsha(direct["raw_result_sha256"],64)
            and direct["host_sha256"]==fingerprint(host),
            "independent actual root owner status corroboration")
    output=host["output"]
    require(type(output) is str and 0<len(output.encode())<=MAX
            and direct["host_output_sha256"]==sha(output.encode())
            and direct["host_output_length"]==len(output.encode()),
            "exact independently observed terminal host output")
    # The old inner command itself is not retained/exposed; its authenticated
    # operation/parent, exact pinned helper and command digest are retained.
    return dict(version=RECEIPT_VERSION,phase="original-toolchain-refusal-status-only-reconciled",
                operation_key=request["operation_key"],request_sha256=fingerprint(request),
                old_status0=copy.deepcopy(status0),old_status0_observation=copy.deepcopy(missing),
                old_script_hashes=dict(OLD_HASHES),current_generation=copy.deepcopy(generation),
                reconciliation=copy.deepcopy(reservation),old_run_chain_ids=old_ids,
                old_run_command_sha256=sha(old_chain[-1]["args"]["command"].encode()),
                old_run_chain_sha256=fingerprint([_projection(x) for x in old_chain]),new_status_chain_ids=new_ids,
                new_status_chain_sha256=fingerprint([_projection(x) for x in new_chain]),
                host_sha256=fingerprint(host),direct_corroboration=copy.deepcopy(direct))


def candidate_attempt(stage,request,status0,generation,reservation,missing,old_chain,new_chain,direct):
    """Pure distinct successor recipe; not admitted or supported by live wrapper.

    Never dispatch this until its new typed wrapper and protected owner receipt
    verification have been independently qualified and enrolled.
    """
    proof=verify_reconciled_refusal(stage,request,status0,generation,reservation,missing,old_chain,new_chain,direct)
    direct=proof["direct_corroboration"]
    core=dict(version=2,logical_operation_key=request["operation_key"],
              prior_run_wrapper_job_id=request["wrapper_job_id"],missing_status0_wrapper_job_id=status0["job_id"],
              reconciliation_status_wrapper_job_id=reservation["job_id"],prior_host_sha256=proof["host_sha256"],
              current_generation_sha256=fingerprint(generation),
              helper_sha256=HELPER_SHA,project_checks_hash=CURRENT_HASHES[SCRIPT])
    attempt=fingerprint(core);op="uif-"+attempt[:26]+"-test"
    new_run=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+attempt))
    require(op!=request["operation_id"] and new_run not in proof["old_run_chain_ids"]+
            proof["new_status_chain_ids"]+[status0["job_id"],direct["job_id"]],
            "distinct future validator attempt identity")
    # Direct root raw-result proof stays in the protected owner receipt,
    # never a caller-varying attempt identity. The future wrapper can
    # independently reconstruct this core from deterministic exact chains.
    # Distinct typed proof; old wrapper must reject this until actual v2
    # continuation verification is installed. No transport is invoked here.
    return dict(proof=proof,continuation=dict(core,attempt_key=attempt),operation_id=op,
                wrapper_job_id=new_run,host_job_id="pc1-offmenu-"+op)
