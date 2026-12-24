"""Owner-installed OffMenu runtime and per-original qualification. No secret discovery."""
import hashlib,json,os,re,stat
from pathlib import Path
from offmenu_validation import require,hexsha,fingerprint,sha,COMMANDS,request_for,_retained
from offmenu_owner_flow import _reserve

def read_private(path,limit=1024*1024):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path,"canonical owner material")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                and not info.st_mode&0o077 and 0<info.st_size<=limit,"private owner material")
        raw=f.read(limit+1);after=os.fstat(f.fileno())
        require(len(raw)==info.st_size and after.st_size==info.st_size
                and after.st_mtime_ns==info.st_mtime_ns and after.st_ctime_ns==info.st_ctime_ns,
                "owner material changed")
    return raw

def private_json(path):
    def unique(pairs):
        d={}
        for k,v in pairs:
            require(k not in d,"duplicate owner material")
            d[k]=v
        return d
    data=json.loads(read_private(path),object_pairs_hook=unique)
    require(type(data) is dict,"owner material object")
    return data

def referenced(root,ref):
    require(type(ref) is dict and set(ref)=={"path","sha256"} and hexsha(ref["sha256"],64),
            "owner material reference")
    p=Path(ref["path"]);require(p.is_relative_to(root) and p!=root,"owner material namespace")
    raw=read_private(p)
    require(sha(raw)==ref["sha256"],"owner material digest")
    return p,raw

def load_enrollment(state):
    """Read fixed existing publisher-owner installation; never accept caller path."""
    root=Path(state)/"offmenu-owner-validation"
    info=root.lstat()
    require(root.resolve()==root and stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid()
            and stat.S_IMODE(info.st_mode)==0o700,"owner namespace")
    d=private_json(root/"enrollment.json")
    require(set(d)=={"version","validation_root","script_hashes","runtime","policy_sha256",
                     "capacity_policy_sha256","policy_material","unit_source_review","publication_workflow_tree"}
            and d["version"]==1 and hexsha(d["publication_workflow_tree"])
            and d["validation_root"]==str(root) and all(hexsha(d[k],64) for k in
            ("policy_sha256","capacity_policy_sha256")),"owner enrollment schema")
    return d

def actor_for(stage,pinned,author,*,continuation_run_id=None,host_source=None):
    launch=pinned["native_launch"]
    if host_source is not None:
        require(continuation_run_id is None and author.get("nativeCommittedStageRecovery") is True
                and author.get("Status")=="succeeded" and not author.get("Kind")
                and author["runID"]!=stage["run_id"]==launch["run_id"]==host_source["runID"]
                and author.get("nativeCommittedStageSourceRunID")==author.get("nativeOriginalRunID")==stage["run_id"]
                and not author.get("agentSessionID") and author.get("TotalTokens")==author.get("TurnCount")==0
                and host_source.get("Status")=="input_required" and not host_source.get("Kind")
                and host_source["repositoryRoute"]["native_launch"]==launch and launch.get("session")
                and launch["session"]==host_source.get("agentSessionID")
                and launch["profile"]==host_source.get("nativeProviderProfile"),"actual OffMenu committed implementation actor")
        return ["native:"+host_source["runID"]+":"+launch["session"]]
    require(stage["run_id"]==author["runID"] and (launch["run_id"]==author["runID"] if continuation_run_id is None
            else continuation_run_id==author["runID"]!=launch["run_id"] and author.get("nativeVerifiedUnsent") is True
            and author.get("nativeOriginalRunID")==launch["run_id"] and not author.get("nativeResumed")) and
            author.get("Status")=="succeeded" and not author.get("Kind")
            and author["repositoryRoute"]["native_launch"]==launch
            and launch.get("session") and launch["session"]==author.get("agentSessionID")
            and launch["profile"]==author.get("nativeProviderProfile"),
            "actual native implementation actor")
    return ["native:"+author["runID"]+":"+launch["session"]]

