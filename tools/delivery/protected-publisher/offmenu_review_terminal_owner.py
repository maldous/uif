"""Dormant owner-only prior PR/custody observation for terminal review recovery.

No new publisher route, upload, validator invocation, merge, or reviewer action.
The existing enrolled owner must invoke this under its incumbent lock/receiver
and a separately verified fresh native owner/source authority.  V1 unchanged.
"""
from __future__ import annotations

import ast
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

from custody_receiver import Receiver, operation_key
from offmenu_enrollment import load_enrollment, read_private, referenced
from offmenu_owner import REPO, check_scope
from offmenu_review_receipt import review_input
from offmenu_validation import request_for, retained_request
from offmenu_review_terminal import canonical, digest, fingerprint, require, _json

PHASE = "offmenu-review-terminal-owner-custody"


def _sha(value, n=64):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{" + str(n) + r"}", value) is not None


def prepared_identity(stage, validation, prepared_raw, creation_raw, numbered_raw, *, host_run_id, host_evidence_sha256):
    """Authenticate retained original PR/positive validation before owner readback."""
    require(all(isinstance(x, bytes) and 0 < len(x) <= 1024*1024 for x in (prepared_raw, creation_raw, numbered_raw)),
            "terminal owner prepared receipt extent")
    prepared, creation, numbered = [_json(x.decode()) for x in (prepared_raw, creation_raw, numbered_raw)]
    req = request_for(stage)
    visible = review_input(stage, validation)
    key = req["operation_key"]
    require(set(prepared) == {"authority","operation_key","original","pr"}
            and prepared["operation_key"] == key and prepared["original"] == req["identity"]
            and prepared["authority"] == req["authority"], "terminal prior original or authority differs")
    pr = prepared["pr"]
    require(pr.get("awaiting_offmenu_validation") is True and pr.get("issue") == stage["identifier"]
            and pr.get("branch") == stage["public_branch"] and pr.get("public_branch") == stage["public_branch"]
            and all(pr.get(k) == stage[k] for k in ("head", "base", "tree", "paths"))
            and type(pr.get("pr")) is int and pr["pr"] > 0,
            "terminal prepared numbered identity differs")
    binding = [stage["run_id"], stage["head"], stage["branch"]]
    require(set(numbered) == {"base","binding","head","node","owner","tree"}
            and numbered["binding"] == binding
            and all(numbered[k] == stage[k] for k in ("base","head","tree"))
            and type(numbered["owner"]) is int and numbered["owner"] > 0
            and re.fullmatch(r"PR_[A-Za-z0-9_-]+", numbered["node"]) is not None,
            "terminal numbered owner receipt differs")
    require(set(creation) == {"base","binding","body","owner","repository","title","tree"}
            and creation["binding"] == binding and creation["owner"] == numbered["owner"]
            and creation["repository"] == REPO and creation["base"] == stage["base"] and creation["tree"] == stage["tree"]
            and all(isinstance(creation[k],str) and bool(creation[k]) for k in ("title","body")),
            "terminal original PR creation receipt differs")
    require(re.fullmatch(r"run-[a-f0-9]+",host_run_id) is not None and host_run_id != stage["run_id"]
            and _sha(host_evidence_sha256), "terminal committed host identity")
    return dict(issue_id=stage["issue_id"],identifier=stage["identifier"],source_run_id=stage["run_id"],host_run_id=host_run_id,
                host_evidence_sha256=host_evidence_sha256,operation_key=key,head=stage["head"],base=stage["base"],tree=stage["tree"],
                branch=stage["branch"],public_branch=stage["public_branch"],pr_number=pr["pr"],pr_node=numbered["node"],
                pr_owner=numbered["owner"],prepared_receipt_sha256=digest(prepared_raw),creation_receipt_sha256=digest(creation_raw),
                numbered_receipt_sha256=digest(numbered_raw), validation_sha256=visible["validation_receipt_sha256"],
                validation_input_sha256=fingerprint(visible))


