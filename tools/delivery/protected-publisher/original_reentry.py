"""Exact wake binding for a native publication original known not to be sent.

No GitHub, Linear or systemd transport lives here. Callers must guard receipt
updates with the existing protected receiver and revalidate at actual entry.
"""
import hashlib
import json
import os
import stat
from pathlib import Path
import re

def enrolled_destination():
    """Read the single reviewed native publisher route, never infer one."""
    source=Path(__file__).with_name("native-routes.json")
    data=json.loads(source.read_text())
    if not (type(data) is dict and data.get("schema")=="protected-publisher-native-routes-v1"
            and type(data.get("routes")) is dict):
        raise SystemExit("native reentry enrollment differs")
    routes=[route for route in data["routes"].values()
            if type(route) is dict and route.get("publisher_default") is True]
    if not (len(routes)==1 and all(type(routes[0].get(field)) is str and routes[0][field]
            for field in ("repository","project_slug","team_key"))):
        raise SystemExit("native reentry default enrollment differs")
    return routes[0]


_NATIVE_DESTINATION=enrolled_destination()
REPO = _NATIVE_DESTINATION["repository"]
PROJECT = _NATIVE_DESTINATION["project_slug"]
TEAM_KEY = _NATIVE_DESTINATION["team_key"]
KEY = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")
PR = re.compile(r"[1-9][0-9]*")
SHA = re.compile(r"[0-9a-f]{40}")
IDENTITY = re.compile(r"[0-9a-f]{64}")
FIELDS = {"issue", "issue_id", "run_id", "run_identity", "branch", "staged_head",
          "pr", "node", "owner", "public_branch", "remote_head", "remote_base", "tree"}


class ReentryError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise ReentryError(message)


def read_json(path):
    payload = json.loads(Path(path).read_text())
    require(isinstance(payload, dict), "malformed original record")
    return payload


def validate_marker(marker):
    require(type(marker) is dict and set(marker) == FIELDS
            and all(type(marker[k]) is str and marker[k] for k in FIELDS-{"owner"})
            and type(marker["owner"]) is int and marker["owner"] > 0
            and KEY.fullmatch(marker["issue"]) and PR.fullmatch(marker["pr"])
            and IDENTITY.fullmatch(marker["run_identity"])
            and all(SHA.fullmatch(marker[k]) for k in ("staged_head","remote_head","remote_base","tree"))
            and re.fullmatch("feature/"+marker["issue"].lower()+r"-[a-z0-9_-]+",marker["branch"])
            and marker["public_branch"] == "feature/"+marker["issue"].lower()+"-"+marker["staged_head"][:12],
            "malformed exact wake binding")
    return marker


def reserved_snapshot(receipt_dir):
    """Only private numbered merge intents in reserved, never sending."""
    matches=[]
    for file in sorted(Path(receipt_dir).glob("merge-*.json")):
        try:
            original=read_json(file)
            number=original.get("pr")
            if (isinstance(number,str) and PR.fullmatch(number)
                    and file.name=="merge-"+number+".json" and original.get("phase")=="reserved"):
                matches.append(file.name)
        except (OSError,ValueError,ReentryError):
            continue
    return tuple(matches)


