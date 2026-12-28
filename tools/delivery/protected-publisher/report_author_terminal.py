"""Exact failed report author terminal predecessor; never a successful report.

This pure verifier checks the immutable owner archive/marker and raw prior
reservation. The incumbent protected owner must separately establish current
authority/dependencies/effect custody and source-free new report review.
"""
import base64
import datetime
import hashlib
import json
import os
import re
import stat
from pathlib import Path

PHASE="report-author-provider-terminal-no-delivery"
MARKER_PREFIX="report-author-terminal:"
SUCCESSOR_PREFIX="evidence-author-terminal:"
RECEIPT_ORDER=("version","phase","issue_id","identifier","original_run_id","base","tree","history_sha256","journal_sha256","packet_sha256")
PACKET_FIELDS=set("version phase issue_id identifier route_key repository branch original_run_id description_sha256 base tree journal_sha256 launcher_sha256 config_sha256 session_sha256 session_store_key session_busy_ms session_idle_ms idle_outcome error_type http_status assistant_error_sha256 idle_error_sha256 user_message_count assistant_message_count idle_message_count session_part_count job_count tools clean_source report_absent source_stage_absent local_staged_ref_absent protected_report_acceptance_absent receiver_intent_count".split())
OVERSIZED_FIELDS={"failure_class","limit_tpm","requested_tpm"}
def packet_failure(p):
    if type(p.get("version")) is not int or type(p.get("http_status")) is not int or p["http_status"]!=429:
        return False
    if p["version"]==1:
        return set(p)==PACKET_FIELDS and p.get("error_type")=="provider.rate-limit"
    return (p["version"]==2 and p.get("route_key")=="cloud-report" and set(p)==PACKET_FIELDS|OVERSIZED_FIELDS
            and p.get("error_type")=="provider.invalid-request" and p.get("failure_class")=="groq-tpm-request-too-large"
            and type(p.get("limit_tpm")) is int and type(p.get("requested_tpm")) is int
            and 0<p["limit_tpm"]<p["requested_tpm"]<=999999999)

REPORT_ROUTES_NAME="report-routes.json"
REPORT_ROUTE_FIELDS={"project_id","repository","reviewer","project_slug","owner","evidence_only","team_id","team_key","base","launcher_sha256s"}

def require(ok,why):
    if not ok:raise ValueError(why)

