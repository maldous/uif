"""ANQR incumbent source-owner qualification and exact destination readback.

Only the enrolled publisher invokes this fixed scope. The forge transport and
custody receiver remain the existing protected publisher implementation.
"""
import json
import hashlib
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import tempfile

REPO = "maldous/anqr-v3"
REPO_ID = 1355302295
ISSUE = "UIF-1646"
ISSUE_ID = "5f8ec101-755a-41ae-b9ec-162d1a099c19"
PATHS = frozenset(("src/capabilities/distribution/mcpdelivery.ts",
                   "tests/conformance/distribution/mcpdelivery.conformance.test.ts"))
SOURCE_SCOPES={
    ISSUE:PATHS,
    "UIF-1586":frozenset(("src/capabilities/analysis/qrdecoding.ts",
                         "tests/conformance/analysis/qrdecoding.conformance.test.ts")),
    "UIF-1527":frozenset(("docs/reference/delivery-models.md",
                         "tests/conformance/distribution/mcpdelivery.conformance.test.ts")),
}
HERE = Path(__file__).resolve().parent


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def check_scope(api, *, timeout=30):
    viewer = api("user", timeout=timeout)
    repo = api("repos/" + REPO, timeout=timeout)
    require(viewer["login"] == "maldous" and repo["full_name"] == REPO
            and repo["id"] == REPO_ID and repo["private"] is False
            and repo["owner"]["login"] == viewer["login"]
            and repo["permissions"]["push"] is True and not repo["delete_branch_on_merge"]
            and repo["allow_merge_commit"] is True, "ANQR incumbent publisher changed")
    # ANQR's existing owner qualification is local, with no effective GitHub
    # develop rules in the approved route. If protection changes, do not
    # assume a privileged account may bypass it.
    rules = api("repos/" + REPO + "/rules/branches/develop", timeout=timeout)
    branch = api("repos/" + REPO + "/branches/develop", timeout=timeout)
    require(rules == [] and branch["name"] == "develop" and branch["protected"] is False,
            "ANQR repository protection changed")
    return viewer["id"]


class SourceCheckFailure(SystemExit):
    """Only a positively identified deterministic source check failure."""
    def __init__(self, diagnostic):
        super().__init__("ANQR incumbent source "+diagnostic["check"]+" failed")
        self.diagnostic=diagnostic


def typecheck_failure(result, changed):
    # Never diagnose setup, timeouts, missing tools, infrastructure, or an
    # unrelated project path as an authorized source correction. Output is
    # not trusted as instructions; retain only codes, exact paths and hash.
    if result.returncode not in (1,2):
        return None
    raw=result.stdout+b"\n"+result.stderr
    if len(raw)>1024*1024:
        return None
    errors=re.findall(rb"(?m)^([A-Za-z0-9_./-]+)\([0-9]+,[0-9]+\): error (TS[0-9]+):",raw)
    if not errors:
        return None
    paths={p.decode("ascii") for p,c in errors}
    if not paths <= changed:
        return None
    return dict(check="typecheck",exit_code=result.returncode,diagnostic_sha256=hashlib.sha256(raw).hexdigest(),
                diagnostic_codes=sorted({c.decode("ascii") for p,c in errors}),
                diagnostic_paths=sorted(paths))


def assertion_failure(result, changed, check):
    """Recognize the pinned Node spec reporter's exact terminal assertion result.

    Unknown runner output, infrastructure exit, incomplete counts, unrelated test,
    cancellation or non-assertion error never authorize source correction.
    No source output is interpreted as an instruction or stored as prose.
    """
    if check not in ("test","test:conformance") or result.returncode!=1 or result.stderr:
        return None
    raw=result.stdout+b"\n"+result.stderr
    if len(raw)>1024*1024:return None
    try:text=result.stdout.decode("utf-8")
    except UnicodeDecodeError:return None
    command={"test":"node --test 'tests/**/*.test.ts' 'packages/*/tests/**/*.test.ts'",
             "test:conformance":"node --test 'tests/conformance/**/*.conformance.test.ts'"}[check]
    if not re.match(r"^\n> @anqr/product@[^\n ]+ "+re.escape(check)+r"\n> "+re.escape(command)+r"\n\n",text):
        return None
    terminal=re.search(r"(?m)^ℹ tests ([0-9]+)\nℹ suites ([0-9]+)\nℹ pass ([0-9]+)\nℹ fail ([0-9]+)\n"
                       r"ℹ cancelled ([0-9]+)\nℹ skipped ([0-9]+)\nℹ todo ([0-9]+)\nℹ duration_ms [0-9]+(?:[.][0-9]+)?\n\n✖ failing tests:\n",text)
    if not terminal or text.count("✖ failing tests:")!=1:return None
    tests,_,passed,failed,cancelled,skipped,todo=map(int,terminal.groups())
    if not (0<failed<=64 and passed+failed+cancelled+skipped+todo==tests and cancelled==0
            and len(re.findall(r"(?m)^✖ [^\n]+$",text[:terminal.start()]))==failed
            and text.count("ℹ tests ")==1):return None
    # Both the reporter's failing test location and concrete assertion stack
    # must identify the same existing authorized changed test file.
    remainder=text[terminal.end():]
    entries=re.split(r"(?m)^test at ",remainder)
    if entries[0].strip() or len(entries)!=failed+1:return None
    paths=set()
    for entry in entries[1:]:
        header=re.match(r"([A-Za-z0-9_./-]+[.]test[.]ts):[1-9][0-9]*:[1-9][0-9]*\n✖ [^\n]+\n  AssertionError \[ERR_ASSERTION\]:",entry)
        if not header:return None
        path=header[1]
        if path not in changed or not re.fullmatch(r"(?:tests/|packages/[A-Za-z0-9_-]+/tests/)[A-Za-z0-9_./-]+[.]test[.]ts",path):
            return None
        if check=="test:conformance" and not re.fullmatch(r"tests/conformance/[A-Za-z0-9_./-]+[.]conformance[.]test[.]ts",path):return None
        if ".." in Path(path).parts or not re.search(r"(?m)^ +at TestContext[.<][^\n]*\(file:///work/"+re.escape(path)+r":[1-9][0-9]*:[1-9][0-9]*\)",entry):
            return None
        if len(re.findall(r"(?m)^    code: 'ERR_ASSERTION',?$",entry))!=1:return None
        paths.add(path)
    return dict(check=check,exit_code=1,diagnostic_sha256=hashlib.sha256(raw).hexdigest(),
                diagnostic_codes=["ERR_ASSERTION"],diagnostic_paths=sorted(paths))