def _reconciliation_wrapper_review(d,review):
    """Existing independent owner source review, additive exact version only."""
    from offmenu_status_owner import (SUCCESSOR_WRAPPER_SOURCE_SHA256,PROFILE_WRAPPER_SOURCE_SHA256,
        ACTUAL_V1_PROFILE_WRAPPER_SOURCE_SHA256)
    from offmenu_status_reconciliation import CURRENT_HASHES,OLD_HASHES,OBSERVATION_GENERATION
    from offmenu_validation import WRAPPER
    root=Path(d["validation_root"])
    from offmenu_profile_generation import corrected_web_wrapper_source
    require(set(review)=={"version","source","script_hashes","helper_source","helper_sha256","review_evidence_id",
                          "child_unit_rule","required_commands","wrapper_source","wrapper_sha256"}
            and review["version"]==2 and review["source"]=="current-deployed-source-review"
            and review["script_hashes"]==d["script_hashes"] and set(d["script_hashes"])==set(CURRENT_HASHES)
            and review["helper_sha256"]==OBSERVATION_GENERATION["helper_sha256"]
            and all(d["script_hashes"][p]==h for p,h in CURRENT_HASHES.items() if p!=WRAPPER)
            and hexsha(d["script_hashes"][WRAPPER],16)
            and d["script_hashes"][WRAPPER] not in (CURRENT_HASHES[WRAPPER],OLD_HASHES[WRAPPER])
            and review["child_unit_rule"]=="morgan-check-sha256-offmenu-operation-index-24"
            and review["required_commands"]==COMMANDS and bool(review["review_evidence_id"])
            and (review["wrapper_sha256"] in (SUCCESSOR_WRAPPER_SOURCE_SHA256,PROFILE_WRAPPER_SOURCE_SHA256,ACTUAL_V1_PROFILE_WRAPPER_SOURCE_SHA256) or corrected_web_wrapper_source(d,review)),
            "actual updated deployed reconciliation wrapper review")
    hp=Path(review["helper_source"]);wp=Path(review["wrapper_source"])
    require(hp.is_relative_to(root) and wp.is_relative_to(root)
            and sha(read_private(hp))==review["helper_sha256"]
            and sha(read_private(wp))==review["wrapper_sha256"],
            "actual reviewed wrapper and unchanged helper source bytes")
    return dict(helper_sha256=review["helper_sha256"],script_hashes=d["script_hashes"],
                unit_source_review_sha256=d["unit_source_review"]["sha256"],wrapper_source_sha256=review["wrapper_sha256"])


def toolchain_generation(d):
    """Only current reviewed actual helper material enables the exact retry.
    An unchanged or different reviewed helper leaves original behavior intact."""
    from offmenu_toolchain_continuation import HELPER_SHA,OLD_HASHES,REPAIRED_PROJECT_CHECKS_HASH,REPAIRED_WRAPPER_HASH
    from offmenu_validation import SCRIPT,WRAPPER,INNER
    if d["script_hashes"]==OLD_HASHES:return None
    root=Path(d["validation_root"]);_,raw=referenced(root,d["unit_source_review"])
    review=json.loads(raw)
    if review.get("helper_sha256")!=HELPER_SHA:return None
    if review.get("version")==2:
        return _reconciliation_wrapper_review(d,review)
    require(set(review)=={"version","source","script_hashes","helper_source","helper_sha256","review_evidence_id","child_unit_rule","required_commands"}
            and review["version"]==1 and review["source"]=="current-deployed-source-review"
            and review["script_hashes"]==d["script_hashes"] and set(d["script_hashes"])==set(OLD_HASHES)
            and d["script_hashes"][SCRIPT]==REPAIRED_PROJECT_CHECKS_HASH
            and d["script_hashes"][WRAPPER]==REPAIRED_WRAPPER_HASH and d["script_hashes"][INNER]==OLD_HASHES[INNER]
            and review["child_unit_rule"]=="morgan-check-sha256-offmenu-operation-index-24"
            and review["required_commands"]==COMMANDS and bool(review["review_evidence_id"]),
            "actual repaired owner helper generation review")
    hp=Path(review["helper_source"])
    require(hp.is_relative_to(root) and sha(read_private(hp))==HELPER_SHA,
            "actual repaired helper source bytes")
    return dict(helper_sha256=HELPER_SHA,script_hashes=d["script_hashes"],
                unit_source_review_sha256=d["unit_source_review"]["sha256"])


