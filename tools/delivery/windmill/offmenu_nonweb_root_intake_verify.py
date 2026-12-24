"""Source-only root owner installed artifact receipt verifier, no mutation.

Run only from independently reviewed root-owned source by the existing
authenticated root owner. No user/model invocation, root permission change,
network, dependency install, extraction, application execution or activation.
Export only exact verified digest/identity; receipt bytes stay root private.
"""
import hashlib,json,os,stat,re
from pathlib import Path

DESTINATION=Path("/var/lib/morgan-project-checks/toolchains/offmenu-nonweb-40bcc705e4517c89582f8b33841d3fc0df6a58ac9600fae09b15a5451dc6403e")
RECEIPT=Path(str(DESTINATION)+".owner-intake-receipt.json")
RECEIPT_SHA256="ba2ce88c98565b59c2c21a3404c45e629574dc6fd3b15e2170935145b9755d0c"
EXPECTED={
 "version":"offmenu-nonweb-owner-intake-receipt/v1",
 "root_job_id":"uif-offmenu-nonweb-inert-complete-20261224-0543",
 "prior_terminal_failed_intake":"uif-offmenu-nonweb-inert-intake-20261224-0542",
 "retained_verified_files":61,"new_files":29,"destination":str(DESTINATION),
 "source_proposal_sha256":"78a86dd526266a0768e89864988eb17333a77d5ad15e51e229bc2fd9feda0471",
 "official_roster_sha256":"a6086c7c9b6fe8b139625e93e46ba95a26ac74ec6fa347920bf938c6a0052888",
 "independent_verification_sha256":"726dd0c952e72b355bc337df283c7d6ea7d54ef21661ab34a0542c811e40001c",
 "qualification_manifest_sha256":"40bcc705e4517c89582f8b33841d3fc0df6a58ac9600fae09b15a5451dc6403e",
 "directory_uid":0,"directory_gid":0,"directory_mode":"0700","artifact_count":90,"bytes":159736102,
 "artifact_lock_sha256":"44db740b570ea691624f0aef634988d3aee0d513ca2457bd9c42184944f60b0b",
 "extracted":False,"installed_dependencies":False,"executed":False,"activated":False,
}
NAME=re.compile(r"(?:offmenu-nonweb-artifact-lock\.json|offmenu_nonweb_(?:host_profile|runtime)\.py|offmenu-python-soupsieve-3\.0\.[34]\.lock|python/[A-Za-z0-9_+-][A-Za-z0-9_.+-]+\.whl|npm/[0-9a-f]{64}\.tgz)")


def need(condition,message):
    if not condition:raise ValueError("OffMenu root intake held: "+message)


def decode_receipt(raw,digest,expected):
    need(hashlib.sha256(raw).hexdigest()==digest,"exact raw independent owner receipt differs")
    def unique(pairs):
        value={}
        for k,v in pairs:need(k not in value,"duplicate receipt field");value[k]=v
        return value
    r=json.loads(raw,object_pairs_hook=unique)
    need(type(r) is dict and set(r)==set(expected)|{"actual_roster"}
         and all(type(r[k]) is type(v) and r[k]==v for k,v in expected.items()),"owner receipt original/effect fields differ")
    rows=r["actual_roster"]
    need(type(rows) is list and len(rows)==r["artifact_count"] and all(type(x) is dict and set(x)==
        {"relative_path","size","sha256","uid","gid","mode"} and isinstance(x["relative_path"],str)
        and NAME.fullmatch(x["relative_path"]) and type(x["size"]) is int and 0<x["size"]<=268435456
        and isinstance(x["sha256"],str) and re.fullmatch("[0-9a-f]{64}",x["sha256"])
        and type(x["uid"]) is int and x["uid"]==0 and type(x["gid"]) is int and x["gid"]==0
        and x["mode"]=="0600" for x in rows),"root artifact roster shape")
    names=[x["relative_path"] for x in rows]
    need(names==sorted(set(names)) and sum(x["size"] for x in rows)==r["bytes"]
         and r["retained_verified_files"]+r["new_files"]==len(rows),"exact artifact roster cardinality/size")
    return r