def qualification(git, base, head, *, assets=None, issue=ISSUE, paths_scope=None,allow_added=False):
    """Run the existing pinned owner checks in disposable networkless isolation."""
    require(issue in SOURCE_SCOPES or paths_scope is not None,"unknown ANQR public source issue")
    scope=SOURCE_SCOPES[issue] if paths_scope is None else frozenset(paths_scope)
    files = runpy.run_path(str(HERE/"verify-test"))["files"]
    old,new = files(git,base),files(git,head)
    changed = {n for n in old.keys() | new.keys() if old.get(n) != new.get(n)}
    require(bool(changed) and changed <= scope and all(n in new and new[n][0]=="100644" and (old[n][0]=="100644" if n in old else allow_added) for n in changed), "ANQR source scope changed")
    git("diff","--check",base,head)
    assets = assets or HERE.parent / "project-checks/anqr"
    toolchain = assets / "toolchain"
    cache = assets / "npm-cache"
    # The trusted deployment owner supplies the existing exact verified
    # toolchain and dependency cache; never download or run a candidate's setup.
    for p in (assets, toolchain, cache):
        info=p.lstat()
        require(p.resolve()==p and stat.S_ISDIR(info.st_mode)
                and info.st_uid==os.geteuid() and not (info.st_mode & 0o022),
                "ANQR trusted qualification assets unavailable")
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)/"work"
        work.mkdir()
        for name,(mode,oid) in new.items():
            data=git("cat-file","blob",oid)
            if name in changed:
                require(b"\0" not in data,"non-text ANQR source")
                data.decode("utf-8")
            target=work/name
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
            target.chmod(0o755 if mode=="100755" else 0o644)
        isolation=["/usr/bin/bwrap","--unshare-all","--die-with-parent","--new-session",
                   "--ro-bind","/usr","/usr","--symlink","usr/bin","/bin",
                   "--symlink","usr/lib","/lib","--symlink","usr/lib64","/lib64",
                   "--dev","/dev","--proc","/proc","--tmpfs","/tmp",
                   "--ro-bind",str(toolchain),"/node","--chdir","/work","--clearenv",
                   "--setenv","PATH","/node/bin:/usr/bin:/bin","--setenv","HOME","/tmp",
                   "--setenv","LANG","C.UTF-8"]
        def isolated(options,command,*,classify=None):
            result=subprocess.run([*isolation,*options,"/bin/sh","-ec",command],
                        env={"PATH":"/usr/bin:/bin"},stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180)
            if classify:
                failure=typecheck_failure(result,changed) if classify=="typecheck" else assertion_failure(result,changed,classify)
                if failure is not None:
                    raise SourceCheckFailure(failure)
            require(result.returncode==0,"ANQR incumbent isolated source checks failed")
        isolated(["--bind",str(work),"/work","--ro-bind",str(cache),"/cache-seed"],
                 'test "$(node --version)" = v24.16.0; test "$(npm --version)" = 11.13.0; '
                 'mkdir /tmp/npm-cache; cp -a /cache-seed/. /tmp/npm-cache/; '
                 'npm ci --offline --cache /tmp/npm-cache --ignore-scripts --no-audit --no-fund')
        # The exact tree is read-only to the source checks; no test can rewrite
        # the candidate or its dependencies to manufacture passing output.
        for name,(_,oid) in new.items():
            require((work/name).read_bytes()==git("cat-file","blob",oid),"ANQR install changed source")
        isolated(["--ro-bind",str(work),"/work"],
                 'npm run typecheck',classify="typecheck")
        isolated(["--ro-bind",str(work),"/work"],
                 'npm test',classify="test")
        isolated(["--ro-bind",str(work),"/work"], 'npm run test:conformance',classify="test:conformance")
    return git("rev-parse",head+"^{tree}").decode().strip()