def resolve_reserved(receipt_dir, item, run, stage_head, pending_keys, *, original_name,
                     repository=None, project_id=None, project_slug=None, team_key=None,
                     phase="reserved", retained=None):
    """Derive wake binding from exact staged bytes and the passing native run."""
    root = Path(receipt_dir)
    require(phase in ("reserved","verified"),"invalid original recovery phase")
    native=(repository is None and project_id is None and project_slug is None and team_key is None)
    if native:
        repository,project_slug,team_key=REPO,PROJECT,TEAM_KEY
    else:
        require(all(type(value) is str and value for value in (repository,project_id,project_slug,team_key)),
                "public recovery route identity unavailable")
    try:
        key = item["Identifier"]
        require(KEY.fullmatch(key) and item["State"] == "In Review"
                and ((item["ProjectSlug"] == project_slug and item.get("ProjectID") in ("",project_id))
                     if not native else item["ProjectSlug"] == project_slug)
                and item["TeamKey"] == team_key
                and item["Title"] == run["Title"] and run["Identifier"] == key
                and run["Status"] == "succeeded" and not run["Kind"] and SHA.fullmatch(stage_head),
                "native issue is not the same verified staged candidate")
        branch=run["branchName"]
        event = (key, run["runID"], item["ID"], item["Description"])
        identity = hashlib.sha256(json.dumps([event, run["Title"]]).encode()).hexdigest()
        expected_binding=[identity,stage_head,branch];original_run=run["runID"];original_head=stage_head
        if retained is not None:
            require(run.get("nativePreparedRebase") is True and retained["head"]==stage_head and retained["binding"][2]==branch,
                    "prepared reviewed reserved original differs")
            expected_binding=retained["binding"];identity=expected_binding[0];original_head=expected_binding[1];original_run=retained["original_run_id"]
        require(isinstance(original_name,str) and re.fullmatch(r"merge-[1-9][0-9]*[.]json",original_name),
                "invalid reserved receipt name")
        original=read_json(root/original_name)
        number=original["pr"]
        require(PR.fullmatch(number) and original_name=="merge-"+number+".json"
                and original["phase"]==phase and original["issue"]==key and original["repo"]==repository
                and original["binding"]==expected_binding and (retained is None or number==retained["pr"]),
                "original is not a demonstrably unsent merge")
        saved=read_json(root/(number+".json"))
        require(not saved.get("pending") and all(saved[name]==original[name]
                for name in ("binding","node","owner","base","head","tree")), "original numbered receipt changed")
        if retained is not None:
            require(all(saved[k]==retained[k] for k in ("binding","node","owner","base","head","tree")),
                    "prepared reviewed reserved numbered receipt differs")
        for pending in pending_keys:
            require(not (len(pending)>3 and pending[:3]==("github",repository,identity))
                    and not (len(pending)>2 and pending[:3]==("linear-publication",item["ID"],original_run)),
                    "an original effect remains uncertain")
        # Other sidecars for the same native binding may not conflict.
        for other in root.glob("merge-*.json"):
            if other.name == original_name:
                continue
            previous = read_json(other)
            require(previous.get("binding") != original["binding"],
                    "more than one merge intent for the native original")
        return validate_marker(dict(issue=key,issue_id=item["ID"],run_id=original_run,
            run_identity=identity,branch=branch,staged_head=original_head,pr=number,node=saved["node"],
            owner=saved["owner"],public_branch=original["branch"],remote_head=saved["head"],
            remote_base=saved["base"],tree=saved["tree"]))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise ReentryError("incomplete exact original receipt or native identity") from exc



def prepared_snapshot(receipt_dir):
    """Candidate numbered originals with no merge intent, not yet evidence."""
    root=Path(receipt_dir)
    names=[]
    for file in sorted(root.glob("*.json")):
        if not re.fullmatch(r"[1-9][0-9]*[.]json",file.name):
            continue
        sidecar=root/("merge-"+file.name)
        if not sidecar.exists() and not sidecar.is_symlink():
            names.append(sidecar.name)
    return tuple(names)


def private_receipt(path):
    """Do not accept mutable links or foreign receipt files as wake proof."""
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as source:
        info=os.fstat(source.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid()
                and not (info.st_mode & 0o077) and info.st_nlink==1,"nonprivate prepared original")
        raw=source.read(16385)
    require(len(raw)<=16384,"oversized prepared original")
    data=json.loads(raw)
    require(type(data) is dict,"malformed prepared original")
    return data


