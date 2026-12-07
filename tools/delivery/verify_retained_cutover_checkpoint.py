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
            _require(set(manifest) == {"version", "purpose", "captured_at", "manager",
                      "rows", "occupancy", "queued", "paused", "files"}
                and type(manifest["version"]) is int and manifest["version"] == 1
                and manifest["purpose"] == "retained-originals-checkpoint-not-install-admission"
                and manifest["manager"] == manager and manager["ActiveState"] == "active"
                and manifest["occupancy"] == manifest["queued"] == 0
                and manifest["paused"] is True, "checkpoint predecessor differs")
            rows = retained_rows(live_state)
            _require(manifest["rows"] == rows, "held row set changed")
            original = {}
            for kind, entries in rows.items():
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
    return {"checkpoint_sha256": expected_sha256, "settling": len(rows["running"]),
            "held_retries": len(rows["retrying"]), "files": len(files), "install_admission": False}