def controller_functions(runtime):
    """Same three vetted pure incumbent Controller functions, exact source pin.

    No model code, plugin import, arbitrary command, or new source authority.
    """
    relative = "src/offmenu/delivery/integration.py"
    path = Path(runtime["source"]) / relative
    info=path.lstat()
    require(path.resolve()==path and stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid()
            and info.st_nlink==1 and not info.st_mode&0o022 and 0<info.st_size<=1024*1024,
            "terminal exact reviewed Controller source custody")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as f:
        before=os.fstat(f.fileno());raw=f.read(1024*1024+1);after=os.fstat(f.fileno())
    require(before.st_ino==info.st_ino and before.st_dev==info.st_dev and len(raw)==after.st_size==before.st_size
            and before.st_mtime_ns==after.st_mtime_ns and before.st_ctime_ns==after.st_ctime_ns,
            "terminal reviewed Controller source changed")
    require(digest(raw) == runtime["sourceHashes"][relative], "terminal incumbent Controller source differs")
    tree = ast.parse(raw)
    names = {"fingerprint","read_claim","claim_releasable"}
    defs = [node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in names]
    require(len(defs) == 3 and {x.name for x in defs} == names, "terminal incumbent Controller functions differ")
    scope = dict(Path=Path,hashlib=hashlib,json=json,DeliveryError=ValueError)
    exec(compile(ast.Module(body=defs,type_ignores=[]),str(path),"exec"),scope)
    return tuple(scope[n] for n in ("fingerprint","read_claim","claim_releasable"))


