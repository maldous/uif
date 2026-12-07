"""Verify a retained-originals checkpoint; never grant installer admission."""
from hashlib import sha256
from io import BytesIO
import json
import re
from uuid import UUID
from zipfile import BadZipFile, ZipFile

_MAX_ARCHIVE = 8 * 1024 * 1024
_MAX_MEMBERS = 512
_MAX_MEMBER = 1024 * 1024
_SHA = re.compile(r"[0-9a-f]{64}")
_ISSUE = re.compile(r"[A-Z][A-Z0-9]+-[1-9][0-9]*")
_EFFECT = re.compile(r"[0-9a-f]{64}\.(ordinary-start|ordinary-completion-signal|codex-intent|codex-result)")
_PHASES = {"running": "settling", "retrying": "paused"}


class CheckpointMismatch(ValueError):
    """An exact retained preimage could not be established."""


def _require(valid, reason):
    if not valid:
        raise CheckpointMismatch(reason)


def _hash(raw):
    return sha256(raw).hexdigest()


def _unique_pairs(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "duplicate field")
    return result


def _json(raw):
    return json.loads(raw, object_pairs_hook=_unique_pairs)


def retained_rows(state):
    """Reduce an authenticated scheduler read to the exact held row projection."""
    _require(all(project["paused"] is True for project in state["pool"]["projects"])
        and bool(state["pool"]["projects"])
        and state["pool"]["global_running"] == 0 and state["counts"]["queued"] == 0
        and not state["queued"], "predecessor is not fenced and idle")
    keys = ("issue_identifier", "issue_id", "session_id", "state_name", "status", "attempt", "error")
    return {kind: sorted(({key: row.get(key) for key in keys} for row in state[kind]),
                         key=lambda row: row["issue_identifier"]) for kind in _PHASES}


def verify_checkpoint(raw, *, expected_sha256, manager, live_state, read_live_original):
    """Compare archive, bound incumbent, held rows and current retained bytes.

    The caller must supply its own protected expected digest and independently
    authenticated manager, scheduler and file reads. This verifier cannot
    promote the checkpoint to a quiescence receipt, install anything, or
    reconstruct the retry scheduler. Retried originals remain held.
    """
    _require(isinstance(raw, bytes) and 0 < len(raw) <= _MAX_ARCHIVE
        and isinstance(expected_sha256, str) and _SHA.fullmatch(expected_sha256)
        and _hash(raw) == expected_sha256, "checkpoint byte pin differs")
    try:
        with ZipFile(BytesIO(raw)) as z:
            info = z.infolist()
            names = [item.filename for item in info]
            _require(len(names) <= _MAX_MEMBERS and len(names) == len(set(names))
                and sum(item.file_size for item in info) <= _MAX_ARCHIVE
                and all(0 < item.file_size <= _MAX_MEMBER for item in info),
                "checkpoint archive bounds")
            manifest = _json(z.read("manifest.json"))
            base = {"version", "purpose", "captured_at", "manager",
                    "rows", "occupancy", "queued", "paused", "files"}
            lineage = {"prior_checkpoint_sha256", "historical_running"}
            version = manifest.get("version")
            _require(type(version) is int and ((version == 1 and set(manifest) == base)
                or (version == 2 and set(manifest) == base | lineage
                    and isinstance(manifest["prior_checkpoint_sha256"], str)
                    and _SHA.fullmatch(manifest["prior_checkpoint_sha256"])
                    and type(manifest["historical_running"]) is list))
                and manifest["purpose"] == "retained-originals-checkpoint-not-install-admission"
                and manifest["manager"] == manager and manager["ActiveState"] == "active"
                and manifest["occupancy"] == manifest["queued"] == 0
                and manifest["paused"] is True, "checkpoint predecessor differs")
            rows = retained_rows(live_state)
            _require(manifest["rows"] == rows, "held row set changed")
            historical = manifest.get("historical_running", [])
            source_rows = {**rows, "running": rows["running"] + historical}
            original = {}
            for kind, entries in source_rows.items():
                for row in entries:
                    key = row["issue_identifier"]
                    _require(_ISSUE.fullmatch(key) and key not in original
                        and str(UUID(row["issue_id"])) == row["issue_id"],
                        "duplicate or invalid issue scope")
                    _require((kind == "running" and row["status"] == "settling"
                             and isinstance(row["session_id"], str) and _SHA.fullmatch(row["session_id"]))
                        or (kind == "retrying" and row["error"] == "paused"
                            and type(row["attempt"]) is int and row["attempt"] > 0),
                        "row is active or unresolved outside retained scope")
                    original[key] = kind, row
            _require(bool(original), "empty retained checkpoint")
            files = manifest["files"]
            _require(type(files) is dict and set(names) == {"manifest.json"}
                | {"retained/" + path for path in files}, "checkpoint member list differs")
            coverage = {key: set() for key in original}
            for path, digest in files.items():
                key, _, suffix = path.partition("/")
                _require(key in original and isinstance(digest, str) and _SHA.fullmatch(digest),
                    "unexpected original file")
                kind, row = original[key]
                data = z.read("retained/" + path)
                if suffix == ".stokowski/settlement.json":
                    member = "settlement"
                    evidence = _json(data)
                    _require((evidence["identifier"], evidence["issue_id"]) == (key, row["issue_id"])
                        and ((kind == "running" and evidence["phase"] == "report-unknown"
                             and evidence["session_id"] == row["session_id"])
                         or (kind == "retrying" and evidence["phase"] == "complete")),
                        "settlement does not identify the held original")
                else:
                    prefix = ".git/uif-original-effects/"
                    effect = _EFFECT.fullmatch(suffix[len(prefix):]) if suffix.startswith(prefix) else None
                    _require(effect is not None and kind == "running", "unexpected operation file")
                    member = effect[1]
                _require(member not in coverage[key], "duplicate original effect")
                coverage[key].add(member)
                _require(_hash(data) == digest == _hash(read_live_original(path)), "retained bytes changed")
            for key, (kind, _) in original.items():
                needed = {"settlement"}
                if kind == "running":
                    needed |= {"ordinary-start", "ordinary-completion-signal", "codex-intent", "codex-result"}
                _require(coverage[key] == needed, "missing exact original evidence")
    except (BadZipFile, KeyError, TypeError, OSError, UnicodeError, ValueError) as exc:
        if isinstance(exc, CheckpointMismatch):
            raise
        raise CheckpointMismatch("checkpoint could not be verified") from exc
    return {"checkpoint_sha256": expected_sha256, "settling": len(source_rows["running"]),
            "held_retries": len(rows["retrying"]), "files": len(files), "install_admission": False}


