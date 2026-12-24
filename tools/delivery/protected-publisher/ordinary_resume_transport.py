"""Exact ordinary same-session handoff-only transport receipt; no external action."""
import base64, hashlib, json, re
from datetime import datetime, timezone
from pathlib import Path
OLD="68906d34474432bdb30e7cacfe04b69d46792a1035499088c0b9b1b5373ed479"
NEW="c865cba1b93b1f6a901c0cccfeeb50bc711b955d3e5e34c7dd6396942bf45e75"
sha=lambda x:hashlib.sha256(x).hexdigest()
def need(ok):
    if not ok:raise SystemExit("ordinary retained resume transport differs")
def decode(raw):
    def unique(pairs):
        out={}
        for k,v in pairs:
            need(k not in out);out[k]=v
        return out
    return json.loads(raw,object_pairs_hook=unique)
def digest(s):return type(s) is str and bool(re.fullmatch(r"[a-f0-9]{64}",s))
def runid(s):return type(s) is str and bool(re.fullmatch(r"run-[a-f0-9]+",s))
def timepoint(v):
    need(type(v) is str and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})",v)))
    try:return datetime.fromisoformat(v.replace("Z","+00:00")).astimezone(timezone.utc)
    except ValueError:need(False)
def verify(pinned, bridge, reg, history, private_read, source_file, source_config, *, completed=None):
    a=pinned["native_launch"];auth=pinned.get("source_authority",{});route=pinned["route"]
    uid=pinned["issue_id"];ident=pinned["identifier"];branch=pinned["branch_name"]
    fields={"run_id","original_run_id","failed_run_id","session_sha256","reply_sha256","question_sha256","context_sha256","pending_queued_at","archive_sha256","history_sha256","original_model_sha256","handoff_metadata_sha256","source_base","source_tree","launcher","launcher_sha256","inputs_sha256","config_sha256"}
    need(type(bridge) is dict and set(bridge)==fields and auth.get("ordinary_source") is True and auth.get("evidence_only",False) is False and a.get("session") and not a.get("stage") and not a.get("host") and a.get("backend")=="opencode")
    rid,prior,failed=(bridge[k] for k in ("run_id","original_run_id","failed_run_id"))
    need(all(runid(x) for x in (rid,prior,failed)) and len({rid,prior,failed})==3 and prior==a["run_id"] and bridge["session_sha256"]==sha(a["session"].encode()))
    need(all(digest(bridge[k]) for k in ("session_sha256","reply_sha256","question_sha256","context_sha256","archive_sha256","history_sha256","original_model_sha256","handoff_metadata_sha256","launcher_sha256","inputs_sha256","config_sha256")) and bridge["launcher_sha256"]==NEW and all(re.fullmatch(r"[a-f0-9]{40}",bridge[k]) for k in ("source_base","source_tree")))
    queued=bridge["pending_queued_at"];need(type(queued) is str and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",queued)))
    try:need(datetime.strptime(queued,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).year>1)
    except ValueError:need(False)
    old=Path(route["trusted_launcher"]);new=Path(bridge["launcher"])
    gen=old.parents[3];need(old.name=="opencode" and old.parent.name=="local" and old.parents[1].name=="delivery" and old.parents[2].name=="tools" and digest(gen.name))
    need(new==gen.parent/(gen.name+"-handoff-"+NEW[:12])/"tools/delivery/local/opencode" and sha(source_file(old))==OLD and sha(source_file(new))==NEW)
    oldcfg,oldpolicy=source_config(old);newcfg,newpolicy=source_config(new)
    need(oldcfg==newcfg==bridge["config_sha256"] and oldpolicy==newpolicy)
    inputs=[]
    for v in route["trusted_inputs"]:
        p=Path(v)
        inputs.append(str(new.parent/p.relative_to(old.parent)) if p.is_relative_to(old.parent) and p!=old.parent else v)
    need(sha(json.dumps(inputs,separators=(",",":"),ensure_ascii=False).encode())==bridge["inputs_sha256"])
    archive=private_read(reg/("ordinary-resume-transport-"+sha((uid+"\0"+rid).encode())+".json"),limit=12*1024*1024)
    need(sha(archive)==bridge["archive_sha256"]);x=decode(archive)
    need(set(x)=={"history","metadata","question_key","pending_queued_at","context_sha256","reply_sha256"} and type(x["question_key"]) is str and bool(x["question_key"]) and sha(x["question_key"].encode())==bridge["question_sha256"] and all(x[k]==bridge[k] for k in ("pending_queued_at","context_sha256","reply_sha256")));oldraw=base64.b64decode(x["history"],validate=True);meta=x["metadata"].encode()
    need(sha(oldraw)==bridge["history_sha256"] and sha(meta)==bridge["handoff_metadata_sha256"])
    rows=decode(oldraw);metadata=decode(meta)
    need(type(rows) is list and len(rows)>=2 and type(metadata) is dict and bool(metadata))
    need(all(re.fullmatch(r"\.itervox/handoff/[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}\.[0-9]{3}Z_[A-Za-z0-9_-]+\.md",k) and digest(v) for k,v in metadata.items()))
    visible=[h for h in history if h.get("Identifier")==ident]
    need(visible[:len(rows)]==rows and rows[0]["runID"]==prior and rows[-1]["runID"]==failed and len({h["runID"] for h in rows})==len(rows))
    qtime=timepoint(queued)
    need(timepoint(rows[0]["FinishedAt"])<=qtime<=timepoint(rows[1]["StartedAt"]))
    for i,h in enumerate(rows):
        start,finish=timepoint(h["StartedAt"]),timepoint(h["FinishedAt"])
        need(start<=finish and (i==0 or timepoint(rows[i-1]["FinishedAt"])<start))
        oldroute=h["repositoryRoute"]
        need(h["Identifier"]==ident and h.get("branchName")==branch and h["SessionID"]==h["runID"] and h.get("nativeOriginalRunID")==prior and h.get("nativeProviderProfile")==h.get("profileName")==a["profile"] and h.get("Backend")==a["backend"] and h.get("pool","")==a["pool"] and h.get("WorkerHost","")==a["host"] and h.get("agentSessionID")==h.get("nativeExitSessionID")==a["session"] and not any(h.get(k) for k in ("nativeClaimStage","nativeSessionMismatch","nativeVerifiedUnsent","Kind","publicationPending","evidencePending","PRURL","commentCount","reviewVerdict")) and all(oldroute.get(k)==pinned.get(k) for k in ("issue_id","identifier","branch_name","route","source_authority","native_launch")))
        if i==0:need(h["Status"]=="input_required" and not h.get("nativeResumed") and h["TurnCount"]>0 and h["TotalTokens"]>0)
        else:need(h["Status"]=="failed" and h.get("nativeResumed") is True and all(type(h[k]) is int and h[k]==0 for k in ("TurnCount","TotalTokens","InputTokens","OutputTokens")))
    original_model=reg/("model-turn-"+sha(uid.encode())+"-"+sha((prior+"\0"+"1").encode())+".json")
    original_raw=private_read(original_model);oldmodel=decode(original_raw)
    need(sha(original_raw)==bridge["original_model_sha256"] and oldmodel.get("issue_id")==uid and oldmodel.get("run_id")==oldmodel.get("role_original_run")==prior and oldmodel.get("role")=="edit" and oldmodel.get("stage")=="" and oldmodel.get("role_profile")==a["profile"] and oldmodel.get("phase")=="finished" and oldmodel.get("exit")==0 and oldmodel.get("turn")==1 and oldmodel.get("session")=="" and oldmodel.get("launcher_sha256")==OLD and oldmodel.get("config_sha256")==oldcfg and digest(oldmodel.get("prompt_sha256")) and digest(oldmodel.get("stream_sha256")))
    handoff=decode(private_read(reg/("handoff-"+sha((uid+"\0"+prior).encode())+".json"),limit=12*1024*1024))
    need(set(handoff)=={"issue_id","run_id","sha256","contents"} and handoff["issue_id"]==uid and handoff["run_id"]==prior)
    body=base64.b64decode(handoff["contents"],validate=True)
    # This exact ordinary bridge has one nonzero original model and one
    # archived handoff. The zero-model failed continuations cannot mint
    # additional metadata. Bind its UTC millisecond name to original timing.
    need(sha(body)==handoff["sha256"] and len(metadata)==1)
    path,value=next(iter(metadata.items()))
    match=re.fullmatch(r"\.itervox/handoff/(\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}\.\d{3}Z)_"+re.escape(a["profile"].strip().replace(" ","-") or "agent")+r"\.md",path)
    need(match is not None and value==handoff["sha256"])
    stamp=match.group(1);when=timepoint(stamp[:11]+stamp[11:].replace("-",":"))
    start=timepoint(rows[0]["StartedAt"]);need(start.replace(microsecond=(start.microsecond//1000)*1000)<=when<=timepoint(rows[0]["FinishedAt"]))
    for file in reg.glob("model-turn-"+sha(uid.encode())+"-*.json"):
        j=decode(private_read(file)); run=j.get("run_id")
        need(run not in {h["runID"] for h in rows[1:]} and j.get("issue_id")==uid)
        if run==prior:need(file==original_model);continue
        if run==rid:
            need(j.get("role_original_run")==rid and j.get("role")=="edit" and j.get("stage")=="" and j.get("role_profile")==a["profile"] and j.get("phase")=="finished" and type(j.get("exit")) is int and j["exit"]==0 and j.get("session")==a["session"] and j.get("launcher_sha256")==NEW and j.get("config_sha256")==newcfg and digest(j.get("stream_sha256")) and digest(j.get("prompt_sha256")))
            continue
        # Later original-custody stages are separate reviewed roles. Their
        # exact journal identity must be both visible and in the durable
        # stage roster; no unrelated or unresolved journal enters this chain.
        matches=[h for h in visible[len(rows)+1:] if h.get("runID")==run]
        need(len(matches)==1);h=matches[0];stage=h.get("nativeClaimStage","");claim=pinned.get("native_stages",{}).get(stage,{})
        role={"reviewer":"review","automation":"read","":"edit"}.get(h.get("Kind",""))
        original=run if role=="edit" else claim.get("run_id")
        need(bool(stage) and runid(claim.get("run_id")) and h.get("nativeOriginalRunID")==claim.get("run_id") and role is not None and j.get("role")==role and j.get("role_original_run")==original and j.get("stage")==stage and j.get("role_profile")==claim.get("role_profile")==h.get("profileName") and j.get("phase")=="finished" and type(j.get("exit")) is int and digest(j.get("stream_sha256")) and digest(j.get("prompt_sha256")))
    if completed is not None:
        need(len(visible)>len(rows) and visible[len(rows)]==completed)
        need(completed.get("Identifier")==ident and completed.get("SessionID")==rid and completed.get("branchName")==branch and completed.get("nativeProviderProfile")==completed.get("profileName")==a["profile"] and completed.get("Backend")==a["backend"] and completed.get("pool","")==a["pool"] and completed.get("WorkerHost","")==a["host"] and not any(completed.get(k) for k in ("nativeClaimStage","nativeSessionMismatch","nativeVerifiedUnsent","Kind")) and all(completed.get("repositoryRoute",{}).get(k)==pinned.get(k) for k in ("issue_id","identifier","branch_name","route","source_authority","native_launch")) and timepoint(rows[-1]["FinishedAt"])<timepoint(completed["StartedAt"])<=timepoint(completed["FinishedAt"]))
        need(completed.get("runID")==rid and completed.get("nativeResumed") is True and completed.get("nativeOriginalRunID")==prior and completed.get("agentSessionID")==completed.get("nativeExitSessionID")==a["session"] and completed.get("TotalTokens",0)>0)
        matches=[]
        for file in reg.glob("model-turn-"+sha(uid.encode())+"-*.json"):
            j=decode(private_read(file))
            if j.get("run_id")==rid:
                need(j.get("issue_id")==uid and j.get("role_original_run")==rid and j.get("role")=="edit" and j.get("stage")=="" and j.get("role_profile")==a["profile"] and j.get("phase")=="finished" and type(j.get("exit")) is int and j["exit"]==0 and j.get("session")==a["session"] and j.get("launcher_sha256")==NEW and j.get("config_sha256")==newcfg and digest(j.get("stream_sha256")) and digest(j.get("prompt_sha256")))
                matches.append(j["turn"])
        need(matches and sorted(matches)==list(range(1,len(matches)+1)))
    return new