@contextmanager
def existing_owner_lock(root):
    root = Path(root); info = root.lstat()
    require(root.is_absolute() and root.resolve() == root and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
            "terminal existing owner root unavailable")
    path = root/"repository-owner.lock"
    fd = os.open(path,os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        st = os.fstat(fd); current = path.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid() and st.st_nlink == 1
                and not st.st_mode & 0o077 and (st.st_dev,st.st_ino) == (current.st_dev,current.st_ino),
                "terminal existing repository-owner.lock differs")
        # Same Controller order: repository-owner.lock, then receiver. Never
        # take this lock from inside receiver egress; no waiting/reentrancy.
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _unrelated_binding_only_scratch(directory, binding, plan, owner, info, binding_info):
    """Exact incumbent mkdtemp input-only artifact; never inspect or erase it as a transaction.

    Only the reviewed v4 gateway shape is recognised. A partially written or
    extended invocation (including any observation file), an unknown owner,
    or a target-related input stays held. The separate deterministic
    transaction namespace, incumbent claim pointer and receiver are still
    scanned normally, under the existing locks.
    """
    require(re.fullmatch(r"\.native-owner-call-[A-Za-z0-9]{6}",directory.name)
            and directory.resolve()==directory and stat.S_ISDIR(info.st_mode)
            and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700
            and sorted(p.name for p in directory.iterdir())==["binding.json"],
            "terminal unknown incumbent invocation scratch")
    fields={"version","repository","pr_number","issue_id","owner","head","base","tree",
            "policy_sha256","capacity_policy_sha256","validation_operation_key","outputs","head_branch",
            "validation_contract"}
    require(set(binding) in (fields,fields|{"project_id","full_issue_acceptance_sha256"})
            and type(binding["version"]) is int and binding["version"]==4
            and binding["repository"]==REPO and binding["owner"]==owner
            and type(binding["pr_number"]) is int and 0<binding["pr_number"]<=9007199254740991
            and isinstance(binding["issue_id"],str)
            and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",binding["issue_id"])
            and all(_sha(binding[k],40) for k in ("head","base","tree"))
            and binding["head"]!=binding["base"]
            and all(_sha(binding[k]) for k in ("policy_sha256","capacity_policy_sha256","validation_operation_key"))
            and isinstance(binding["head_branch"],str)
            and re.fullmatch(r"(?:feature|bugfix)/[a-z0-9][a-z0-9/-]{0,159}",binding["head_branch"])
            and not binding["head_branch"].endswith("/") and "//" not in binding["head_branch"],
            "terminal incumbent invocation binding differs")
    if "project_id" in binding:
        require(binding["project_id"]=="ce60c1ab-a732-4a71-8471-14c9dc393886"
                and _sha(binding["full_issue_acceptance_sha256"]),"terminal incumbent invocation project differs")
    c=binding["validation_contract"];outputs=binding["outputs"]
    def paths(items):
        return (isinstance(items,list) and bool(items) and all(isinstance(p,str) and p
                and not p.startswith("/") and "\\" not in p and not any(ord(ch)<32 for ch in p)
                and not any(x in ("",".","..",".git") for x in p.split("/")) for p in items)
                and items==sorted(set(items)))
    require(type(c) is dict and set(c)=={"version","route","implementation_actors","source_paths",
            "receipt_sha256","scope_review_sha256","policy_adoption_sha256"} and type(c["version"]) is int
            and c["version"]==1 and c["route"] in ("windmill","independent-cloud")
            and isinstance(c["implementation_actors"],list) and bool(c["implementation_actors"])
            and all(isinstance(x,str) and bool(x) for x in c["implementation_actors"])
            and c["implementation_actors"]==sorted(set(c["implementation_actors"]))
            and paths(c["source_paths"]) and type(outputs) is dict and paths(sorted(outputs))
            and all(_sha(x) for x in outputs.values())
            and all(_sha(c[k]) for k in ("receipt_sha256","policy_adoption_sha256"))
            and (c["scope_review_sha256"] is None if c["route"]=="windmill" else _sha(c["scope_review_sha256"])),
            "terminal incumbent invocation validation binding differs")
    require(binding["issue_id"]!=plan["issue_id"] and binding["pr_number"]!=plan["pr_number"]
            and binding["validation_operation_key"]!=plan["operation_key"] and binding["head"]!=plan["head"]
            and binding["head_branch"] not in (plan["branch"],plan["public_branch"]),
            "terminal target-related incumbent invocation scratch")
    def identity(st):
        return (st.st_dev,st.st_ino,st.st_mode,st.st_uid,st.st_nlink,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    after=directory.lstat()
    require(identity(info)==identity(after) and identity(binding_info)==identity((directory/"binding.json").lstat()),
            "terminal incumbent invocation scratch changed")


def controller_no_review_effect(root, plan, owner, functions):
    """Existing Controller complete transaction scan under incumbent lock.

    This first failed reviewer cannot already have a related qualified material
    or transaction. Unrelated releasable transactions are preserved unchanged.
    """
    fp, read_claim, releasable = functions
    require(isinstance(owner,str) and bool(owner),"terminal authenticated owner missing")
    root = Path(root); observed = []
    def load(p):
        raw = read_private(p); obj = _json(raw.decode())
        observed.append((str(p.relative_to(root)),digest(raw)))
        return obj
    active=root/"active-owner.json"; legacy=root/"repository-claim.json"
    pointer=active if active.exists() or active.is_symlink() else legacy
    if pointer.exists() or pointer.is_symlink():
        load(pointer); claim=read_claim(pointer,root); directory=Path(claim["directory"])
        require(directory.resolve()==directory and directory.is_relative_to(root),"terminal active owner directory differs")
        b=load(directory/"binding.json"); s=load(directory/"state.json")
        require(claim["owner"]==owner and s.get("binding_sha256",fp(b))==fp(b) and releasable(s),
                "terminal existing active owner not releasable")
    for directory in sorted(root.iterdir()):
        require(not directory.is_symlink(),"terminal Controller namespace symlink")
        if not directory.is_dir():continue
        binding=directory/"binding.json"
        if directory.name.startswith(".native-owner-call-"):
            # The actual JS gateway writes this input separately from its
            # transaction-<binding fingerprint> directory. No state is
            # expected in a binding-only scratch; never create/delete it.
            info=directory.lstat()
            binding_info=binding.lstat()
            require(stat.S_ISREG(binding_info.st_mode) and stat.S_IMODE(binding_info.st_mode)==0o600
                    and binding_info.st_uid==os.geteuid() and binding_info.st_nlink==1,
                    "terminal incumbent invocation binding mode differs")
            b=load(binding)
            _unrelated_binding_only_scratch(directory,b,plan,owner,info,binding_info)
            continue
        if not binding.exists():
            require(not directory.name.startswith("transaction-") and not (directory/"repository-claim.json").exists()
                    and not (directory/"state.json").exists(),"terminal partial Controller transaction")
            continue
        b=load(binding)
        if b.get("repository")!=REPO:continue
        s=load(directory/"state.json")
        require(s.get("binding_sha256",fp(b))==fp(b),"terminal Controller state binding differs")
        related=(b.get("issue_id")==plan["issue_id"] or b.get("pr_number")==plan["pr_number"]
                 or b.get("validation_operation_key")==plan["operation_key"] or b.get("head")==plan["head"])
        require(not related,"terminal original already has Controller transaction; reconcile, never re-review")
    # Any earlier projected review/material or partial merge outcome is held.
    related_material=root/("offmenu-reviewed-"+plan["operation_key"]+".json")
    require(not related_material.exists() and not related_material.is_symlink(),"terminal prior owner review material exists")
    return fingerprint(sorted(set(observed)))


def receiver_no_review_effect(path, plan):
    """Fixed read-only committed intent scan, only during existing receiver egress."""
    p=Path(path); st=p.lstat()
    require(p.name=="custody.sqlite" and p.resolve()==p and stat.S_ISREG(st.st_mode)
            and st.st_uid==os.geteuid() and st.st_nlink==1 and not st.st_mode&0o077,"terminal existing receiver custody differs")
    create=("github",REPO,plan["source_run_id"],plan["head"],plan["branch"],"create-ref",
            "refs/heads/"+plan["public_branch"],plan["head"])
    found=[]
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        for encoded,phase,raw in db.execute("SELECT op,phase,receipt FROM intent"):
            op=tuple(json.loads(encoded));require(operation_key(op)==encoded,"terminal malformed receiver original")
            related=(op[:3]==("github",REPO,plan["source_run_id"])
                     or op[:2] in (("offmenu-linear",plan["issue_id"]),("linear-publication",plan["issue_id"]),
                                  ("offmenu-prepared-rebind",plan["issue_id"]))
                     or REPO in op and any(x in op for x in (plan["head"],plan["public_branch"],plan["branch"])))
            if not related:continue
            require(op==create and phase=="settled" and Receiver._retained_receipt(encoded,raw),
                    "terminal prior review/merge/publication effect or unknown intent")
            found.append(raw)
    require(len(found)==1,"terminal exact original create-ref not settled")
    return digest(found[0].encode())


def observe_original_pr(plan, stage, api):
    """Existing owner API scope; fixed read-only PR/commit/ref/review reads only."""
    owner=check_scope(api)
    require(owner==plan["pr_owner"],"terminal owner account changed")
    ep="repos/"+REPO; n=plan["pr_number"]
    pr=api(f"{ep}/pulls/{n}",timeout=15)
    require(pr["number"]==n and pr["node_id"]==plan["pr_node"] and pr["user"]["id"]==owner
            and pr["head"]["repo"]["full_name"]==pr["base"]["repo"]["full_name"]==REPO
            and pr["head"]["ref"]==plan["public_branch"] and pr["base"]["ref"]=="develop"
            and pr["head"]["sha"]==plan["head"] and pr["base"]["sha"]==plan["base"]
            and pr["state"]=="open" and pr["draft"] is False and not pr.get("merged_at")
            and not pr.get("merged"),"terminal exact open unmerged numbered original differs")
    commit=api(ep+"/git/commits/"+plan["head"],timeout=15)
    ref=api(ep+"/git/ref/heads/"+plan["public_branch"],timeout=15)["object"]["sha"]
    tip=api(ep+"/git/ref/heads/develop",timeout=15)["object"]["sha"]
    require(commit["sha"]==ref==plan["head"] and commit["tree"]["sha"]==plan["tree"]
            and [p["sha"] for p in commit["parents"]]==[tip]==[plan["base"]],
            "terminal original source or develop advanced")
    files=api(f"{ep}/pulls/{n}/files?per_page=100",timeout=15)
    require(pr["changed_files"]==len(files) and all(x["status"]=="modified" for x in files)
            and sorted(x["filename"] for x in files)==stage["paths"],"terminal current original paths differ")
    reviews=api(f"{ep}/pulls/{n}/reviews?per_page=100",timeout=15)
    comments=api(f"{ep}/pulls/{n}/comments?per_page=100",timeout=15)
    require(reviews==[] and comments==[],"terminal external reviewer effect or unknown response")
    return dict(live_base=tip,ref_head=ref,state="open",merged=False,draft=False,public_review_count=0,public_review_comment_count=0)


def locked_owner_observation(stage,validation,prepared_raw,creation_raw,numbered_raw,*,host_run_id,host_evidence_sha256,
                             state,publisher_root,receiver,api,verify_fresh_authority,finalize=None):
    """Only existing authenticated owner invocation. No receipt or remote effect writes.

    The existing receiver takes/releases its normal owner lease; no new effect intent.

    `verify_fresh_authority` must return independently authenticated exact
    source authority under the native route (including any separately qualified
    working-state lineage). This function does not authorize a Ready issue.
    """
    plan=prepared_identity(stage,validation,prepared_raw,creation_raw,numbered_raw,
                           host_run_id=host_run_id,host_evidence_sha256=host_evidence_sha256)
    enrollment=load_enrollment(state);runtime=enrollment["runtime"];root=Path(runtime["claimRoot"])
    validation_root=Path(enrollment["validation_root"])
    _,material=referenced(validation_root,enrollment["policy_material"]);policy=_json(material.decode())
    owner=policy["publisher_owner"]
    require(owner==policy["policy_adoption"]["owner"],"terminal existing owner policy changed")
    functions=controller_functions(runtime)
    publisher_root=Path(publisher_root)
    require(receiver.authority.root==publisher_root and receiver.authority.db_path==publisher_root/"custody.sqlite",
            "terminal existing elected receiver unavailable")
    with existing_owner_lock(root):
        def authorize():
            require(verify_fresh_authority()==stage["owner_source_projection"]["source_authority"],
                    "terminal original fresh owner authority changed")
        with receiver.egress(authorize=authorize):
            # Retained raw prepared/creation/numbered records must still be
            # byte-identical under the incumbent lock; never replace them.
            expected=(validation_root/("offmenu-prepared-"+plan["operation_key"]+".json"),
                      publisher_root/"public/offmenu"/("create-"+plan["head"]+".json"),
                      publisher_root/"public/offmenu"/(str(plan["pr_number"])+".json"))
            for p,raw in zip(expected,(prepared_raw,creation_raw,numbered_raw)):
                require(read_private(p)==raw,"terminal retained original changed under owner lock")
            prior_validation=validation_root/("offmenu-validation-"+plan["operation_key"]+".receipt.json")
            prior_request=validation_root/("offmenu-validation-"+plan["operation_key"]+".json")
            require(_json(read_private(prior_validation).decode())==validation
                    and retained_request(stage,prior_request)["operation_key"]==plan["operation_key"],
                    "terminal retained validator source changed under owner lock")
            forbidden=(validation_root/("offmenu-settled-"+plan["operation_key"]+".json"),
                       publisher_root/"public/offmenu"/("merge-"+str(plan["pr_number"])+".json"))
            require(all(not p.exists() and not p.is_symlink() for p in forbidden),
                    "terminal original already settled or merge intent exists")
            ctrl=controller_no_review_effect(root,plan,owner,functions)
            create=receiver_no_review_effect(receiver.authority.db_path,plan)
            remote=observe_original_pr(plan,stage,api)
            authorize()
            require(controller_no_review_effect(root,plan,owner,functions)==ctrl
                    and receiver_no_review_effect(receiver.authority.db_path,plan)==create,
                    "terminal prior custody changed during observation")
            observation=dict(version=1,phase=PHASE,**plan,**remote,controller_observation_sha256=ctrl,
                        create_ref_receipt_sha256=create,merge_intent_count=0,unknown_effect_count=0)
            # Archive finalization, if explicitly supplied by the existing
            # authenticated owner, occurs before releasing either lock.
            return finalize(observation) if finalize is not None else observation


# Diagnostic only: never output exception text, traceback paths, locals or
# data-derived labels. Keys are incumbent static require() messages. Values
# are a deliberately finite, source-reviewed vocabulary for owner supervision.
_TERMINAL_OWNER_CHECK_CODES = {
    "terminal owner prepared receipt extent": "prepared-extent",
    "terminal prior original or authority differs": "prepared-authority",
    "terminal prepared numbered identity differs": "prepared-pr",
    "terminal numbered owner receipt differs": "numbered-owner",
    "terminal original PR creation receipt differs": "numbered-creation",
    "terminal committed host identity": "committed-host",
    "terminal exact reviewed Controller source custody": "controller-source-custody",
    "terminal incumbent Controller functions differ": "controller-functions",
    "terminal incumbent Controller source differs": "controller-source-hash",
    "terminal reviewed Controller source changed": "controller-source-changed",
    "terminal existing owner root unavailable": "controller-root",
    "terminal existing repository-owner.lock differs": "controller-lock",
    "terminal authenticated owner missing": "controller-owner",
    "terminal active owner directory differs": "controller-active-directory",
    "terminal existing active owner not releasable": "controller-active-held",
    "terminal Controller namespace symlink": "controller-namespace",
    "terminal partial Controller transaction": "controller-partial",
    "terminal unknown incumbent invocation scratch": "controller-scratch-unknown",
    "terminal incumbent invocation binding differs": "controller-scratch-binding",
    "terminal incumbent invocation binding mode differs": "controller-scratch-binding-mode",
    "terminal incumbent invocation project differs": "controller-scratch-project",
    "terminal incumbent invocation validation binding differs": "controller-scratch-validation",
    "terminal target-related incumbent invocation scratch": "controller-scratch-target-held",
    "terminal incumbent invocation scratch changed": "controller-scratch-changed",
    "terminal Controller state binding differs": "controller-state-binding",
    "terminal original already has Controller transaction; reconcile, never re-review": "controller-target-held",
    "terminal prior owner review material exists": "controller-review-material",
    "terminal existing receiver custody differs": "receiver-custody",
    "terminal malformed receiver original": "receiver-malformed-original",
    "terminal prior review/merge/publication effect or unknown intent": "receiver-target-held",
    "terminal exact original create-ref not settled": "receiver-create-ref",
    "terminal owner account changed": "pr-owner",
    "terminal exact open unmerged numbered original differs": "pr-numbered",
    "terminal original source or develop advanced": "pr-source-or-base",
    "terminal current original paths differ": "pr-source-paths",
    "terminal external reviewer effect or unknown response": "pr-review-effect",
    "terminal existing elected receiver unavailable": "owner-receiver",
    "terminal existing owner policy changed": "owner-policy",
    "terminal original fresh owner authority changed": "owner-fresh-authority",
    "terminal retained original changed under owner lock": "owner-original-changed",
    "terminal retained validator source changed under owner lock": "owner-validator-changed",
    "terminal original already settled or merge intent exists": "owner-settled-or-merge",
    "terminal prior custody changed during observation": "owner-custody-changed",
    "terminal exact owner timestamp unavailable": "owner-timestamp",
    "terminal owner diagnostic custody": "owner-log-custody",
    "terminal compressed log extent": "owner-log-compressed-extent",
    "terminal log changed while reading": "owner-log-changed",
    "terminal retained log too large": "owner-log-extent",
    "terminal retained log rotated or changed": "owner-log-rotated",
    "terminal log replaced": "owner-log-replaced",
    "terminal incomplete log": "owner-log-incomplete",
    "terminal owner log retention extent": "owner-log-retention",
    "terminal duplicate log rotation": "owner-log-duplicate",
    "terminal exact own Ready transition absent or ambiguous": "owner-ready-transition",
    "terminal daemon log root": "owner-log-root",
    "terminal later owner transition or edit": "owner-ready-later-edit",
    "terminal later or unsorted comment": "owner-comment-order",
    "terminal current original Ready scope differs": "owner-ready-scope",
    "terminal complete comment metadata differs": "owner-comment-metadata",
    "terminal exact own transition bytes differ": "owner-transition-bytes",
    "terminal raw DB/WAL pair changed during projection": "snapshot-pair-projection",
    "terminal original private session root": "snapshot-session-root",
    "terminal original session pair changed": "snapshot-session-changed",
    "terminal native archive root differs": "archive-root",
    "terminal archive identity": "archive-identity",
    "terminal existing archive differs; no overwrite": "archive-prior-changed",
    "terminal raw archive absent": "archive-sidecar-absent",
    "terminal locked owner observation differs": "archive-owner-observation",
    "terminal archived prior reviewer not failed": "archive-prior-status",
    "terminal source / positive validator / old host differs": "archive-original-binding",
    "terminal original reserved journal or placeholder differs": "archive-model-placeholder",
    "terminal prepared raw custody digests differ": "archive-prepared-digests",
    "duplicate JSON member in terminal evidence": "snapshot-json-duplicate",
    "invalid terminal JSON number": "snapshot-json-number",
    "terminal message extent": "snapshot-message-extent",
    "terminal message not object": "snapshot-message-shape",
    "terminal snapshot not private regular bounded owner file": "snapshot-file-custody",
    "terminal snapshot changed during read": "snapshot-file-changed",
    "terminal snapshot path changed": "snapshot-file-path",
    "terminal original worktree identity unavailable": "snapshot-worktree",
    "terminal reviewer locator original route/role differs": "snapshot-reviewer-locator",
    "unqualified terminal review input": "snapshot-review-input",
    "terminal snapshot schema differs": "snapshot-db-schema",
    "terminal snapshot directory is not owner private": "snapshot-directory",
    "terminal DB/WAL pair changed": "snapshot-db-pair-changed",
    "terminal session not an independent failed root": "snapshot-session-identity",
    "terminal snapshot is not a retained DB/WAL pair": "snapshot-db-pair",
    "terminal provider rate-limit not independently observed": "snapshot-provider-terminal",
    "terminal reviewer tool path outside exact source/role": "snapshot-tool-path",
    "terminal tool identity/outcome differs": "snapshot-tool-outcome",
    "terminal read tool has additional unprojected input or result": "snapshot-tool-unprojected",
    "terminal snapshot has unrelated or unprojected activity": "snapshot-activity",
    "terminal message identity/chronology differs": "snapshot-message-identity",
    "terminal DB/WAL pair differs": "snapshot-db-pair-digest",
    "terminal snapshot message count differs": "snapshot-message-count",
    "terminal verdict write was not exact existing-file refusal": "snapshot-verdict-write",
    "terminal review identity/time window": "snapshot-review-window",
    "unexpected model activity before terminal failure": "snapshot-model-activity",
    "terminal session time bound": "snapshot-session-time",
}
_TERMINAL_OWNER_STATIC_VALIDATOR_CODES = {
    "canonical owner material": "retained-material-path",
    "private owner material": "retained-material-custody",
    "owner material changed": "retained-material-changed",
    "owner material digest": "retained-material-hash",
    "owner material namespace": "retained-material-namespace",
    "owner enrollment schema": "owner-enrollment-schema",
    "owner namespace": "owner-enrollment-root",
    "actual OffMenu committed implementation actor": "committed-actor",
    "actual native implementation actor": "native-actor",
    "original source stage already carries authority": "native-source-projection",
    "original public PR branch differs": "native-public-branch",
    "original native OffMenu identity": "native-source-identity",
    "original validation identity changed": "validator-original-identity",
    "exact terminal validation review input": "validator-review-input",
    "actual successful checks": "validator-checks",
    "fixed source test checks": "validator-fixed-checks",
    "validation evidence digests": "validator-digests",
    "positive successor receipt differs": "validator-successor-receipt",
    "retained successor lineage differs": "validator-successor-lineage",
    "successor terminal without original reservation": "validator-successor-reservation",
    "OffMenu incumbent owner scope changed": "owner-repo-scope",
    "OffMenu current source protection changed": "owner-repo-protection",
}
_TERMINAL_OWNER_STAGE_CODES = {
    "finish-document": {"produce_offmenu_terminal_archive": "producer",
                        "offmenu_terminal_fresh": "fresh-owner",
                        "fresh": "fresh-owner", "finalize": "archive-finalizer",
                        "_offmenu_owner_stage_source": "source-stage",
                        "verify_native_committed_stage": "committed-source",
                        "native_route_history": "native-route-history"},
    "offmenu_review_terminal_owner.py": {"prepared_identity": "prepared-original",
                        "controller_functions": "controller-source",
                        "existing_owner_lock": "controller-lock",
                        "controller_no_review_effect": "controller-no-effect",
                        "receiver_no_review_effect": "receiver-no-effect",
                        "observe_original_pr": "public-pr-readback",
                        "locked_owner_observation": "locked-owner",
                        "authorize": "fresh-owner"},
    "offmenu_review_terminal_archive.py": {"working_line": "owner-transition",
                        "ready_scope": "fresh-ready-scope",
                        "_private_log": "owner-transition-log",
                        "stable_terminal_capture": "private-terminal-snapshot",
                        "publish_archive": "archive-write",
                        "archive_path": "archive-path", "_exclusive": "archive-exclusive"},
    "offmenu_review_terminal.py": {"project_terminal_snapshot": "terminal-projection",
                        "session_locator": "terminal-session-locator"},
    "offmenu_enrollment.py": {"load_enrollment": "owner-enrollment",
                        "actor_for": "implementation-actor", "read_private": "private-owner-read",
                        "referenced": "owner-reference"},
    "offmenu_owner_flow.py": {"project_ordinary_stage": "source-projection",
                        "verify_toolchain_successor_receipt": "validator-lineage"},
    "offmenu_validation.py": {"retained_request": "validator-request",
                        "request_for": "validator-request", "_retained": "retained-validator"},
    "offmenu_review_receipt.py": {"review_input": "validator-review-input"},
    "offmenu_owner.py": {"check_scope": "public-owner-scope"},
}


def terminal_owner_diagnostics(error):
    """Return only finite static labels; never serialize exception/traceback data.

    Standard ValueError/JSONDecodeError only. Unrecognized errors retain a
    scoped fixed stage, determined from trusted code-frame identity, not
    exception text. No program-path change or altered authorization.
    """
    if type(error) not in (ValueError,json.JSONDecodeError):
        return {}
    root=Path(__file__).resolve().parent
    stage="unclassified"
    tb=error.__traceback__
    while tb is not None:
        code=tb.tb_frame.f_code
        # Only exact trusted module paths, no printed filename/function name.
        for name,checks in _TERMINAL_OWNER_STAGE_CODES.items():
            if code.co_filename==str(root/name) and code.co_name in checks:
                candidate=checks[code.co_name]
                # A generic private-file helper must not erase the
                # already-known failing owner stage that called it.
                helpers={"private-owner-read","owner-reference","validator-request","retained-validator"}
                if candidate not in helpers or stage in helpers|{"unclassified","producer","locked-owner"}:
                    stage=candidate
                break
        tb=tb.tb_next
    check="invalid-json" if type(error) is json.JSONDecodeError else "unclassified"
    if type(error) is ValueError and len(error.args)==1 and type(error.args[0]) is str:
        message=error.args[0]
        check=_TERMINAL_OWNER_CHECK_CODES.get(message,
                _TERMINAL_OWNER_STATIC_VALIDATOR_CODES.get(message.removeprefix("OffMenu validator held: "),check))
    return {"owner_stage":stage,"owner_check":check}
