"""Credential-owning peer-authenticated UIF Workers Free service."""
import os, stat, sqlite3, json, socket, time, uuid, re, threading, subprocess
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from http.client import HTTPSConnection
from pathlib import Path

from .stokowski_cloudflare.client import MAX_OUTPUT_TOKENS
from .stokowski_workers_ai_model_policy import model_bounds
from .stokowski_workers_ai_free_cutoff import (
    ADDRESS, ACCOUNT, POLICY, LOCAL_MAX, ISSUE, OPERATION, SHA,
    pid, peer, read, write, wire, digest,
)

ROOT = Path("/opt/uif-stokowski/uif-workers-free-assess-v1")
ENROLL = ROOT/"enrollment.json"
MODELS_POLICY = ROOT / "assess-model-bounds.json"
CORE = "stokowski-foo.service"
DB = "/var/lib/uif-workers-free-assess/policy-v1.sqlite"


def now_day():
    return datetime.now(timezone.utc).date().isoformat()


def parse(data):
    def unique(pairs):
        vals = dict(pairs)
        if len(vals) != len(pairs):
            raise ValueError("duplicate JSON")
        return vals
    return json.loads(data, object_pairs_hook=unique)


def token():
    st = ENROLL.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022):
        raise ValueError("unprotected account enrollment")
    enrollment = parse(ENROLL.read_bytes())
    cfg = parse((Path(os.environ["CREDENTIALS_DIRECTORY"])/"workers-ai.json").read_bytes())
    epoch = sha256(cfg["token"].encode("ascii")).hexdigest()
    if (type(cfg["token"]) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{12,512}",cfg["token"])
        or cfg["account_id"] != ACCOUNT or cfg["plan"] != "free" or enrollment["account"] != ACCOUNT
        or enrollment["plan"] != "Workers Free" or enrollment["policy"] != POLICY
        or enrollment["credential_epoch"] != epoch or cfg["expires"] != enrollment["expires"]
        or datetime.now(timezone.utc) >= datetime.fromisoformat(cfg["expires"])):
        raise ValueError("account enrollment changed or expired")
    return cfg["token"], epoch


def open_db():
    db=sqlite3.connect(DB,timeout=3,isolation_level=None)
    db.execute("pragma synchronous=full")
    return db


def setup():
    db=open_db()
    try:
        db.execute("""create table if not exists original(
            operation text primary key, day text not null, digest text not null,
            maximum integer not null, result blob) strict""")
        db.execute("create table if not exists paused(day text primary key) strict")
    finally:
        db.close()


def spent(db, day):
    return db.execute("select coalesce(sum(maximum),0) from original where day=?",(day,)).fetchone()[0]


def paused(db, day):
    return db.execute("select 1 from paused where day=?",(day,)).fetchone() is not None


def _bounds(epoch):
    return model_bounds(MODELS_POLICY, account=ACCOUNT, epoch=epoch,
                        policy=POLICY, daily_max=LOCAL_MAX)


def _statuses(model=None):
    _, epoch = token()
    bounds = _bounds(epoch)
    instant = datetime.now(timezone.utc)
    day, now = instant.date().isoformat(), instant.timestamp()
    until = min(now + 40, datetime.combine(
        instant.date() + timedelta(days=1), datetime.min.time(), timezone.utc).timestamp())
    db = open_db()
    try:
        stopped, used = paused(db, day), spent(db, day)
    finally:
        db.close()
    return epoch, tuple(
        {"policy": POLICY, "credential_epoch": epoch, "model": name,
         "usable": not stopped and name in bounds and used + bounds[name] < LOCAL_MAX
                   and instant.timestamp() + 65 < datetime.combine(
                       instant.date() + timedelta(days=1), datetime.min.time(), timezone.utc).timestamp(),
         "at": now, "until": until}
        for name in (sorted(bounds) if model is None else (model,))
    )


def status(model):
    if type(model) is not str:
        raise ValueError("invalid model")
    return _statuses(model)[1][0]


def model_set():
    epoch, rows = _statuses()
    return {"policy": POLICY, "credential_epoch": epoch, "models": rows}


def checked(payload, bounds):
    if (type(payload) is not dict
        or set(payload)!={"action","policy","operation","issue","identifier","scope","run","attempt","body"}
        or payload["action"]!="submit" or payload["policy"]!=POLICY
        or not OPERATION.fullmatch(payload["operation"]) or not ISSUE.fullmatch(payload["identifier"])
        or not SHA.fullmatch(payload["scope"]) or str(uuid.UUID(payload["issue"]))!=payload["issue"]
        or type(payload["run"]) is not int or payload["run"]<1
        or type(payload["attempt"]) is not int or payload["attempt"]<0):
        raise ValueError("bad assessment scope")
    body=payload["body"]
    if (type(body) is not dict or set(body)!={"model","messages","max_tokens","stream"}
        or body["model"] not in bounds or body["max_tokens"]!=MAX_OUTPUT_TOKENS
        or body["stream"] is not False or type(body["messages"]) is not list or len(body["messages"])!=1
        or type(body["messages"][0]) is not dict or set(body["messages"][0])!={"role","content"}
        or body["messages"][0]["role"]!="user" or type(body["messages"][0]["content"]) is not str
        or not body["messages"][0]["content"].strip()):
        raise ValueError("bad plan-only model request")
    if len(wire(body))>128000:
        raise ValueError("body exceeds provider limit")
    return body


