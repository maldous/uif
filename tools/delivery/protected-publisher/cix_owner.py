"""Exact approved public CIX source pilot, current activation and hosted checks."""
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

REPO="cix-project/cix"
REPO_ID=1404986815
ISSUE="UIF-1647"
ISSUE_ID="0e5dd4f5-5779-402e-a5e3-f93adb963cd7"
PATHS=frozenset(("rust/cix-native/Makefile",))
HERE=Path(__file__).resolve().parent
CHECKS=frozenset(("Repository checks","Gitflow policy","Dependency review"))
ACTIVATION="cb4626269a49cc85a7addb35345a867fd5ccd680"
ACTIVATION_BLOBS={"docs/activation.md":"b32b0e0c86a89265e65624a0f47c7db3e18342d4",
                  "AGENTS.md":"f7c63297096c1a41eca12d33a1ed6f250f31e0a8"}


def require(ok,reason):
    if not ok:raise SystemExit(reason)


def check_scope(api, *, timeout=30):
    root="repos/"+REPO
    viewer=api("user",timeout=timeout)
    repo=api(root,timeout=timeout)
    require(viewer["login"]=="maldous" and repo["full_name"]==REPO and repo["id"]==REPO_ID
            and repo["owner"]["login"]=="cix-project" and repo["private"] is False
            and repo["permissions"]["push"] is True and repo["delete_branch_on_merge"] is False
            and repo["allow_merge_commit"] is True,"CIX incumbent publisher changed")
    branch=api(root+"/branches/develop",timeout=timeout)
    require(branch["name"]=="develop" and branch["protected"] is True,"CIX develop unprotected")
    head=branch["commit"]["sha"]
    require(re.fullmatch(r"[a-f0-9]{40}",head),"invalid CIX develop")
    approval=api(root+"/compare/"+ACTIVATION+"..."+head+"?per_page=1",timeout=timeout)
    require(approval["merge_base_commit"]["sha"]==ACTIVATION,"CIX protected activation record not integrated")
    for name,blob in ACTIVATION_BLOBS.items():
        content=api(root+"/contents/"+name+"?ref="+head,timeout=timeout)
        require(content["sha"]==blob,"CIX current owner record changed")
    require(api(root+"/actions/variables/CIX_DEVELOPMENT_APPROVED",timeout=timeout)["value"]=="true",
            "CIX existing activation variable not true")
    rules=api(root+"/rules/branches/develop",timeout=timeout)
    require({r["type"] for r in rules}=={"required_status_checks","pull_request","non_fast_forward","deletion"},
            "CIX existing protection changed")
    statuses=[r["parameters"] for r in rules if r["type"]=="required_status_checks"]
    prules=[r["parameters"] for r in rules if r["type"]=="pull_request"]
    require(len(statuses)==1 and bool(prules) and statuses[0]["strict_required_status_checks_policy"] is True
            and {c["context"] for c in statuses[0]["required_status_checks"]}==CHECKS
            and all(c["integration_id"]==15368 for c in statuses[0]["required_status_checks"])
            and all(r["required_review_thread_resolution"] is True
                    and r["required_approving_review_count"]==0 and r["allowed_merge_methods"]==["merge"]
                    for r in prules),
            "CIX protected check or review policy changed")
    return viewer["id"]


def check_required(api,number,head,phase, *, timeout=30):
    root="repos/"+REPO
    checks=api(root+"/commits/"+head+"/check-runs?per_page=100",timeout=timeout)
    runs=checks["check_runs"]
    require(checks["total_count"]==len(runs),"CIX check results truncated")
    selected=[r for r in runs if r["name"] in CHECKS]
    require(len(selected)==len(CHECKS) and {r["name"] for r in selected}==CHECKS
            and all(r["head_sha"]==head and r["app"]["id"]==15368 and r["status"]=="completed"
                    and r["conclusion"]=="success" for r in selected),"CIX original required checks not all passed")
    if phase=="before":
        pr=api(root+"/pulls/"+str(number),timeout=timeout)
        node=api("graphql","-f","query=query($id:ID!){node(id:$id){... on PullRequest{headRefOid mergeStateStatus reviewThreads(first:100){totalCount nodes{isResolved}}}}}",
                 "-f","id="+pr["node_id"],timeout=timeout)["data"]["node"]
        threads=node["reviewThreads"]
        require(node["headRefOid"]==head and node["mergeStateStatus"]=="CLEAN"
                and threads["totalCount"]==len(threads["nodes"]) and all(t["isResolved"] for t in threads["nodes"]),
                "CIX protected review threads or mergeability unresolved")
    return [dict(name=r["name"],id=r["id"],head=r["head_sha"],app=r["app"]["id"],conclusion=r["conclusion"])
            for r in sorted(selected,key=lambda r:r["name"])]


