"""Exact retrospective false-human-input evidence, never semantic verdict acceptance."""
import datetime
import hashlib
import json
from pathlib import Path
import re

PHASE="unqualified-report-review-false-input"
CUES=("please","you","your","yours","reply","choose","select","approval required",
      "confirmation required","confirm whether","should we","shall we","let me know",
      "wait for","awaiting","approve or","approve the","approve this","reject or","pick",
      "which option","would you","can you","could you","need your","must decide","need a decision")

def need(ok,why="exact false-input report archive differs"):
    if not ok:raise ValueError(why)

def sha(raw):return hashlib.sha256(raw).hexdigest()
def timestamp(s):
    need(type(s) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})",s))
    return datetime.datetime.fromisoformat(s.replace("Z","+00:00"))
def no_human(s):
    return type(s) is str and bool(s.strip()) and not any(x in s for x in ("?","\0","<!-- itervox:needs-input -->")) and not any(" "+x+" " in (" "+s.lower()+" ") for x in CUES)

def retrospective_narration(text,identifier,role,v):
    """Mirror only the two observed native forms; no equality to verdict inferred."""
    if type(text) is not str or "<!-- itervox:needs-input -->" in text:return False
    if v.get("verdict")!="block" or type(v.get("reasons")) is not list or not v["reasons"] or type(v.get("comments")) is not list or not v["comments"]:return False
    if not all(no_human(x) for x in v["reasons"]) or not all(type(x) is dict and no_human(x.get("body")) for x in v["comments"]):return False
    lines=[x.strip() for x in text.strip().splitlines() if x.strip()]
    path="/work/.itervox/review/"+identifier+"/"+role+"/verdict.json"
    try:
        if len(lines)==3:
            pat=re.compile(r"^- `([^`]+)` — (.+) Why: (.+) Alternative considered: (.+)$")
            labels=["Verified report claims against ","Recorded verdict `block`.","Skipped writing handoff/decisions files."]
            for j,line in enumerate(lines):
                m=pat.fullmatch(line)
                if not m or not all(no_human(m[k]) for k in (2,3,4)):return False
                timestamp(m[1])
                if (j==0 and not m[2].startswith(labels[j])) or (j>0 and m[2]!=labels[j]):return False
                if j==1 and (not m[4].startswith("`approve`") or "; rejected because " not in m[4]):return False
                if j==2 and "; rejected per the sandbox rule" not in m[4]:return False
            return True
        pat=re.compile(r"^([1-9][0-9]?)\. `([^`]+)` – (.+) – (.+) – alternative was to (.+)$")
        i=0
        while i<len(lines):
            m=pat.fullmatch(lines[i])
            if not m:break
            if m[1]!=str(i+1) or not all(no_human(m[k]) for k in (3,4,5)):return False
            timestamp(m[2]);i+=1
        if not i or i>=len(lines) or lines[i]!="**Block reasons (as written to `"+path+"`):**":return False
        i+=1
        for _ in v["reasons"]:
            if i>=len(lines) or not lines[i].startswith("- ") or not no_human(lines[i][2:]):return False
            i+=1
        return i==len(lines)-1 and lines[i]=="**Verdict file status:** `"+path+"` was written and read-confirmed with the full `block` JSON including line-referenced comments."
    except (ValueError,TypeError):return False