def private_directory(path):
    st=path.lstat()
    need(path.resolve()==path and stat.S_ISDIR(st.st_mode) and st.st_uid==st.st_gid==0
         and stat.S_IMODE(st.st_mode)==0o700,"root-only artifact directory differs")


def read_private(path,limit,retain_bytes=False):
    need(path.resolve()==path,"private artifact alias")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==0 and st.st_nlink==1
             and stat.S_IMODE(st.st_mode)==0o600 and 0<st.st_size<=limit,"root-only artifact metadata")
        h=hashlib.sha256();total=0;data=bytearray()
        while True:
            b=f.read(1024*1024)
            if not b:break
            h.update(b);total+=len(b);need(total<=limit,"artifact exceeds bound")
            if retain_bytes:data.extend(b)
        identity=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink,s.st_uid,s.st_gid,s.st_mode)
        need(total==st.st_size and identity(st)==identity(os.fstat(f.fileno()))==identity(path.lstat()),"root artifact changed during read")
    return dict(size=total,sha256=h.hexdigest(),uid=0,gid=0,mode="0600"),bytes(data)


def verify_installed():
    need(os.geteuid()==0,"existing authenticated root owner only")
    private_directory(DESTINATION.parent);private_directory(DESTINATION)
    _,raw=read_private(RECEIPT,1024*1024,True);r=decode_receipt(raw,RECEIPT_SHA256,EXPECTED)
    observed=[]
    for sub in (DESTINATION,DESTINATION/"npm",DESTINATION/"python"):
        private_directory(sub)
        for file in sorted(sub.iterdir()):
            if sub==DESTINATION and file.name in ("npm","python"):continue
            name=file.relative_to(DESTINATION).as_posix()
            need(NAME.fullmatch(name),"unexpected destination member")
            meta,_=read_private(file,268435456)
            observed.append(dict(relative_path=name,**meta))
    observed.sort(key=lambda row:row["relative_path"])
    need(observed==r["actual_roster"],"actual installed roster differs")
    need(sum(x["relative_path"].startswith("npm/") for x in observed)==61
         and sum(x["relative_path"].startswith("python/") for x in observed)==24,"exact official artifact closure")
    fixed={"offmenu-nonweb-artifact-lock.json":r["artifact_lock_sha256"],
        "offmenu-python-soupsieve-3.0.3.lock":"9cb04938baec2b5d37162fa9ce29fd4b9e616d60da677f290328c5ca42aabb85",
        "offmenu-python-soupsieve-3.0.4.lock":"8ee0effd6323cc83f65e3aaa2e5daa8592331289dcafec7a5ddea22add5537fa",
        "offmenu_nonweb_host_profile.py":"9703a2cfa8713092522c24efd8fa35e7bed98fab5400b668432f388ccbc9f1a4",
        "offmenu_nonweb_runtime.py":"9f48165dc8b2dd242bc1e76d3dcb90abd42069e051e6df59ceb6f98998736dc5"}
    need({x["relative_path"]:x["sha256"] for x in observed if "/" not in x["relative_path"]}==fixed,
         "actual installed reviewed fixed locks/source differ")
    _,again=read_private(RECEIPT,1024*1024,True);need(again==raw,"root receipt changed")
    return dict(version="offmenu-nonweb-owner-intake-verification/v1",artifact_intake_receipt_sha256=RECEIPT_SHA256,
        root_job_id=EXPECTED["root_job_id"],qualification_manifest_sha256=EXPECTED["qualification_manifest_sha256"],
        artifact_lock_sha256=EXPECTED["artifact_lock_sha256"],artifact_count=len(observed),bytes=EXPECTED["bytes"],
        host_profile_source_sha256=next(x["sha256"] for x in observed if x["relative_path"]=="offmenu_nonweb_host_profile.py"),
        runtime_source_sha256=next(x["sha256"] for x in observed if x["relative_path"]=="offmenu_nonweb_runtime.py"),
        no_execution=True,no_activation=True)


if __name__=="__main__":
    print(json.dumps(verify_installed(),sort_keys=True,separators=(",",":")))