def report_route_spec(route):
    """Use only the protected installed report enrollment as the allowlist."""
    script=Path(__file__).resolve()
    path=script.with_name(REPORT_ROUTES_NAME)
    require(script.name=="report_author_terminal.py" and path.name==REPORT_ROUTES_NAME
            and path.parent==script.parent,"report route enrollment path differs")
    pre=path.lstat()
    require(stat.S_ISREG(pre.st_mode) and pre.st_uid==os.geteuid() and stat.S_IMODE(pre.st_mode)==0o600
            and pre.st_nlink==1 and 0<pre.st_size<=65536,"report route enrollment is not a private regular file")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as source:
        info=os.fstat(source.fileno())
        require((info.st_dev,info.st_ino,info.st_mode,info.st_uid,info.st_nlink,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
                ==(pre.st_dev,pre.st_ino,pre.st_mode,pre.st_uid,pre.st_nlink,pre.st_size,pre.st_mtime_ns,pre.st_ctime_ns),"report route enrollment changed before read")
        raw=source.read(pre.st_size+1)
        post=os.fstat(source.fileno())
    require(len(raw)==pre.st_size and (post.st_dev,post.st_ino,post.st_mode,post.st_uid,post.st_nlink,post.st_size,post.st_mtime_ns,post.st_ctime_ns)
            ==(pre.st_dev,pre.st_ino,pre.st_mode,pre.st_uid,pre.st_nlink,pre.st_size,pre.st_mtime_ns,pre.st_ctime_ns),"report route enrollment changed during read")
    data=json.loads(raw,object_pairs_hook=_unique);key=route.get("key")
    require(type(data) is dict and type(key) is str and re.fullmatch(r"[a-z][a-z0-9-]*",key) and key in data,"report route is not enrolled")
    spec=data[key]
    require(type(spec) is dict and set(spec)==REPORT_ROUTE_FIELDS and type(spec["evidence_only"]) is bool
            and all(type(value) is str and value for name,value in spec.items() if name not in {"evidence_only","launcher_sha256s"})
            and type(spec["launcher_sha256s"]) is list and bool(spec["launcher_sha256s"])
            and all(type(value) is str and re.fullmatch(r"[a-f0-9]{64}",value) for value in spec["launcher_sha256s"]),"invalid report route enrollment")
    require((route.get("project_id"),route.get("clone_url"),route.get("reviewer_profile"),route.get("team_id"),route.get("source_owner_id"),route.get("base_branch"))
            ==(spec["project_id"],spec["repository"],spec["reviewer"],spec["team_id"],spec["owner"],spec["base"]),"report route enrollment differs")
    require(not spec["evidence_only"] or route.get("source_evidence_only") is True,"report route evidence mode differs")
    return spec

def sha(raw):return hashlib.sha256(raw).hexdigest()

def _hash(x,n=64):return type(x) is str and re.fullmatch(r"[a-f0-9]{"+str(n)+r"}",x) is not None

def _run(x):return type(x) is str and re.fullmatch(r"run-[a-f0-9]+",x) is not None

def _unique(pairs):
    d={}
    for k,v in pairs:
        require(k not in d,"report terminal duplicate JSON field");d[k]=v
    return d

def _json(raw):
    require(type(raw) is bytes and 0<len(raw)<=1024*1024,"report terminal raw extent")
    v=json.loads(raw,object_pairs_hook=_unique,parse_constant=lambda _: (_ for _ in ()).throw(ValueError("report terminal invalid number")))
    require(type(v) is dict,"report terminal raw object")
    return v

def _compact(x):
    # Only archive envelope and receipt use this Go struct order. Raw old
    # history/journal/packet remain base64 bytes, never reserialized.
    return json.dumps(x,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()

def _decode(x):
    require(type(x) is str,"report terminal raw base64 field")
    raw=base64.b64decode(x,validate=True)
    require(base64.b64encode(raw).decode()==x and 0<len(raw)<=1024*1024,"report terminal canonical base64 differs")
    return raw

def _ms(s):
    v=datetime.datetime.fromisoformat(s.replace('Z','+00:00'));require(v.tzinfo is not None,"report terminal timestamp zone missing")
    return int(v.timestamp()*1000)

def archive_name(uid,run):
    require(re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",uid) and _run(run),"report terminal archive identity")
    return "report-author-terminal-"+sha((uid+"\0"+run).encode())+".json"

def terminal_archive_proof(pinned,failed,archive_raw,journal_raw):
    """Authenticate exact historical failed-row/journal/packet and host marker.

    Packet is an independently owner-produced immutable observation; this
    function never substitutes it for a fresh owner/source/effect check.
    """
    a=pinned["source_authority"];r=pinned["route"];launch=pinned["native_launch"]
    uid=pinned["issue_id"];ident=pinned["identifier"];old=launch["run_id"]
    spec=report_route_spec(r)
    require(r["team_id"]==spec["team_id"] and r["source_owner_id"]==spec["owner"] and r["base_branch"]==spec["base"]
            and (not spec["evidence_only"] or r.get("source_evidence_only") is True)
            and a["owner_id"]==spec["owner"] and a["issue_id"]==uid and a["team_id"]==spec["team_id"] and a["project_id"]==r["project_id"]
            and a["repository"]==r["clone_url"] and a["public"] is True and a["ordinary_source"] is False and a["evidence_only"] is True and _hash(a["description_sha256"]),
            "report terminal owner report scope differs")
    require(_run(old) and failed["runID"]==old==failed["nativeOriginalRunID"] and failed["Identifier"]==ident
            and not failed.get("Kind") and failed["Status"]=="failed" and not failed.get("nativeClaimStage")
            and failed["branchName"]==pinned["branch_name"] and failed["profileName"]==failed["nativeProviderProfile"]==launch["profile"]
            and failed["Backend"]==launch["backend"] and failed.get("pool",failed.get("Pool",""))==launch["pool"]
            and failed.get("WorkerHost","")==launch.get("host","")
            and bool(launch.get("session")) and failed["agentSessionID"]==failed["nativeExitSessionID"]==launch["session"]
            and type(failed.get("TurnCount")) is int and failed["TurnCount"]==1
            and not any(failed.get(k) for k in ("nativeResumed","nativeVerifiedUnsent","nativeSessionMismatch","evidencePending","publicationPending","PRURL","reviewVerdict")),
            "report terminal old failed author identity differs")
    prior=failed["repositoryRoute"]
    require(not prior.get("native_stages") and all(prior.get(k)==pinned.get(k) for k in ("issue_id","identifier","branch_name","route","native_launch","source_authority")),"report terminal old original route differs")
    archive=_json(archive_raw);require(set(archive)=={"receipt","history","journal","packet"},"report terminal archive wire keys differ")
    history,archived_journal,packet_raw=(_decode(archive[k]) for k in ("history","journal","packet"))
    require(_json(history)==failed and archived_journal==journal_raw,"report terminal historical raw row/reservation differs")
    j=_json(journal_raw)
    require(j.get("issue_id")==uid and j.get("run_id")==j.get("role_original_run")==old and j.get("phase")=="reserved"
            and j.get("role")=="read" and j.get("stage")=="evidence" and j.get("role_profile")==launch["profile"]
            and type(j.get("turn")) is int and j["turn"]==1 and j.get("session")=="" and j.get("exit") is None and not j.get("stream_sha256")
            and all(_hash(j.get(k)) for k in ("launcher_sha256","config_sha256","prompt_sha256")),"report terminal original reserved model differs")
    p=_json(packet_raw)
    require(packet_failure(p) and p["phase"]==PHASE
            and p["issue_id"]==uid and p["identifier"]==ident and p["route_key"]==r["key"] and p["repository"]==r["clone_url"]
            and p["branch"]==pinned["branch_name"] and p["original_run_id"]==old and p["description_sha256"]==a["description_sha256"]
            and p["journal_sha256"]==sha(journal_raw) and p["launcher_sha256"]==j["launcher_sha256"] and p["config_sha256"]==j["config_sha256"]
            and p["session_sha256"]==sha(launch["session"].encode()) and _hash(p["session_store_key"])
            and _hash(p["base"],40) and _hash(p["tree"],40),"report terminal exact packet source/session differs")
    require(all(type(p[k]) is int for k in ("session_busy_ms","session_idle_ms","http_status","user_message_count","assistant_message_count","idle_message_count","session_part_count","job_count","receiver_intent_count"))
            and _ms(failed["StartedAt"])<=p["session_busy_ms"]<=p["session_idle_ms"]<=_ms(failed["FinishedAt"])+1000
            and p["idle_outcome"]=="failed" and packet_failure(p)
            and _hash(p["assistant_error_sha256"]) and p["assistant_error_sha256"]==p["idle_error_sha256"]
            and p["user_message_count"]==p["idle_message_count"]==1 and p["assistant_message_count"]>=1
            and p["session_part_count"]==p["job_count"]==p["receiver_intent_count"]==0
            and all(p[k] is True for k in ("clean_source","report_absent","source_stage_absent","local_staged_ref_absent","protected_report_acceptance_absent")),
            "report terminal no source/delivery effect packet differs")
    tools=p["tools"];require(type(tools) is list,"report terminal tool inventory absent")
    seen=set()
    for t in tools:
        require(type(t) is dict and set(t)=={"name","status","count"} and t["name"] in ("read","glob","grep")
                and t["status"] in ("completed","error") and type(t["count"]) is int and t["count"]>0
                and (t["name"],t["status"]) not in seen,"report terminal read-only tool inventory differs")
        seen.add((t["name"],t["status"]))
    require(bool(tools)==(p["assistant_message_count"]>1),"report terminal message/tool inventory differs")
    expected=dict(version=1,phase=PHASE,issue_id=uid,identifier=ident,original_run_id=old,base=p["base"],tree=p["tree"],
                  history_sha256=sha(history),journal_sha256=sha(journal_raw),packet_sha256=sha(packet_raw))
    require(archive["receipt"]==expected and all(type(archive["receipt"][k]) is type(expected[k]) for k in RECEIPT_ORDER),"report terminal exact receipt differs")
    envelope=dict(receipt={k:expected[k] for k in RECEIPT_ORDER},history=archive["history"],journal=archive["journal"],packet=archive["packet"])
    require(_compact(envelope)==archive_raw,"report terminal canonical archive envelope differs")
    marker=dict(stage=MARKER_PREFIX+old,run_id="run-"+sha((uid+"\0"+old+"\0"+MARKER_PREFIX).encode())[:16],
                **{k:launch[k] for k in ("profile","backend","pool","host","command_sha256")},
                correction_author_run_id=old,correction_base=p["base"],correction_tree=p["tree"],
                correction_failure_sha256=sha(_compact(expected)),correction_archive_ref=sha(archive_raw))
    return expected,marker,p,j


def terminal_successor_claim(pinned,marker,successor):
    old=marker["correction_author_run_id"];stage=SUCCESSOR_PREFIX+old
    require(marker["stage"] not in pinned.get("native_stages",{}),"report terminal unexpected fabricated host stage")
    claim=pinned["native_stages"].get(stage,{})
    require(claim.get("stage")==stage and claim.get("run_id")==successor["runID"] and _run(claim.get("run_id"))
            and claim["run_id"] not in (old,marker["run_id"]) and claim.get("role_profile")==successor["profileName"]
            and claim.get("session")==successor["agentSessionID"]==successor["nativeExitSessionID"]
            and bool(claim.get("session")) and claim["session"]!=pinned["native_launch"]["session"]
            and all(claim.get(k)==marker[k] for k in ("correction_author_run_id","correction_base","correction_tree","correction_failure_sha256","correction_archive_ref"))
            and not any(claim.get(k) for k in ("reviewed_evidence_sha","reviewed_evidence_input_sha")),"report terminal distinct fresh author differs")
    return stage,claim