def resolve_prepared(receipt_dir,item,run,stage,pending_keys,*,original_name,repository,project_id,project_slug,team_key,retained=None):
    """Prove the exact existing PR receipt predates any merge reservation.

    This consumes an original create receipt and numbered receipt, not an
    inferred absence of a remote request. No merge intent is created here.
    """
    root=Path(receipt_dir)
    try:
        key=item["Identifier"]
        require(KEY.fullmatch(key) and item["State"]=="In Review" and item["TeamKey"]==team_key
                and (item["ProjectID"]==project_id or
                     item["ProjectID"]=="" and item.get("ProjectSlug")==project_slug)
                and item["Title"]==run["Title"] and run["Identifier"]==key
                and run["Status"]=="succeeded" and not run["Kind"]
                and stage["issue_id"]==item["ID"] and stage["identifier"]==key
                and stage["run_id"]==(run.get("nativeCommittedStageSourceRunID") if run.get("nativeCommittedStageRecovery") else run.get("nativeStageSourceRunID") if run.get("nativeStageRecovery") else run["runID"]) and stage["branch"]==run["branchName"]
                and stage["repository"]=="https://github.com/"+repository+".git"
                and all(SHA.fullmatch(stage[x]) for x in ("head","base","tree")),
                "native prepared issue differs from staged original")
        require(isinstance(original_name,str) and re.fullmatch(r"merge-[1-9][0-9]*[.]json",original_name),
                "invalid prepared receipt name")
        number=original_name.removeprefix("merge-").removesuffix(".json")
        absent=root/original_name
        require(not absent.exists() and not absent.is_symlink(),"original merge intent already exists")
        saved=private_receipt(root/(number+".json"))
        event=(key,run["runID"],item["ID"],item["Description"])
        identity=hashlib.sha256(json.dumps([event,run["Title"]]).encode()).hexdigest()
        binding=[identity,stage["head"],stage["branch"]];original_run=run["runID"];original_head=stage["head"]
        if retained is not None:
            require(run.get("nativePreparedRebase") is True and retained["pr"]==number and retained["head"]==stage["head"]
                    and retained["binding"][2]==stage["branch"] and all(saved[k]==retained[k] for k in ("binding","node","owner","base","head","tree")),
                    "prepared reviewed numbered original differs")
            binding=retained["binding"];identity=binding[0];original_head=binding[1];original_run=retained["original_run_id"]
        creation_file=root/("create-"+original_head+".json")
        intent=private_receipt(creation_file)
        require(not saved.get("pending") and saved["binding"]==binding
                and saved["base"]==stage["base"] and saved["head"]==stage["head"]
                and saved["tree"]==stage["tree"],"prepared numbered receipt differs from original stage")
        expected=dict(binding=binding,owner=saved["owner"],base=stage["base"],tree=stage["tree"],
                      repository=repository,title=key+" Update related files",body="Refs "+key)
        if retained is not None:
            require(hashlib.sha256(creation_file.read_bytes()).hexdigest()==retained["creation_receipt_sha256"]
                    and all(intent[k]==expected[k] for k in ("binding","owner","repository","title","body")),
                    "prepared reviewed create receipt differs")
        else:require(intent==expected,"prepared create receipt differs from original")
        for pending in pending_keys:
            require(not (len(pending)>3 and pending[:3]==("github",repository,identity))
                    and not (len(pending)>2 and pending[:3]==("linear-publication",item["ID"],original_run)),
                    "an original effect remains uncertain")
        for other in root.glob("*.json"):
            if other.name==number+".json":
                continue
            if re.fullmatch(r"(?:merge-)?[1-9][0-9]*[.]json",other.name):
                prior=private_receipt(other)
                require(prior.get("binding")!=binding,"more than one prepared original")
        return validate_marker(dict(issue=key,issue_id=item["ID"],run_id=original_run,
            run_identity=identity,branch=stage["branch"],staged_head=original_head,pr=number,
            node=saved["node"],owner=saved["owner"],public_branch="feature/"+key.lower()+"-"+original_head[:12],
            remote_head=saved["head"],remote_base=saved["base"],tree=saved["tree"]))
    except (OSError,KeyError,ValueError,TypeError) as exc:
        raise ReentryError("incomplete exact prepared receipt or native identity") from exc

def verify_original_pr(marker, pr, viewer, *, repository=REPO, merged=False):
    validate_marker(marker)
    try:
        require(pr["node_id"]==marker["node"] and int(pr["number"])==int(marker["pr"])
                and pr["user"]["id"]==marker["owner"]==viewer
                and pr["state"]==("closed" if merged else "open")
                and pr["draft"] is False and bool(pr.get("merged_at")) is merged
                and pr["head"]["repo"]["full_name"]==repository and pr["head"]["ref"]==marker["public_branch"]
                and pr["head"]["sha"]==marker["remote_head"]
                and pr["base"]["repo"]["full_name"]==repository and pr["base"]["ref"]=="develop"
                and pr["base"]["sha"]==marker["remote_base"],
                "remote is not the exact open original")
    except (KeyError, ValueError, TypeError) as exc:
        raise ReentryError("incomplete exact original PR") from exc
    return marker


def marker_path(root, issue):
    require(isinstance(issue,str) and KEY.fullmatch(issue),"invalid exact wake issue")
    return Path(root)/("wake-"+issue+".json")


def read_wake(root, issue):
    file=marker_path(root,issue)
    if not file.exists():
        return None
    stored=read_json(file)
    require(set(stored)=={"phase","binding"} and stored["phase"] in ("queued","retired")
            and validate_marker(stored["binding"])["issue"]==issue, "invalid queued wake record")
    return stored if stored["phase"]=="queued" else None


def record_wake(root, marker, *, record):
    """Caller holds enrolled custody lock. Same binding may be re-woken."""
    issue=validate_marker(marker)["issue"]
    file=marker_path(root,issue)
    prior=read_wake(root,issue)
    if prior is not None:
        require(prior["binding"] == marker, "another original wake is still queued")
        return marker
    record(file,dict(phase="queued",binding=marker))
    return marker


def retire_wake(root, marker, *, record):
    """Retire only this exact marker; source operation receipts remain intact."""
    issue=validate_marker(marker)["issue"]
    prior=read_wake(root,issue)
    if prior is None:
        return False
    require(prior["binding"]==marker,"original wake changed")
    record(marker_path(root,issue),dict(phase="retired",binding=marker))
    return True