def verify_archive(pinned,author,reviewer,record,report_raw,reg,expected,role,*,read_private,verify_transport):
    uid=pinned["issue_id"];source=reviewer["runID"];stages=pinned["native_stages"];old=stages[expected]
    fresh="review:"+role+":evidence-false-input:"+source;new=stages[fresh]
    name="evidence-false-input-"+sha((uid+"\0"+source).encode())
    raw=read_private(reg/(name+".json"),limit=1024*1024);r=json.loads(raw)
    paths={n:read_private(reg/(name+"."+n),limit=1024*1024) for n in ("history","input","route","baseline","verdict","detector","comments")}
    q=json.loads(paths["input"]);baseline=json.loads(paths["baseline"]);v=json.loads(paths["verdict"]);comments=json.loads(paths["comments"])
    need(author.get("nativeClaimStage","").startswith("evidence-author-terminal:") and expected=="review:"+role+":evidence:"+author["runID"]
         and r==dict(version=1,phase=PHASE,issue_id=uid,identifier=pinned["identifier"],source_run_id=source,
              source_stage=expected,source_session=reviewer["agentSessionID"],host_run_id="",author_run_id=author["runID"],
              base=record["base"],tree=record["tree"],report_sha256=record["handoff_sha256"],report_input_sha256=sha(report_raw),
              model_sha256=r.get("model_sha256"),question_key=q.get("QuestionCommentKey"),
              **{n+"_sha256":sha(b) for n,b in paths.items()})
         and json.loads(paths["history"])==reviewer and json.loads(paths["route"])==reviewer["repositoryRoute"]
         and reviewer["repositoryRoute"]==dict(pinned,native_stages={k:stages[k] for k in (author["nativeClaimStage"],expected)})
         and new.get("stage")==fresh and new.get("evidence_false_input_run_id")==source
         and new.get("evidence_false_input_archive_sha256")==sha(raw) and new.get("run_id") not in (source,author["runID"])
         and new.get("role_profile")==old.get("role_profile")==role
         and old.get("run_id")==source==reviewer.get("nativeOriginalRunID")
         and old.get("session")==reviewer.get("agentSessionID")==reviewer.get("nativeExitSessionID")
         and bool(old.get("session")) and new.get("session") not in (old["session"],author.get("agentSessionID"))
         and new.get("reviewed_evidence_sha")==old.get("reviewed_evidence_sha")==record["handoff_sha256"]
         and new.get("reviewed_evidence_input_sha")==old.get("reviewed_evidence_input_sha")==sha(report_raw)
         and reviewer.get("Status")=="input_required" and reviewer.get("Kind")=="reviewer" and reviewer.get("TurnCount")==1
         and reviewer.get("TotalTokens",0)>0 and not any(reviewer.get(k) for k in ("reviewVerdict","reviewNoSourceStage","reviewArtifactMissing","reviewedVerdictSHA","reviewedHead","reviewedTree","reviewedEvidenceSHA","reviewedEvidenceInputSHA","publicationPending","PRURL","evidencePending","CommentCount","nativeResumed","nativeSessionMismatch")),
         "false-input prior unqualified reviewer or distinct successor differs")
    need(q.get("IssueID")==uid and q.get("Identifier")==pinned["identifier"] and q.get("BranchName")==record["branch"]
         and q.get("SessionID")==reviewer["agentSessionID"] and q.get("Reviewer") is True and q.get("ProfileName")==role
         and q.get("Backend")==reviewer.get("Backend") and q.get("WorkerHost","")==reviewer.get("WorkerHost","")
         and bool(q.get("QuestionCommentKey")) and type(q.get("Command")) is str
         and sha(q["Command"].encode())==old["command_sha256"] and not any(q.get(k) for k in ("QuotaCustody","GuardrailApprovalID","NativeStageWaitRunID","NativeStageWaitSHA")),
         "false-input original queued question identity differs")
    queued=timestamp(q["QueuedAt"]);prefix,sep,rest=paths["detector"].decode().partition(' level=INFO msg="worker: fallback detector queued issue for user input" ')
    need(sep and prefix.startswith("time=") and rest=="issue_id="+uid+" issue_identifier="+pinned["identifier"]+' reason="mentions confirmation or approval; includes reply options"',"false-input original fallback detector differs")
    t=timestamp(prefix[5:]);one=datetime.timedelta(seconds=1)
    need(timestamp(reviewer["StartedAt"])<=t<=timestamp(reviewer["FinishedAt"])+one and queued-one<=t<=queued+one,"false-input detector original time differs")
    need(type(comments) is list and all(type(c) is dict and set(c)=={"id","at","body_sha256","question"} and bool(c["id"])
          and re.fullmatch(r"[a-f0-9]{64}",c["body_sha256"]) and type(c["question"]) is bool for c in comments)
         and len({c["id"] for c in comments})==len(comments) and all(c["question"] or timestamp(c["at"])<queued for c in comments)
         and sum(c["question"] for c in comments)<=1
         and (not q.get("QuestionCommentID") or [c["id"] for c in comments if c["question"]]==[q["QuestionCommentID"]]),
         "false-input exact no-user-reply evidence differs")
    need(baseline.get("head")==record["base"] and baseline.get("tree")==record["tree"] and baseline.get("status_captured") is True
         and baseline.get("reflog_captured") is True and not baseline.get("dirty") and type(baseline.get("remote_refs")) is dict
         and type(baseline.get("reflog_count")) is int and baseline["reflog_count"]>=0,"false-input original source baseline differs")
    need(retrospective_narration(q["Context"],pinned["identifier"],role,v),"false-input queued narration is not exact finite retrospective shape")
    model_path=reg/("model-turn-"+sha(uid.encode())+"-"+sha((source+"\0"+"1").encode())+".json")
    model_raw=read_private(model_path);model=json.loads(model_raw)
    need(sha(model_raw)==r["model_sha256"] and model.get("issue_id")==uid and model.get("run_id")==model.get("role_original_run")==source
         and model.get("phase")=="finished" and type(model.get("exit")) is int and model["exit"]==0
         and model.get("role")=="review" and model.get("stage")==expected and model.get("role_profile")==role and model.get("turn")==1
         and not model.get("session") and re.fullmatch(r"[a-f0-9]{64}",model.get("stream_sha256","")),"false-input original completed reviewer model differs")
    verify_transport(pinned,model)
    return fresh