def dispatch(payload, expected_peer):
    key, epoch = token()
    bounds = _bounds(epoch)
    body=checked(payload, bounds)
    original=digest(payload)
    op=payload["operation"]
    decline={"status":"declined_before_entry","original":original}
    uncertain={"status":"unconfirmed","original":original}
    day=now_day()
    maximum=bounds[body["model"]]
    db=open_db()
    try:
        db.execute("begin immediate")
        old=db.execute("select digest,result from original where operation=?",(op,)).fetchone()
        if old is not None:
            db.commit()
            # Same exact original can only be observed. Never retry a 429 or other terminal.
            return parse(old[1]) if old[0]==original and old[1] is not None else uncertain
        if paused(db,day) or spent(db,day)+maximum >= LOCAL_MAX:
            db.commit()
            return decline
        # Midnight rollover must not use one day's reservation for the next day.
        utcnow=datetime.now(timezone.utc)
        midnight=datetime.combine(utcnow.date()+timedelta(days=1),datetime.min.time(),timezone.utc)
        if utcnow.date().isoformat()!=day or (midnight-utcnow).total_seconds()<=65:
            db.commit()
            return decline
        db.execute("insert into original values (?,?,?,?,null)",(op,day,original,maximum))
        db.commit()
        if (expected_peer!=(pid(CORE),1000) or now_day()!=day
                or _bounds(epoch).get(body["model"]) != maximum):
            return uncertain
        result=uncertain
        halt=False
        con=HTTPSConnection("api.cloudflare.com",timeout=50)
        try:
            con.request("POST",f"/client/v4/accounts/{ACCOUNT}/ai/v1/chat/completions",
                body=wire(body),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
            resp=con.getresponse()
            raw=resp.read(262145)
            halt=resp.status in (401,403,429)
            if resp.status==200 and len(raw)<=262144:
                y=parse(raw)
                text=y["choices"][0]["message"]["content"]
                receipt=resp.getheader("cf-ray")
                if (y["model"]!=body["model"] or type(text) is not str or not text.strip()
                    or type(y["usage"]["completion_tokens"]) is not int
                    or not 0<y["usage"]["completion_tokens"]<=MAX_OUTPUT_TOKENS
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}",receipt or "")):
                    raise ValueError("unconfirmed provider response")
                result={"status":"completed","original":original,"receipt":receipt,"text":text}
        except Exception:
            result=uncertain
        finally:
            con.close()
        db.execute("begin immediate")
        if halt:
            db.execute("insert or ignore into paused values (?)",(day,))
        db.execute("update original set result=? where operation=? and digest=? and result is null",
                   (wire(result),op,original))
        db.commit()
        return result
    finally:
        db.close()


def observe(req):
    """Consult only the durable original. Unknown and unmatched are never no-start."""
    if (type(req) is not dict or set(req) != {"action", "operation", "original"}
            or req["action"] != "observe" or type(req["operation"]) is not str
            or not OPERATION.fullmatch(req["operation"]) or type(req["original"]) is not str
            or not SHA.fullmatch(req["original"])):
        raise ValueError("bad original observation")
    original = req["original"]
    db = sqlite3.connect(Path(DB).as_uri() + "?mode=ro", uri=True, timeout=3)
    try:
        row = db.execute("select digest,result from original where operation=?",
                         (req["operation"],)).fetchone()
    finally:
        db.close()
    if row is None or row[0] != original or row[1] is None:
        return {"status": "unconfirmed", "original": original}
    result = parse(row[1])
    if type(result) is not dict or result.get("original") != original:
        return {"status": "unconfirmed", "original": original}
    return result


def handle(conn):
    with conn:
        try:
            conn.settimeout(5)
            got=peer(conn)
            if got!=(pid(CORE),1000):
                return
            req=read(conn)
            if got!=(pid(CORE),1000):
                return
            if type(req) is dict and set(req)=={"action","model"} and req["action"]=="status":
                response=status(req["model"])
            elif req == {"action": "model-set"}:
                response=model_set()
            elif type(req) is dict and req.get("action") == "observe":
                response=observe(req)
                if got!=(pid(CORE),1000):
                    return
            else:
                response=dispatch(req,got)
            write(conn,response)
        except Exception:
            return


def serve():
    token()
    setup()
    if os.path.lexists(ADDRESS):
        raise ValueError("unexpected pre-existing owner socket")
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        listener.bind(ADDRESS)
        os.chmod(ADDRESS,0o660)
        listener.listen(8)
        # Limit in-flight requests; local budget still serializes account effects.
        slots=threading.BoundedSemaphore(4)
        while True:
            slots.acquire()
            conn,_=listener.accept()
            def run(c):
                try:
                    handle(c)
                finally:
                    slots.release()
            threading.Thread(target=run,args=(conn,),daemon=True).start()


if __name__=="__main__":
    serve()