def qualification(git,base,head,*,paths_scope=None,allow_added=False):
    files=runpy.run_path(str(HERE/"verify-test"))["files"]
    old,new=files(git,base),files(git,head)
    changed={n for n in old.keys()|new.keys() if old.get(n)!=new.get(n)}
    require((changed==PATHS if paths_scope is None else bool(changed) and changed<=frozenset(paths_scope)) and all(n in new and new[n][0]=="100644" and (old[n][0]=="100644" if n in old else allow_added) for n in changed),
            "CIX approved native Makefile scope changed")
    git("diff","--check",base,head)
    # Exact ordinary CIX owner source remains subject to independent review
    # and existing hosted checks. Run the specialized old Makefile probe if
    # that file changes, not against unrelated CIX paths.
    for name in changed:
        data=git("cat-file","blob",new[name][1]);data.decode("utf-8")
        require(b"\0" not in data,"CIX source is not text")
    if not PATHS & changed:
        return git("rev-parse",head+"^{tree}").decode().strip()
    content=git("cat-file","blob",new[next(iter(PATHS))][1]);content.decode("utf-8")
    require(b"\0" not in content,"CIX source is not text")
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        (work/"Makefile").write_bytes(content)
        (work/"man").mkdir()
        for name in ("man/cix.1","man/uncix.1","man/cixcat.1","README.md","LICENSE",
                     "THIRD_PARTY_NOTICES.txt","THIRD_PARTY_NOTICES_RUST.md"):
            (work/name).write_text("synthetic fixture\n")
        (work/"fake-cargo").write_text("#!/bin/sh\nset -eu\nsleep 1\nmkdir -p target/release\nprintf runtime > target/release/cix\ntouch built-marker\n")
        (work/"fake-cmake").write_text("#!/bin/sh\nexit 0\n")
        for name in ("fake-cargo","fake-cmake"):(work/name).chmod(0o755)
        command=["/usr/bin/bwrap","--unshare-all","--die-with-parent","--new-session",
                "--ro-bind","/usr","/usr","--symlink","usr/bin","/bin","--symlink","usr/lib","/lib",
                "--symlink","usr/lib64","/lib64","--dev","/dev","--proc","/proc","--tmpfs","/tmp",
                "--bind",str(work),"/work","--chdir","/work","--clearenv","--setenv","PATH","/usr/bin:/bin",
                "--setenv","HOME","/tmp","/bin/sh","-ec",
                "make -j8 CARGO=./fake-cargo CMAKE=./fake-cmake DESTDIR=/work/staging PREFIX=/usr install; "
                "test -f built-marker; test -f staging/usr/bin/cix; test -L staging/usr/bin/uncix; "
                "rm built-marker; make -j8 CARGO=./fake-cargo CMAKE=./fake-cmake DESTDIR=/work/prebuilt PREFIX=/usr install-only; "
                "test ! -f built-marker; test -f prebuilt/usr/bin/cix; test -L prebuilt/usr/bin/cixcat"]
        result=subprocess.run(command,env={"PATH":"/usr/bin:/bin"},stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
        require(result.returncode==0,"CIX parallel aggregate or standalone synthetic install ordering failed")
    return git("rev-parse",head+"^{tree}").decode().strip()


def destination(api,phase,number,public,base,head,path,digest,*,timeout=30,append_parent=None,linear_heads=None):
    return destination_bound(api,phase,number,public,base,head,path,digest,timeout=timeout,issue=ISSUE,paths_scope=PATHS,append_parent=append_parent,linear_heads=linear_heads)

def destination_bound(api,phase,number,public,base,head,path,digest,*,timeout=30,issue,paths_scope,allow_added=False,append_parent=None,linear_heads=None):
    module=runpy.run_path(str(HERE/"anqr_owner.py"))
    result=module["scoped_destination"](api,phase,number,public,base,head,path,digest,
                    repo=REPO,issue=issue,paths_scope=paths_scope,check_scope=check_scope,timeout=timeout,allow_added=allow_added,append_parent=append_parent,linear_heads=linear_heads)
    result["checks"]=check_required(api,number,head,phase,timeout=timeout)
    return result