def unit_proof(d,request,terminal):
    """Bind exact actual terminal, reviewed deployed helper and original unit names.

    A static list of test fixture service names is not sufficient. The owner
    source-review receipt is the incumbent existing proof for the current
    helper's exact per-step unit derivation (and actual installed scripts).
    It must be separately retained by the authenticated owning operator.
    """
    root=Path(d["validation_root"]);_,raw=referenced(root,d["unit_source_review"])
    review=json.loads(raw)
    if review.get("version")==2:
        _reconciliation_wrapper_review(d,review)
    else:
        require(set(review)=={"version","source","script_hashes","helper_source","helper_sha256","review_evidence_id",
                              "child_unit_rule","required_commands"}
                and review["version"]==1 and review["source"]=="current-deployed-source-review"
                and review["script_hashes"]==d["script_hashes"]
                and review["child_unit_rule"]=="morgan-check-sha256-offmenu-operation-index-24"
                and review["required_commands"]==COMMANDS
                and bool(review["review_evidence_id"]) and hexsha(review["helper_sha256"],64),
                "actual current deployed validation helper review")
    hp=Path(review["helper_source"])
    require(hp.is_relative_to(root) and sha(read_private(hp))==review["helper_sha256"],
            "retained actual reviewed helper source")
    op=request["operation_id"];host=terminal["host"]
    require(terminal["receipt_sha256"]==fingerprint(host) and host["job_id"]==request["host_job_id"]
            and host["unit"]=="uif-foo-"+sha(request["host_job_id"].encode())+".service"
            and [x["argv"] for x in terminal["body"]["steps"]]==COMMANDS,
            "actual original terminal unit")
    units=[host["unit"]]+["morgan-check-"+sha(("offmenu-"+op+str(i)).encode())[:24]+".service"
                           for i in range(len(COMMANDS))]
    proof=dict(operation_key=request["operation_key"],terminal_sha256=terminal["receipt_sha256"],
               actual_status_job=terminal["child_id"],review_sha256=d["unit_source_review"]["sha256"],
               units=units,source="current-deployed-source-review")
    record=root/("offmenu-validation-"+request["operation_key"]+"-units.json")
    _reserve(record,proof)
    return dict(units=units,source=proof["source"],evidence_sha256=fingerprint(proof))

def static_owner_material(d,stage,prepared,actors,base_policy,base_capacity,base_workflows,head_workflows):
    root=Path(d["validation_root"]);_,raw=referenced(root,d["policy_material"])
    m=json.loads(raw)
    # Only static material from an existing actual owner observation; never
    # import old per-issue validation, review, PR, or full acceptance.
    require(m["publisher_owner"]==m["policy_adoption"]["owner"]
            and m["policy_sha256"]==d["policy_sha256"]==fingerprint(m["integration_policy"])==fingerprint(base_policy)
            and m["capacity_policy_sha256"]==d["capacity_policy_sha256"]==fingerprint(base_capacity)
            and m["accepted_policy_at_base_sha256"]==d["policy_sha256"],"existing owner policy adoption differs")
    # Existing v4 requires the publication itself not to trigger Actions.
    # Reuse the actual prior owner observation only for a separately reviewed
    # current workflow tree; candidate base and head must retain that tree.
    require(m["publication_triggers_actions"] is False and hexsha(d["publication_workflow_tree"])
            and base_workflows==head_workflows==d["publication_workflow_tree"],
            "existing no-Actions source qualification differs")
    out={k:m[k] for k in ("publisher_owner","integration_policy","policy_adoption",
                         "policy_sha256","capacity_policy_sha256","accepted_policy_at_base_sha256")}
    out.update(github=dict(repository=stage["repository"],number=prepared["pr"]["pr"],head=stage["head"],
                    base=stage["base"],head_branch=stage["public_branch"],base_branch="develop"),
               implementation_actors=actors,changed_paths=stage["paths"],source_tree=stage["tree"],
               source_clean=True,publication_triggers_actions=m["publication_triggers_actions"],unresolved_findings=[],
               automatic_integration_enabled=m["automatic_integration_enabled"])
    # Existing Controller full issue acceptance must be an actual independent
    # current owner receipt. Optional absence retains existing merge-only
    # semantics; no fabricated acceptance or reuse of historical issue material.
    key=request_for(stage)["operation_key"]
    acceptance=root/("offmenu-full-acceptance-"+key+".json")
    if acceptance.exists() or acceptance.is_symlink():
        a=private_json(acceptance)
        require(set(a)=={"version","issue_id","project_id","owner","decision","scope","evidence_id"}
                and a["version"]==1 and a["issue_id"]==stage["issue_id"]
                and a["project_id"]=="ce60c1ab-a732-4a71-8471-14c9dc393886"
                and a["owner"]==out["publisher_owner"] and a["decision"]=="accepted"
                and a["scope"]=="full-issue" and isinstance(a["evidence_id"],str)
                and bool(a["evidence_id"].strip()),"existing full issue acceptance original")
        out["full_issue_acceptance"]=a
    return out
