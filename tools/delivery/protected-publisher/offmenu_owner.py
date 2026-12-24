"""Owner-only OffMenu v4 RPC transport, preserving incumbent claim/intent.

The protected parent supplies actual independently observed evidence, existing
authenticated API and Linear settlement callbacks and existing egress custody.
No credential is passed to Node/Controller or the candidate. This does not
create a PR: the original owner PR and exact branch validation must already be
observed. No arbitrary subprocess command is accepted from receipt or model.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import time
from offmenu_source_authority import stage_projection

HERE = Path(__file__).resolve().parent
REPO = "maldous/offmenu"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"
PROJECT = "ce60c1ab-a732-4a71-8471-14c9dc393886"
SCOPE = {
    "cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e": ("UIF-1614", ("scripts/mobile-preflight.mjs", "tests/web/mobile-preflight.test.mjs")),
    "b882a9d0-8c1c-4a70-94cb-4308b8c55cb3": ("UIF-1611", ("apps/web/src/recall-scope-model.js", "tests/web/recall-scope-model.test.mjs")),
}
MAX = 1024 * 1024


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def _sha(value, length=40):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{"+str(length)+r"}", value))


def material_read(path, expected, claim_root):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path and path.is_relative_to(claim_root),
            "OffMenu owner evidence scope")
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
            and not (info.st_mode & 0o077) and info.st_nlink == 1 and 0 < info.st_size <= MAX,
            "OffMenu owner evidence custody")
    raw = path.read_bytes()
    require(_sha(expected, 64) and digest(raw) == expected, "OffMenu owner evidence identity")
    return json.loads(raw)


def check_scope(api):
    viewer = api("user", timeout=15)
    repo = api("repos/"+REPO, timeout=15)
    require(viewer["login"] == "maldous" and repo["full_name"] == REPO
            and repo["id"] == 1416253963 and repo["private"] is False and repo["owner"]["login"] == "maldous"
            and repo["permissions"]["push"] is True and repo["allow_merge_commit"] is True and not repo["delete_branch_on_merge"],
            "OffMenu incumbent owner scope changed")
    # Existing review/Controller policy remains authoritative. No branch
    # protection changes or bypass. A changed ruleset is not silently waived.
    require(api("repos/"+REPO+"/rules/branches/develop", timeout=15) == []
            and api("repos/"+REPO+"/branches/develop", timeout=15)["protected"] is False,
            "OffMenu current source protection changed")
    return viewer["id"]


def profile_transport_scope(staged,pinned,fresh,enrollment,*,settlement=False):
    """Dormant owner-only v2 projection, independently re-read at transport.

    The caller is the incumbent protected owner, with actual independent
    enrollment and fresh authority. This function creates no index, request,
    publication or Controller binding. The existing v1 consumers are unchanged.
    """
    from offmenu_profile_selection import (load_profile_config,selection_name,_read,
        profile_git_readback,build_profile_reservation,profile_stage_projection,
        retained_profile_material,raw_json,raw_sha)
    root,cfg,pin=load_profile_config(pinned,enrollment)
    stage,projection=profile_stage_projection(staged,pinned,fresh)
    require("owner_source_projection" not in staged and "owner_profile_projection" not in staged,
            "profile transport cannot consume caller projection")
    name=selection_name(stage["issue_id"],stage["run_id"],stage["head"])
    index,raw=_read(root,name)
    require(type(index.get("selection")) is dict,"owner profile selection missing")
    profile=index["selection"].get("profile")
    readback=profile_git_readback(staged,pinned,fresh,enrollment,owner_selected_profile=profile)
    kw={k:readback[k] for k in ("trusted_head","trusted_tree","tracked_test_blobs")}
    _,expected,request=build_profile_reservation(staged,pinned,fresh,enrollment,
        owner_selected_profile=profile,**kw)
    require(raw==raw_json(expected) and index==expected,"retained owner transport selection differs")
    _,again=_read(root,name);require(again==raw,"owner transport selection changed")
    _,again=_read(root,"offmenu-profile-config-"+pin+".json")
    require(raw_sha(again)==pin,"owner transport config changed")
    proof=dict(version="offmenu-owner-transport-profile/v2",configuration=cfg,index=index,
               request=request,tracked_test_blobs=readback["tracked_test_blobs"])
    if settlement:
        m=retained_profile_material(staged,pinned,fresh,enrollment,**kw,outputs=readback["outputs"])
        require(m["index"]==index and m["request"]==request,"owner transport receipt changed")
        proof["validation"]=m["validation"]
    return dict(stage=dict(stage,owner_profile_projection=projection),proof=proof,
                owner_config_sha256=pin)


def original_observation(stage, retained, api, linear_read):
    """Observe current facts, preserving independent owner validation/review."""
    scoped=stage_projection(stage)
    return _original_observation(stage,retained,api,linear_read,
                                 scoped if scoped is not None else SCOPE[stage["issue_id"]])


def _original_observation(stage,retained,api,linear_read,scope):
    key, paths = scope
    require(stage["identifier"] == key and stage["repository"] == REPO
            and stage["route_key"] == "offmenu" and sorted(set(stage["paths"])) == stage["paths"]
            and set(stage["paths"]) <= set(paths)
            and all(_sha(stage[k]) for k in ("base", "head", "tree"))
            and re.fullmatch("feature/"+key.lower()+r"-[a-z0-9_-]+", stage["branch"]),
            "OffMenu original native scope")
    public = stage.get("public_branch",stage["branch"])
    if "public_branch" in stage:
        require(public == "feature/"+key.lower()+"-"+stage["head"][:12],"OffMenu original public branch")
    account = check_scope(api)
    ep = "repos/"+REPO
    number = retained["github"]["number"]
    require(type(number) is int and number > 0, "OffMenu original PR identity")
    pr = api(f"{ep}/pulls/{number}", timeout=15)
    require(pr["number"] == number and pr["user"]["id"] == account
            and pr["head"]["repo"]["full_name"] == REPO and pr["base"]["repo"]["full_name"] == REPO
            and pr["head"]["ref"] == public and pr["head"]["sha"] == stage["head"]
            and pr["base"]["ref"] == "develop" and pr["draft"] is False,
            "OffMenu canonical original PR mismatch")
    head = api(f"{ep}/git/commits/{stage['head']}", timeout=15)
    require(head["sha"] == stage["head"] and head["tree"]["sha"] == stage["tree"]
            and [p["sha"] for p in head["parents"]] == [stage["base"]],
            "OffMenu canonical original candidate mismatch")
    files = api(f"{ep}/pulls/{number}/files?per_page=100", timeout=15)
    require(pr["changed_files"] == len(files) and all(f["status"] == "modified" for f in files)
            and sorted(f["filename"] for f in files) == stage["paths"],
            "OffMenu original changed paths mismatch")
    current = dict(retained, observed_at=time.time())
    current["github"] = dict(repository=REPO,number=number,merged=bool(pr["merged_at"]),
        state=pr["state"],draft=pr["draft"],head=stage["head"],base=stage["base"],
        head_branch=public,base_branch="develop",mergeable=pr.get("mergeable"))
    tip = api(ep+"/git/ref/heads/develop",timeout=15)["object"]["sha"]
    if pr["merged_at"]:
        merge = pr["merge_commit_sha"]
        require(_sha(merge), "OffMenu original merge unknown")
        commit = api(f"{ep}/git/commits/{merge}",timeout=15)
        ancestry=api(f"{ep}/compare/{merge}...{tip}?per_page=1",timeout=15)
        current["github"]["merge_commit_sha"]=merge
        current["merge_commit"]=dict(sha=commit["sha"],parents=[p["sha"] for p in commit["parents"]],
                                     tree=commit["tree"]["sha"])
        current["develop_contains_merge"] = ancestry["merge_base_commit"]["sha"]==merge
    else:
        # A stale base should be returned as a current observation, not replaced.
        current["github"]["base"] = pr["base"]["sha"]
        if tip != stage["base"]:
            current["github"]["base"] = tip
    issue = linear_read(stage["issue_id"])
    require(issue["id"] == stage["issue_id"] and issue["project_id"] == PROJECT,
            "OffMenu current tracker identity")
    require(issue.get("state") in ("In Review", "Done", "Canceled", "Cancelled"),
            "OffMenu current original is not in settlement custody")
    current["cancel_requested"] = issue["state"] in ("Canceled", "Cancelled")
    current["linear"] = issue
    return current


def prepare_destination(stage, api, linear_read, phase, number, public, base, head, path, digest, **kw):
    """Owner PR preparation readback only; the incumbent Controller merges."""
    require(phase == "before" and path in (None, "-") and
            (base,head,digest)==(stage["base"],stage["head"],stage["tree"])
            and public=="feature/"+stage["identifier"].lower()+"-"+head[:12],
            "OffMenu original preparation scope")
    original=dict(stage,public_branch=public)
    observed=original_observation(original,{"github":{"number":int(number)}},api,linear_read)
    return _prepared_observation(stage,observed,number,public,base,head,digest)


def _prepared_observation(stage,observed,number,public,base,head,digest):
    pr=observed["github"]
    require(pr["state"]=="open" and not pr["merged"] and pr["base"]==base
            and observed["linear"]["state"]=="In Review","OffMenu original source PR not retained")
    return dict(pr=int(number),base=base,head=head,tree=digest,paths=stage["paths"],
                public_branch=public)


def prepare_original_pr(stage, transport, *, check_scope, linear_read, receiver):
    """Call existing protected publisher's explicitly scoped PR-only phase.

    The trusted parent configures the same existing publisher function and
    effect receiver, with this exact repository, receipt namespace, owner
    check and immutable original stage. No merge is issued here; existing
    incumbent source validation must run against the returned original PR.
    """
    require(transport["REPO"]==REPO and transport.get("PUBLIC_SELECTOR")=="offmenu"
            and transport.get("ALLOW_REBASE") is False,"OffMenu original transport mismatch")
    scoped=stage_projection(stage)
    scope=scoped if scoped is not None else SCOPE[stage["issue_id"]]
    return _prepare_original_pr(stage,transport,scope,check_scope=check_scope,receiver=receiver,
        destination=lambda phase,number,public,base,head,path,digest,**kw:prepare_destination(
          stage,transport["api"],linear_read,phase,number,public,base,head,path,digest,**kw))


def prepare_profile_original_pr(staged,pinned,enrollment,transport,*,read_fresh_authority,
                                check_scope,linear_read,receiver):
    """Dormant explicit v2 preparation; same incumbent PR-only custody.

    Actual owner profile selection must already exist under its immutable
    current enrollment. No PR call is attempted with absent owner evidence.
    """
    initial=profile_transport_scope(staged,pinned,read_fresh_authority(),enrollment)
    stage=initial["stage"]
    scope=(stage["identifier"],tuple(stage["owner_profile_projection"]["source_authority"]["paths"]))
    def destination(phase,number,public,base,head,path,digest,**kw):
        require(phase=="before" and path in (None,"-") and
                (base,head,digest)==(stage["base"],stage["head"],stage["tree"]) and
                public==stage["public_branch"],"OffMenu profile original preparation scope")
        current=profile_transport_scope(staged,pinned,read_fresh_authority(),enrollment)
        require(current==initial,"profile original transport changed")
        observed=_original_observation(stage,{"github":{"number":int(number)}},transport["api"],linear_read,scope)
        return _prepared_observation(stage,observed,number,public,base,head,digest)
    return _prepare_original_pr(stage,transport,scope,check_scope=check_scope,receiver=receiver,destination=destination)


def _prepare_original_pr(stage,transport,scope,*,check_scope,receiver,destination):
    require(transport["REPO"]==REPO and transport.get("PUBLIC_SELECTOR")=="offmenu"
            and transport.get("ALLOW_REBASE") is False,"OffMenu original transport mismatch")
    key,paths=scope
    require(stage["identifier"]==key and bool(stage["paths"]) and stage["paths"]==sorted(set(stage["paths"]))
            and set(stage["paths"])<=set(paths),"OffMenu exact source issue")
    receiver_key=(stage["run_id"], stage["head"], stage["branch"])
    require(all(isinstance(x,str) and x for x in receiver_key),"OffMenu original run identity")
    transport["destination_readback"]=destination
    result=transport["publish"](stage["stage"],stage["branch"],stage["base"],stage["head"],
        None,stage["tree"],check_scope=check_scope,run_identity=stage["run_id"],
        effect_receiver=receiver,prepare_only=True)
    require(result["head"]==stage["head"] and result["base"]==stage["base"]
            and result["tree"]==stage["tree"] and result["paths"]==stage["paths"]
            and result["public_branch"]=="feature/"+stage["identifier"].lower()+"-"+stage["head"][:12],
            "OffMenu original preparation readback changed")
    return result


def run_owner(runtime, stage, material_ref, *, api, linear_read, complete_issue, receiver, complete_issue_owns_custody=False):
    """Invoke actual incumbent Controller/Gateway through typed parent RPC."""
    retained = material_read(material_ref["path"], material_ref["sha256"], Path(runtime["claimRoot"]))
    return _run_owner(runtime,stage,material_ref,retained,
        observe=lambda:original_observation(stage,retained,api,linear_read),
        api=api,complete_issue=complete_issue,receiver=receiver,
        complete_issue_owns_custody=complete_issue_owns_custody)


def run_profile_owner(runtime,staged,pinned,enrollment,material_ref,*,read_fresh_authority,
                      prepared,history,verdict_raw,actors,base_policy,base_capacity,
                      base_workflows,head_workflows,api,linear_read,receiver,
                      complete_issue=None,readback_only=False):
    """Explicit future existing owner invocation; no caller/model authority.

    Caller independently verifies enrolled owner, reviewed artifact/script
    generation, immutable prepared PR and independent native review. Supply
    the incumbent fresh-authority callback, not a cached/caller-supplied scope.
    Existing effect receiver remains the sole merge lock. Done requires the
    separately retained actual owner full-issue acceptance record.
    """
    from offmenu_profile_flow import settlement_profile_material,profile_full_acceptance
    retained=material_read(material_ref["path"],material_ref["sha256"],Path(runtime["claimRoot"]))
    fresh=read_fresh_authority()
    initial=profile_transport_scope(staged,pinned,fresh,enrollment,settlement=True)
    stage=initial["stage"];proof=initial["proof"]
    from offmenu_profile_selection import _read
    saved,_=_read(enrollment["validation_root"],"offmenu-prepared-"+proof["request"]["operation_key"]+".json")
    require(saved==prepared,"exact independently retained prepared profile original absent")
    recomputed=settlement_profile_material(staged,pinned,fresh,enrollment,prepared,history,verdict_raw,
        actors=actors,base_policy=base_policy,base_capacity=base_capacity,base_workflows=base_workflows,
        head_workflows=head_workflows,trusted_head=stage["head"],trusted_tree=stage["tree"],
        tracked_test_blobs=proof["tracked_test_blobs"],outputs=proof["validation"]["outputs"])
    key=recomputed["operation_key"];acceptance=retained.get("full_issue_acceptance")
    require(recomputed["stage"]==stage and recomputed["material"]==retained
            and (acceptance is None or callable(complete_issue))
            and (not readback_only or acceptance is not None)
            and Path(material_ref["path"])==Path(runtime["claimRoot"])/("offmenu-reviewed-"+key+".json"),
            "immutable independently reviewed profile material differs")
    scope=(stage["identifier"],tuple(stage["owner_profile_projection"]["source_authority"]["paths"]))
    def observe():
        # Existing parent invokes this under its effect lock immediately
        # before merge; recheck the current source, owner and immutable proof.
        current=profile_transport_scope(staged,pinned,read_fresh_authority(),enrollment,settlement=True)
        require(current==initial and material_read(material_ref["path"],material_ref["sha256"],Path(runtime["claimRoot"]))==retained
                and profile_full_acceptance(enrollment["validation_root"],key,stage,retained["publisher_owner"])==acceptance,
                "profile owner transport changed")
        obs=_original_observation(stage,retained,api,linear_read,scope)
        if readback_only:
            require(obs["github"]["merged"] is True and obs["linear"]["state"]=="Done",
                    "profile Done original readback only")
        return obs
    def no_done(*args,**kwargs):
        raise ValueError("profile full issue acceptance not enrolled")
    transport=dict(proof=proof,ownerConfigSHA=initial["owner_config_sha256"])
    if acceptance is not None:transport["fullIssueAcceptance"]=dict(operation_key=key,receipt=acceptance)
    return _run_owner(runtime,stage,material_ref,retained,observe=observe,api=api,
        complete_issue=complete_issue if acceptance is not None else no_done,
        receiver=receiver,complete_issue_owns_custody=acceptance is not None,
        profile_transport=transport)


def _run_owner(runtime,stage,material_ref,retained,*,observe,api,complete_issue,receiver,
               complete_issue_owns_custody,profile_transport=None):
    node = Path(runtime["node"])
    info = node.lstat()
    require(node.is_absolute() and node.resolve() == node and stat.S_ISREG(info.st_mode)
            and not (info.st_mode & 0o022) and digest(node.read_bytes()) == runtime["nodeHash"],
            "OffMenu approved Node runtime identity")
    key = stage["identifier"]
    original = stage["issue_id"]
    number = retained["github"]["number"]
    def invoke(action,args):
        if action=="observe" and args==[]:
            return observe()
        if action=="getPullRequest" and args==[REPO,number]:
            pr=observe()["github"]
            return dict(merged=pr["merged"],head_sha=pr["head"],base_sha=pr["base"],
                        base=pr["base_branch"],head=pr["head_branch"],draft=pr["draft"],
                        mergeable=pr["mergeable"])
        if action=="mergePullRequest" and args==[dict(repository_full_name=REPO,pr_number=number,
                expected_head_sha=stage["head"],merge_method="merge")]:
            # Existing Controller has already persisted the original intent;
            # protect the actual effect within the incumbent host egress lock.
            with receiver.egress():
                pr=observe()["github"]
                require(not pr["merged"] and pr["state"]=="open" and pr["base"]==stage["base"]
                        and pr["mergeable"] is True,"OffMenu exact original merge changed")
                return api(f"repos/{REPO}/pulls/{number}/merge","-X","PUT",
                           "-f","sha="+stage["head"],"-f","merge_method=merge",timeout=60)
        if action=="completeIssue" and len(args)==2 and args[0]==original:
            require(profile_transport is None or (retained.get("full_issue_acceptance") is not None
                    and profile_transport.get("fullIssueAcceptance")==dict(
                      operation_key=retained["validation"]["operation_key"],receipt=retained["full_issue_acceptance"])),
                    "profile full issue acceptance not enrolled")
            meta=args[1]
            require(meta["validation_operation_key"]==retained["validation"]["operation_key"]
                    and _sha(meta["merge_commit_sha"]),"OffMenu exact settlement scope")
            with receiver.egress():
                obs=observe()
                require(obs["github"].get("merge_commit_sha")==meta["merge_commit_sha"]
                        and obs["develop_contains_merge"] is True
                        and obs["merge_commit"]["parents"]==[stage["base"],stage["head"]]
                        and obs["merge_commit"]["tree"]==stage["tree"],"OffMenu canonical settlement absent")
                if not complete_issue_owns_custody:
                    return complete_issue(original,meta)
            # The ordinary protected callback owns its durable per-effect
            # receiver. Avoid nesting the receiver lock; callback rechecks
            # the same canonical original inside its own authorization.
            return complete_issue(original,meta)
        raise ValueError("OffMenu foreign typed effect")
    config=dict(runtime={k:v for k,v in runtime.items() if k not in ("node","nodeHash")},
                stage=stage,materialRef=material_ref)
    if profile_transport is not None:
        config["profileTransport"]=profile_transport
    child=subprocess.Popen([str(node),str(HERE/"offmenu-owner-rpc.mjs")],
        env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"},stdin=subprocess.PIPE,stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,bufsize=0,start_new_session=True)
    parser=selectors.DefaultSelector()
    parser.register(child.stdout,selectors.EVENT_READ)
    def write(value):
        raw=json.dumps(value).encode()+b"\n"
        require(len(raw)<=MAX,"OffMenu owner IPC bound")
        offset=0
        while offset<len(raw):
            count=os.write(child.stdin.fileno(),raw[offset:])
            require(count>0,"OffMenu owner IPC write")
            offset+=count
    try:
        write(config)
        deadline=time.monotonic()+600
        buffer=b"";sequence=0
        while time.monotonic()<deadline:
            ready=parser.select(timeout=min(1,max(0,deadline-time.monotonic())))
            if not ready:
                continue
            block=os.read(child.stdout.fileno(),65536)
            if not block:break
            buffer+=block
            require(len(buffer)<=MAX,"OffMenu owner IPC bound")
            while b"\n" in buffer:
                line,buffer=buffer.split(b"\n",1)
                reply=json.loads(line)
                if set(reply)=={"result"}:
                    return reply["result"]
                if set(reply)=={"held"}:
                    raise ValueError("OffMenu original held")
                if set(reply)!={"id","action","args"} or reply["id"]!=sequence+1:
                    raise ValueError("OffMenu owner RPC identity")
                sequence+=1
                try:
                    result=invoke(reply["action"],reply["args"])
                    write(dict(id=sequence,ok=True,value=result))
                except Exception:
                    # Never report that an unconfirmed effect was refused:
                    # gateway/Controller retains the original as uncertain.
                    write(dict(id=sequence,ok=False))
        raise ValueError("OffMenu original RPC outcome unconfirmed")
    finally:
        parser.close()
        child.stdin.close()
        if child.poll() is None:
            try:os.killpg(child.pid,signal.SIGTERM)
            except ProcessLookupError:pass
        try:child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:os.killpg(child.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            child.wait()
