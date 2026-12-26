#!/usr/bin/python3
"""Incumbent owner read-only historical report-author terminal observation.

Only the native owner process can invoke the installed manifest-bound module.
The module has no network, tracker, credential, publish or model operation.
"""
import base64
import collections
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath

TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"
OWNER = "ba297b04-d7be-4b25-b9ae-27cecdf3d411"
ROUTES = {
    "cix-public-general": ("9015ca89-b012-4b29-98f9-dbc17c9b8eb6", "https://github.com/cix-project/cix.git", "cix-reviewer"),
    "anqr-report": ("e780fce4-7412-4060-90bc-68b1fc000502", "https://github.com/maldous/anqr-v3.git", "anqr-reviewer"),
    "cloud-report": ("b434235f-cc3f-4077-b031-1ff52d7b63cf", "https://github.com/maldous/aldous-info-platform.git", "cloud-reviewer"),
}
# Narrow transport failure subtype, distinct from the incumbent v1 rate-limit.
_GROQ_TPM = re.compile(r"litellm\.RateLimitError: RateLimitError: GroqException - Request too large for model `[A-Za-z0-9_./-]{1,128}`[^\r\n]{0,512}?on tokens per minute \(TPM\): Limit ([0-9]{1,9}), Requested ([0-9]{1,9}),")

def terminal_failure_fields(error):
    need(type(error) is dict and type(error.get("status")) is int and error["status"]==429)
    if error.get("type")=="provider.rate-limit":
        return dict(version=1,error_type="provider.rate-limit")
    need(error.get("type")=="provider.invalid-request")
    message=error.get("message")
    need(type(message) is str and len(message)<=4096
         and message.count("GroqException - Request too large for model `")==1
         and message.count("on tokens per minute (TPM): Limit ")==1)
    m=_GROQ_TPM.match(message)
    need(m is not None)
    limit,requested=map(int,m.groups())
    need(0<limit<requested)
    transport=error.get("response")
    need(type(transport) is dict)
    body=transport.get("body")
    need(type(body) is str and len(body)<=8192)
    response=strict_json(body.encode())
    need(type(response) is dict and type(response.get("error")) is dict
         and response["error"].get("message")==message and response["error"].get("code")=="429")
    return dict(version=2,error_type="provider.invalid-request",failure_class="groq-tpm-request-too-large",limit_tpm=limit,requested_tpm=requested)

SHA = lambda b: hashlib.sha256(b).hexdigest()
CANONICAL = lambda obj: json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
GIT_ENV = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_ALLOW_PROTOCOL": "file"}


class Refused(ValueError):
    pass


def need(yes):
    if not yes:
        raise Refused("terminal historical original unavailable")


def object_file(path, *, directory=False, private=True):
    item = path.lstat()
    need(path.resolve() == path and item.st_uid == os.geteuid()
         and (stat.S_ISDIR(item.st_mode) if directory else stat.S_ISREG(item.st_mode) and item.st_nlink == 1)
         and (not private or not item.st_mode & 0o077))
    return item


def read_exact(path, *, private=True, bound=65536):
    before = object_file(path, private=private)
    need(before.st_size <= bound)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(stream.fileno())
        need((opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns) ==
             (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns))
        raw = stream.read(bound + 1)
        after = os.fstat(stream.fileno())
    current = object_file(path, private=private)
    need(len(raw) == after.st_size == current.st_size <= bound
         and (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns) ==
             (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns) ==
             (current.st_dev, current.st_ino, current.st_mtime_ns, current.st_ctime_ns))
    return raw


def strict_json(raw):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            need(k not in out)
            out[k] = v
        return out
    return json.loads(raw, object_pairs_hook=unique)


@contextmanager
def sql_snapshot(path):
    # SQLite read-only mode may still touch the live WAL shared-memory
    # sidecar. Read a stable bounded private DB/WAL pair twice and query
    # only the disposable, owner-private copy. Never copy live SHM.
    wal=Path(str(path)+"-wal")
    def pair():
        raw=read_exact(path,bound=64*1024*1024)
        side=read_exact(wal,bound=64*1024*1024) if os.path.lexists(wal) else None
        return raw,side
    before=pair()
    need(before==pair())
    with tempfile.TemporaryDirectory(prefix="uif-report-owner-snapshot-") as scratch:
        target=Path(scratch)/"copy.sqlite"
        for dst,raw in ((target,before[0]),(Path(str(target)+"-wal"),before[1])):
            if raw is not None:
                fd=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,"wb") as stream:stream.write(raw)
        db=sqlite3.connect(target.as_uri()+"?mode=ro",uri=True,timeout=1)
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            yield db
            need(before==pair())
        finally:
            db.close()


