"""Verify deferred author continuation against native's two private records."""
import hashlib
import json
import re

_RUN = re.compile(r"run-[a-f0-9]+")
_SHA = re.compile(r"[a-f0-9]{64}")
_RECORD_FIELDS = (
    "version", "issue_id", "identifier", "original_run_id", "successor_run_id",
    "session_sha256", "question_sha256", "reply_sha256", "context_sha256",
    "request_sha256", "scope_sha256",
)


def _digest(value):
    return hashlib.sha256(value).hexdigest()


def _text_sha(value):
    return _digest(value.encode())


def _native_json(value):
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    for literal, encoded in (("&", r"\u0026"), ("<", r"\u003c"), (">", r"\u003e"),
                             ("\u2028", r"\u2028"), ("\u2029", r"\u2029")):
        text = text.replace(literal, encoded)
    return text.encode()


def _scope(binding, launch):
    route = binding["route"]
    auth = binding["source_authority"]
    adapter = route["deferred_receipt_adapter"]
    return {
        "version": 1, "issue_id": binding["issue_id"], "identifier": binding["identifier"],
        "branch": binding["branch_name"], "route_key": route["key"],
        "team_id": route["team_id"], "project_id": route["project_id"],
        "repository": route["clone_url"], "base_branch": route["base_branch"],
        "authority_owner_id": auth["owner_id"], "authority_issue_id": auth["issue_id"],
        "authority_team_id": auth["team_id"], "authority_project_id": auth["project_id"],
        "authority_repository": auth["repository"], "authority_sha256": auth["description_sha256"],
        "paths": auth["paths"],
        "adapter": {name: adapter[name] for name in ("schema", "actor", "contract_sha256", "verifier_sha256")},
        "original_run_id": launch["run_id"], "original_session_sha256": _text_sha(launch["session"]),
        **{name: launch[name] for name in ("profile", "backend", "pool", "host", "command_sha256")},
    }


def author_lineage_record_matches(registry, binding, staged, read_private):
    """Validate only raw native predecessor/successor custody records."""
    try:
        launch = binding["native_launch"]
        uid, original, successor = binding["issue_id"], launch["run_id"], staged["run_id"]
        if (staged.get("issue_id") != uid
                or not _RUN.fullmatch(original) or not _RUN.fullmatch(successor)):
            return False
        if successor == original:
            return True
        if not launch["session"]:
            return False
        index = registry / ("deferred-author-run-" + _text_sha(uid + "\0" + successor) + ".json")
        raw = read_private(index)
        record = json.loads(raw)
        if (type(record) is not dict or set(record) != set(_RECORD_FIELDS)
                or type(record["version"]) is not int or record["version"] != 1
                or _native_json({name: record[name] for name in _RECORD_FIELDS}) != raw
                or (record["issue_id"], record["identifier"], record["original_run_id"], record["successor_run_id"])
                    != (uid, binding["identifier"], original, successor)
                or record["session_sha256"] != _text_sha(launch["session"])
                or record["scope_sha256"] != _digest(_native_json(_scope(binding, launch)))):
            return False
        hashes = [record[name] for name in ("question_sha256", "reply_sha256", "context_sha256")]
        if not all(isinstance(value, str) and _SHA.fullmatch(value) for value in hashes):
            return False
        request = _text_sha("\0".join((original, *hashes)))
        if record["request_sha256"] != request:
            return False
        reservation = registry / ("deferred-author-question-" + _text_sha("\0".join((uid, original, hashes[0]))) + ".json")
        return read_private(reservation) == raw
    except (KeyError, AttributeError, ValueError, TypeError, OSError):
        return False


def author_lineage_matches(registry, binding, run, staged, read_private):
    """Bind native continuation custody to the mutable publisher history."""
    try:
        launch = binding["native_launch"]
        original, successor = launch["run_id"], run["runID"]
        if (staged.get("run_id") != successor or run.get("nativeVerifiedUnsent")
                or run.get("nativeSessionMismatch")
                or not author_lineage_record_matches(registry, binding, staged, read_private)):
            return False
        if successor == original:
            return not run.get("nativeResumed")
        return (run.get("nativeResumed") is True and run.get("nativeOriginalRunID") == original
                and run.get("agentSessionID") == launch["session"]
                and run.get("nativeExitSessionID", launch["session"]) == launch["session"])
    except (KeyError, AttributeError, ValueError, TypeError, OSError):
        return False
