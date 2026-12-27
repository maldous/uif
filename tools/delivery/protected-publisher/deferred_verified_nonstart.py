"""Raw native custody check for a deferred verified pre-model nonstart."""
import hashlib
import json
import re

_SHA = re.compile(r"[a-f0-9]{64}")
_RUN = re.compile(r"run-[a-f0-9]+")
_OBJECT = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")
_SESSION = re.compile(r"ses_[A-Za-z0-9]+")
_RECEIPT = ("issue_id","run_id","command_sha256","launcher_sha256","model_config_sha256","head","reason","evidence_sha256")
_RESERVE = ("version","issue_id","identifier","original_run_id","successor_run_id","receipt_sha256","consumed_sha256","evidence_sha256","launcher_sha256","model_config_sha256","head","scope_sha256")
_COMPLETE = ("version","issue_id","original_run_id","successor_run_id","observed_session","terminal_journal_sha256","reservation_sha256")

def _sha(raw): return hashlib.sha256(raw).hexdigest()
def _name(prefix, issue, run): return prefix + _sha((issue + "\0" + run).encode()) + ".json"
def _issue(prefix, issue, suffix=".json"): return prefix + _sha(issue.encode()) + suffix
def _strict(raw, keys):
    value=json.loads(raw)
    if type(value) is not dict or tuple(value) != keys or json.dumps(value,separators=(",",":"),ensure_ascii=False).encode()!=raw: return None
    return value

def _digest(value):
    """Match Go json.Marshal for this all-string, ordered scope projection."""
    return _sha(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())

def _scope(binding, launch):
    """Recompute workspace.deferredNonstartScope; never trust a stored digest."""
    route = binding["route"]
    authority = binding["source_authority"]
    adapter = route["deferred_receipt_adapter"]
    projection = {
        "binding": {
            "version": 2,
            "issue_id": binding["issue_id"],
            "identifier": binding["identifier"],
            "branch": binding["branch_name"],
            "route_key": route["key"],
            "team_id": route["team_id"],
            "project_id": route["project_id"],
            "repository": route["clone_url"],
            "base_branch": route["base_branch"],
            "source_owner_id": route["source_owner_id"],
            "authority_owner_id": authority["owner_id"],
            "authority_issue_id": authority["issue_id"],
            "authority_team_id": authority["team_id"],
            "authority_project_id": authority["project_id"],
            "authority_repository": authority["repository"],
            "authority_sha256": authority["description_sha256"],
            "paths": authority["paths"],
            "adapter": {
                "schema": adapter["schema"],
                "actor": adapter["actor"],
                "contract_sha256": adapter["contract_sha256"],
                "verifier_sha256": adapter["verifier_sha256"],
            },
        },
        "original_run_id": launch["run_id"],
        "profile": launch["profile"],
        "backend": launch["backend"],
        "pool": launch["pool"],
        "host": launch["host"],
        "command_sha256": launch["command_sha256"],
    }
    if (not all(isinstance(value, str) for value in (launch["profile"], launch["backend"], launch["pool"], launch["host"]))
        or not _SHA.fullmatch(launch["command_sha256"])
        or not isinstance(authority["paths"], list) or not authority["paths"]
        or authority["paths"] != sorted(set(authority["paths"]))
        or not all(isinstance(path, str) for path in authority["paths"])
        or not _SHA.fullmatch(authority["description_sha256"])
        or not all(isinstance(value, str) for value in adapter.values())
        or not (_SHA.fullmatch(adapter["contract_sha256"]) and _SHA.fullmatch(adapter["verifier_sha256"]))):
        return None
    return _digest(projection)

def verify(registry, binding, stage, read_private):
    """Return completion only for one exact native two-phase successor."""
    try:
        launch=binding["native_launch"]; route=binding["route"]; uid=binding["issue_id"]
        original, successor=launch["run_id"],stage["run_id"]
        if (route.get("deferred_receipt_adapter") is None or launch.get("session","")!="" or not _RUN.fullmatch(original)
            or not _RUN.fullmatch(successor) or successor==original or stage.get("issue_id")!=uid): return None
        receipt_raw=read_private(registry/_issue("pre-model-unsent-",uid)); consumed_raw=read_private(registry/_issue("pre-model-unsent-consumed-",uid)); evidence=read_private(registry/_issue("pre-model-unsent-evidence-",uid,".txt"))
        receipt=_strict(receipt_raw,_RECEIPT); consumed=_strict(consumed_raw,_RECEIPT+("continuation_run_id",))
        reserve_raw=read_private(registry/_name("deferred-nonstart-run-",uid,successor)); reserve=_strict(reserve_raw,_RESERVE)
        original_raw=read_private(registry/_name("deferred-nonstart-",uid,original)); complete_raw=read_private(registry/_name("deferred-nonstart-complete-",uid,successor)); complete=_strict(complete_raw,_COMPLETE)
        if not all((receipt,consumed,reserve,complete)) or original_raw!=reserve_raw: return None
        scope=_scope(binding, launch)
        if (scope is None or receipt["issue_id"]!=uid or receipt["run_id"]!=original or receipt["command_sha256"]!=launch.get("command_sha256")
            or not all(_SHA.fullmatch(receipt[name]) for name in ("command_sha256","launcher_sha256","model_config_sha256","evidence_sha256"))
            or not _OBJECT.fullmatch(receipt["head"]) or not isinstance(receipt["reason"],str) or not receipt["reason"]
            or consumed!={**receipt,"continuation_run_id":successor} or _sha(evidence)!=receipt["evidence_sha256"]): return None
        if (reserve["version"]!=1 or reserve["issue_id"]!=uid or reserve["identifier"]!=binding.get("identifier")
            or reserve["original_run_id"]!=original or reserve["successor_run_id"]!=successor
            or reserve["receipt_sha256"]!=_sha(receipt_raw) or reserve["consumed_sha256"]!=_sha(consumed_raw)
            or reserve["evidence_sha256"]!=_sha(evidence) or reserve["launcher_sha256"]!=receipt["launcher_sha256"]
            or reserve["model_config_sha256"]!=receipt["model_config_sha256"] or reserve["head"]!=receipt["head"]
            or reserve["scope_sha256"]!=scope): return None
        journal_name="model-turn-"+_sha(uid.encode())+"-"+_sha((successor+"\x00"+"1").encode())+".json"
        journal_raw=read_private(registry/journal_name); journal=json.loads(journal_raw)
        if (type(journal) is not dict or journal.get("phase")!="finished" or journal.get("issue_id")!=uid or journal.get("run_id")!=successor or journal.get("turn")!=1 or journal.get("role")!="edit" or journal.get("stage")!="" or journal.get("role_original_run")!=successor or journal.get("role_profile")!=launch["profile"] or journal.get("session")!="" or journal.get("exit")!=0 or journal.get("launcher_sha256")!=receipt["launcher_sha256"] or journal.get("config_sha256")!=receipt["model_config_sha256"] or not _SHA.fullmatch(journal.get("stream_sha256",""))): return None
        if (complete["version"]!=1 or complete["issue_id"]!=uid or complete["original_run_id"]!=original or complete["successor_run_id"]!=successor or not _SESSION.fullmatch(complete["observed_session"]) or journal.get("observed_session")!=complete["observed_session"] or complete["terminal_journal_sha256"]!=_sha(journal_raw) or complete["reservation_sha256"]!=_sha(reserve_raw)): return None
        return complete
    except (KeyError,TypeError,ValueError,OSError,json.JSONDecodeError): return None