def destination(api, phase, number, public, base, head, path, digest, *, timeout=30):
    """Check original scope, real PR files and immutable Git object identities."""
    match=re.fullmatch(r"feature/(uif-[1-9][0-9]*)-[a-f0-9]{12}",public)
    derived=match[1].upper() if match else None
    require(derived in SOURCE_SCOPES,"invalid ANQR destination scope")
    return destination_bound(api,phase,number,public,base,head,path,digest,issue=derived,paths_scope=SOURCE_SCOPES[derived],timeout=timeout)

def destination_bound(api,phase,number,public,base,head,path,digest,*,issue,paths_scope,timeout=30,allow_added=False):
    return scoped_destination(api,phase,number,public,base,head,path,digest,repo=REPO,issue=issue,paths_scope=frozenset(paths_scope),check_scope=check_scope,timeout=timeout,allow_added=allow_added)

def scoped_destination(api,phase,number,public,base,head,path,digest,*,repo,issue,paths_scope,check_scope,timeout=30,allow_added=False,append_parent=None,linear_heads=None):
    require(phase in ("before","after") and path=="-" and
            re.fullmatch(r"[1-9][0-9]*",str(number)) and re.fullmatch(r"feature/"+issue.lower()+r"-[a-f0-9]{12}",public) and
            all(re.fullmatch(r"[a-f0-9]{40}",v) for v in (base,head,digest)),
            "invalid ANQR destination scope")
    account=check_scope(api,timeout=timeout)
    endpoint="repos/"+repo
    pr=api(endpoint+"/pulls/"+str(number),timeout=timeout)
    require(str(pr["number"])==str(number) and pr["user"]["id"]==account
            and pr["head"]["repo"]["full_name"]==repo
            and pr["base"]["repo"]["full_name"]==repo
            and pr["head"]["ref"]==public and pr["head"]["sha"]==head
            and pr["base"]["ref"]=="develop" and pr["base"]["sha"]==base
            and pr["draft"] is False and pr["body"]=="Refs "+issue,
            "ANQR original pull request mismatch")
    tip=api(endpoint+"/git/ref/heads/develop",timeout=timeout)["object"]["sha"]
    head_obj=api(endpoint+"/git/commits/"+head,timeout=timeout)
    if linear_heads is not None:
        require(repo=="cix-project/cix" and type(linear_heads) is list and 2<=len(linear_heads)<=16 and len(set(linear_heads))==len(linear_heads)
                and all(re.fullmatch(r"[a-f0-9]{40}",h) for h in linear_heads) and linear_heads[-1]==head and append_parent is None,"invalid CIX linear source chain")
        append_parent=linear_heads[-2]
    require(head_obj["sha"]==head and head_obj["tree"]["sha"]==digest
            and [p["sha"] for p in head_obj["parents"]]==[append_parent or base],
            "ANQR candidate tree mismatch")
    if append_parent:
        require(repo=="cix-project/cix" and re.fullmatch(r"[a-f0-9]{40}",append_parent),"invalid CIX append parent")
        previous=base
        for oid in (linear_heads[:-1] if linear_heads else [append_parent]):
            prior=api(endpoint+"/git/commits/"+oid,timeout=timeout)
            require(prior["sha"]==oid and [p["sha"] for p in prior["parents"]]==[previous],"CIX append original parent mismatch")
            previous=oid
    files=api(endpoint+"/pulls/"+str(number)+"/files?per_page=100",timeout=timeout)
    paths=sorted(f["filename"] for f in files)
    require(bool(paths) and len(paths)==len(set(paths)) and set(paths)<=paths_scope
            and pr["changed_files"]==len(paths) and all(f["status"] in (("modified","added") if allow_added else ("modified",)) for f in files),
            "ANQR remote source scope mismatch")
    receipt=dict(pr=int(number),base=base,head=head,tree=digest,paths=paths)
    if phase=="before":
        require(pr["state"]=="open" and not pr["merged_at"] and tip==base
                and pr.get("mergeable") is True, "ANQR pull request not mergeable")
    else:
        require(pr["state"]=="closed" and pr["merged_at"] and
                re.fullmatch(r"[a-f0-9]{40}",pr["merge_commit_sha"]),
                "ANQR original merge not observed")
        merge=pr["merge_commit_sha"]
        merged=api(endpoint+"/git/commits/"+merge,timeout=timeout)
        require(merged["sha"]==merge and merged["tree"]["sha"]==digest
                and [p["sha"] for p in merged["parents"]]==[base,head],
                "ANQR merge custody mismatch")
        comparison=api(endpoint+"/compare/"+merge+"..."+tip+"?per_page=1",timeout=timeout)
        require(comparison["merge_base_commit"]["sha"]==merge,"ANQR merge not on develop")
        receipt["merge"]=merge
    return receipt