def retained_installer_preflight(*, checkpoint, checkpoint_pin, live_before,
                                 manager_before, original_read, guard_pool,
                                 selection, expected_selection_pin):
    """Validate a planned-stop selection without invoking the live installer.

    Both the ordinary zero-row path and its stored witnesses remain unchanged.
    This separate path returns a preflight observation, never stop/start authority.
    The manager, Guard Pool and originals are independently observed inputs.
    """
    _require(isinstance(expected_selection_pin, str) and _SHA.fullmatch(expected_selection_pin)
             and type(selection) is bytes and _hash(selection) == expected_selection_pin,
             "retained selection pin differs")
    value = _json(selection)
    _require(type(value) is dict, "retained selection is not an object")
    common = {
        "schema", "unit", "checkpoint_sha256", "launcher_sha256", "runtime_sha256",
        "rollback_sha256", "startup_sha256", "prior_invocation", "intake_after_start",
    }
    closures = {"prior_configuration_sha256", "target_configuration_sha256"}
    recovery = closures | {"rollback_configuration_sha256"}
    paired = recovery | {"prior_selector_sha256", "target_selector_sha256",
                         "rollback_launcher_sha256", "native_read_request_sha256"}
    schema = value.get("schema")
    _require(((schema == "uif.retained-cutover-selection/1" and set(value) == common)
              or (schema == "uif.retained-cutover-selection/2" and set(value) == common | closures
                  and all(isinstance(value[k], str) and _SHA.fullmatch(value[k]) for k in closures)
                  and value["prior_configuration_sha256"] != value["target_configuration_sha256"])
              or (schema == "uif.retained-cutover-selection/3" and set(value) == common | recovery
                  and all(isinstance(value[k], str) and _SHA.fullmatch(value[k]) for k in recovery)
                  and len({value[k] for k in recovery}) == 3)
              or (schema == "uif.retained-cutover-selection/4" and set(value) == common | paired
                  and all(type(value[k]) is str and _SHA.fullmatch(value[k]) for k in paired)
                  and len({value[k] for k in recovery}) == 3
                  and value["prior_selector_sha256"] != value["target_selector_sha256"]))
        and value["unit"] == "stokowski-foo.service"
        and value["checkpoint_sha256"] == checkpoint_pin
        and value["prior_invocation"] == manager_before["InvocationID"]
        and value["intake_after_start"] == "paused"
        and all(isinstance(value[k], str) and _SHA.fullmatch(value[k]) for k in (
            "launcher_sha256", "runtime_sha256", "rollback_sha256", "startup_sha256")),
        "retained selection scope or predecessor differs")
    _require(type(guard_pool) is dict and set(guard_pool) == {"occupied", "queued"}
        and type(guard_pool["occupied"]) is int and type(guard_pool["queued"]) is int
        and guard_pool["occupied"] == guard_pool["queued"] == 0,
        "independent Guard Pool must be empty")
    result = verify_checkpoint(checkpoint, expected_sha256=checkpoint_pin,
                               manager=manager_before, live_state=live_before,
                               read_live_original=original_read)
    return {**result, "preflight": "retained_checkpoint_matches",
            "selection_sha256": expected_selection_pin}