def git(work, *args):
    return subprocess.run(["/usr/bin/git", "--no-replace-objects", "-C", str(work), *args],
                          env=GIT_ENV, check=True, capture_output=True, timeout=4).stdout


def absent(path):
    need(not os.path.lexists(path))

def safe_work_path(value):
    return (type(value) is str and bool(value) and not any(c in value for c in "\x00\r\n\\")
            and ".." not in PurePosixPath(value).parts
            and (not value.startswith("/") or value=="/work" or value.startswith("/work/")))




def observe(publisher, uid, original):
    need(re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", uid) is not None and re.fullmatch("run-[0-9a-f]{16}", original) is not None)
    object_file(publisher, directory=True)
    svc = publisher.parent / "service"
    object_file(svc, directory=True)
    object_file(svc/"logs", directory=True)
    reg = svc/"state/.itervox/repository-routes"
    object_file(reg, directory=True)
    receipts = publisher/"pr-receipts"
    object_file(receipts, directory=True)
    lock = receipts/"custody.lock"
    lock_st = object_file(lock)
    fd = os.open(lock, os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        opened = os.fstat(fd)
        need((opened.st_dev, opened.st_ino)==(lock_st.st_dev, lock_st.st_ino))
        fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)
        out=_observe_locked(svc,reg,receipts,uid,original)
        current=object_file(lock)
        need((current.st_dev,current.st_ino)==(opened.st_dev,opened.st_ino))
        return out
    finally:
        os.close(fd)


def observe_inherited(publisher,uid,original):
    """Native owns FD3 while it retains and binds the exact successor.

    The child reasserts the same open-file-description lock, never takes a
    different custody lock or opens an arbitrary supplied path.
    """
    need(re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",uid) is not None and re.fullmatch("run-[0-9a-f]{16}",original) is not None)
    object_file(publisher,directory=True)
    svc=publisher.parent/"service"
    reg=svc/"state/.itervox/repository-routes"
    receipts=publisher/"pr-receipts"
    for path in (svc,svc/"logs",reg,receipts):object_file(path,directory=True)
    expected=object_file(receipts/"custody.lock")
    actual=os.fstat(3)
    need((actual.st_dev,actual.st_ino)==(expected.st_dev,expected.st_ino)
         and actual.st_uid==os.geteuid() and stat.S_ISREG(actual.st_mode)
         and not actual.st_mode&0o077 and actual.st_nlink==1)
    fcntl.flock(3,fcntl.LOCK_EX|fcntl.LOCK_NB)
    out=_observe_locked(svc,reg,receipts,uid,original)
    current=object_file(receipts/"custody.lock")
    need((current.st_dev,current.st_ino)==(actual.st_dev,actual.st_ino))
    return out


def _observe_locked(svc, reg, receipts, uid, original):
    ih = SHA(uid.encode())
    b = strict_json(read_exact(reg/f"route-{ih}.json"))
    a,route,authority=b["native_launch"],b["route"],b["source_authority"]
    ident=b["identifier"]
    need(re.fullmatch(r"[A-Z][A-Z0-9]*-[1-9][0-9]*",ident) is not None)
    project,repo,reviewer=ROUTES[route["key"]]
    base_root=svc/"home/.local/share/uif/local-inference/project-routes"/route["key"]
    need(b["issue_id"]==uid and not b.get("native_stages") and a["run_id"]==original and a.get("session")
         and route["team_id"]==authority["team_id"]==TEAM and route["project_id"]==authority["project_id"]==project
         and route["clone_url"]==authority["repository"]==repo and route["reviewer_profile"]==reviewer
         and route["source_owner_id"]==authority["owner_id"]==OWNER and authority["issue_id"]==uid
         and route["base_branch"]=="develop" and route["source_explicit_repository"] is True
         and route["root"]==str(base_root/"workspaces") and route["staging_url"]==str(base_root/"outgoing.git")
         and not route.get("issue_ids") and not route.get("existing_labels")
         and authority["public"] is True and authority["ordinary_source"] is False and authority["evidence_only"] is True
         and (route["key"]=="cix-public-general" or route.get("source_evidence_only") is True and not route.get("source_roots") and not route.get("source_paths")))
    # Existing daemon-private history is 0644 inside private0700 logs. Its
    # bytes are verified against the native in-memory history by the caller.
    history=strict_json(read_exact(svc/"logs/history.json",private=False,bound=64*1024*1024))
    old=[x for x in history if x.get("Identifier")==ident]
    need(len(old)==1)
    x=old[0]
    need(x["repositoryRoute"]==b and x["runID"]==x["nativeOriginalRunID"]==original and x["Status"]=="failed"
         and x["Kind"]=="" and x["TurnCount"]==1 and x["agentSessionID"]==x["nativeExitSessionID"]==a["session"]
         and not x.get("publicationPending") and not x.get("evidencePending") and not x.get("PRURL"))
    # Exactly one reserved model journal; an extra or terminal receipt is
    # ambiguous, not a reason to replay.
    journals=list(reg.glob(f"model-turn-{ih}-*.json"))
    need(len(journals)==1 and not list(reg.glob(f"model-terminal-{ih}-*.json")))
    rawj=read_exact(journals[0]); j=strict_json(rawj)
    need(j["issue_id"]==uid and j["run_id"]==j["role_original_run"]==original and j["role"]=="read"
         and j["stage"]=="evidence" and j["phase"]=="reserved" and j["turn"]==1
         and not j.get("session") and j.get("exit") is None and not j.get("stream_sha256"))
    launcher=Path(route["trusted_launcher"])
    object_file(launcher.parent,directory=True)
    need(SHA(read_exact(launcher,bound=1024*1024))==j["launcher_sha256"])
    cfg=hashlib.sha256()
    for name in ("local-provider.json","native-launcher-routes.json","entry","create-only/server.js"):
        cfg.update(name.encode()+b"\0")
        cfg.update(SHA(read_exact(launcher.parent/name,bound=16*1024*1024)).encode())
    need(cfg.hexdigest()==j["config_sha256"])
    w=base_root/"workspaces/issues"/ih/"worktrees"/ident
    object_file(w,directory=True)
    birth=subprocess.check_output(["/usr/bin/stat","-c","%w","."],cwd=w,env={},timeout=4).strip()
    need(birth and birth!=b"-")
    store=SHA(f"hosted:{w}:{w.stat().st_ino}".encode()+birth+b"\0read\0evidence\0"+original.encode())
    dbpath=w.parent.parent/"agent-state/home/.local/share/uif-wrapper/sessions"/store/"opencode.db"
    object_file(dbpath.parent,directory=True)
    sid=a["session"]
    with sql_snapshot(dbpath) as db:
        rows=db.execute("select summary_additions,summary_deletions,summary_files,time_busy,time_idle,idle_outcome,resume_attempts from session_v2 where id=?",(sid,)).fetchall()
        need(len(rows)==1); m=rows[0]
        root_rows=db.execute("select id,directory,path,parent_id,fork_session_id,fork_boundary,workspace_id,share_url,revert,time_compacting,time_archived,time_suspended from session_v2").fetchall()
        need(root_rows==[(sid,"/work","",None,None,None,None,None,None,None,None,None)])
        sequence=db.execute("select aggregate_id,seq from event_sequence").fetchall()
        need(len(sequence)==1 and sequence[0][0]==sid and type(sequence[0][1]) is int and sequence[0][1]>=0)
        for table in ("event","session_inbox","automation","workspace","worktree","job","session_part"):
            need(db.execute("select count(*) from "+table).fetchone()[0]==0)
        need(db.execute("select count(*) from session_message where session_id<>? or session_id is null",(sid,)).fetchone()[0]==0)

        epoch=lambda v:int(datetime.fromisoformat(v).timestamp()*1000)
        need(all(v in (0,None) for v in m[:3]) and m[5]=="failed" and m[6]==0
             and epoch(x["StartedAt"])<=m[3]<=m[4]<=epoch(x["FinishedAt"])+1000)
        msg=db.execute("select type,seq,data from session_message where session_id=? order by seq",(sid,)).fetchall()
        need(3<=len(msg)<=10000 and msg[0][0]=="user" and msg[-2][0]=="assistant" and msg[-1][0]=="idle"
             and len({v[1] for v in msg})==len(msg) and sum(v[0]=="user" for v in msg)==sum(v[0]=="idle" for v in msg)==1
             and strict_json(msg[0][2])["files"]==[])
        assistant=strict_json(msg[-2][2]); idle=strict_json(msg[-1][2])
        need(not assistant.get("content") and assistant["finish"]=="error" and idle["outcome"]=="failed" and assistant["error"]==idle["error"]
             and assistant["error"]["status"]==429)
        failure=terminal_failure_fields(assistant["error"])
        need(failure["version"]==1 or route["key"]=="cloud-report")
        need(db.execute("select count(*) from session_part where session_id=?",(sid,)).fetchone()[0]==0
             and db.execute("select count(*) from job where session_id=?",(sid,)).fetchone()[0]==0)
        tools=collections.Counter()
        for typ,seq,data in msg:
            need(typ in ("user","assistant","idle"))
            if typ!="assistant":continue
            for part in strict_json(data).get("content",[]):
                need(part.get("type") in ("text","reasoning","tool"))
                if part.get("type")=="tool":
                    name,status=part["name"],part["state"]["status"]
                    need(name in ("read","glob","grep") and status in ("completed","error") and part.get("executed") is False)
                    inp=part["state"]["input"]
                    need(type(inp) is dict)
                    allowed={"read":{"path","limit","offset"},"glob":{"path","pattern","limit"},"grep":{"path","pattern","include"}}
                    need(set(inp)<=allowed[name] and ("path" in inp or name!="read")
                         and ("path" not in inp or safe_work_path(inp["path"]))
                         and (name!="glob" or safe_work_path(inp.get("pattern")))
                         and (name!="grep" or type(inp.get("pattern")) is str)
                         and ("include" not in inp or safe_work_path(inp["include"])))
                    tools[(name,status)]+=1
    head=git(w,"rev-parse","HEAD").decode().strip()
    tree=git(w,"rev-parse","HEAD^{tree}").decode().strip()
    need(git(w,"rev-parse","--abbrev-ref","HEAD").decode().strip()==b["branch_name"]
         and git(w,"status","--porcelain=v1","-z","--untracked-files=all","--ignored")==b"")
    git(w,"merge-base","--is-ancestor",head,"refs/remotes/origin/develop")
    # Cached text is NOT fresh authorization. Native independently compares
    # authenticated fresh SourceAuthority + current dependency/owner detail.
    store_json=strict_json(read_exact(svc/"state/.itervox/tracker_store.json",private=False,bound=64*1024*1024))
    items=[i for i in store_json["Issues"].values() if i["ID"]==uid]
    need(len(items)==1)
    item=items[0]; description=item["Description"]
    need(item["Identifier"]==ident and SHA(description.encode())==authority["description_sha256"]
         and re.search(r"\b"+re.escape(head)+r"\b",description) and re.search(r"\b"+re.escape(tree)+r"\b",description))
    absent(reg/f"evidence-{ih}.json"); absent(reg/f"stage-{ih}.json")
    need(not list(reg.glob(f"evidence-revision-{ih}-*.json")))
    report_root=receipts/"reports"
    if os.path.lexists(report_root):object_file(report_root,directory=True)
    absent(report_root/f"{ih}.json")
    staged=subprocess.run(["/usr/bin/git","--git-dir="+route["staging_url"],"show-ref","--verify","--quiet","refs/heads/"+b["branch_name"]],
                          env=GIT_ENV,capture_output=True,timeout=4)
    need(staged.returncode==1)
    with sql_snapshot(receipts/"custody.sqlite") as receiver:
        # Every protected source-free report operation key contains the
        # canonical issue UUID as a tuple member. Query only matching keys;
        # inspect no other issue receipts, bodies or credentials.
        rows=receiver.execute("select count(*) from intent where exists(select 1 from json_each(intent.op) where value in (?,?,?) or value like ?)",(uid,original,b["branch_name"],"feature/"+ident.lower()+"-%")).fetchone()
        need(rows==(0,))
    packet=dict(version=1,phase="report-author-provider-terminal-no-delivery",issue_id=uid,identifier=ident,route_key=route["key"],repository=repo,branch=b["branch_name"],original_run_id=original,description_sha256=authority["description_sha256"],base=head,tree=tree,journal_sha256=SHA(rawj),launcher_sha256=j["launcher_sha256"],config_sha256=j["config_sha256"],session_sha256=SHA(sid.encode()),session_store_key=store,session_busy_ms=m[3],session_idle_ms=m[4],idle_outcome="failed",error_type="provider.rate-limit",http_status=429,assistant_error_sha256=SHA(CANONICAL(assistant["error"])),idle_error_sha256=SHA(CANONICAL(idle["error"])),user_message_count=1,assistant_message_count=sum(v[0]=="assistant" for v in msg),idle_message_count=1,session_part_count=0,job_count=0,tools=[dict(name=n,status=s,count=c) for (n,s),c in sorted(tools.items())],clean_source=True,report_absent=True,source_stage_absent=True,local_staged_ref_absent=True,protected_report_acceptance_absent=True,receiver_intent_count=0)
    packet.update(failure)
    return {"version":1,"packet":base64.b64encode(CANONICAL(packet)).decode(),"journal":base64.b64encode(rawj).decode()}


if __name__=="__main__":
    try:
        need(len(sys.argv)==3)
        publisher=Path(__file__).absolute().parent
        need(publisher.name=="publish-next")
        print(json.dumps(observe_inherited(publisher,sys.argv[1],sys.argv[2]),separators=(",",":")))
    except Exception:
        # Never emit a provider error/tool body, prompt, path-derived input or
        # private traceback on refusal.
        print("terminal historical original unavailable",file=sys.stderr)
        sys.exit(1)
