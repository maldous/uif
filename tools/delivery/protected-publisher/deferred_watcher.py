"""Opt-in deferred source-watch proof bridge; no route has it installed yet."""
import hashlib
import json
import os
from pathlib import Path
import stat

from deferred_receipt_dispatch import (
    DeferredReceiptDenied, _stable_descriptor, read_deferred_receipt, verify_deferred_receipt,
)
from deferred_owner_held_adapter import OWNER_HELD_SCHEMA

CONFIG_NAME = "deferred-verifiers.json"
FIELDS = {"native_root", "receipt_root", "path", "sha256", "contract_path", "contract_sha256", "actor"}
OWNER_HELD_FIELDS = FIELDS | {"owner_adapter_sha256"}
STAGE_FIELDS = {"issue_id", "identifier", "route_key", "repository", "stage", "branch", "run_id",
                "head", "base", "tree", "handoff_sha256"}


def _require(ok, message):
    if not ok:
        raise DeferredReceiptDenied(message)


def _read_private(path):
    before = path.lstat()
    _require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid()
             and stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink == 1,
             "deferred verifier enrollment custody")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(before.st_size + 1)
        after = os.fstat(stream.fileno())
    _require(os.path.samestat(before, after) and len(raw) == before.st_size,
             "deferred verifier enrollment changed")
    return raw


def _config():
    path = Path(__file__).resolve().with_name(CONFIG_NAME)
    if not path.exists():
        return {}
    raw = _read_private(path)
    value = json.loads(raw)
    _require(raw == json.dumps(value, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False).encode() + b"\n"
             and isinstance(value, dict), "deferred verifier enrollment canonical")
    for key, spec in value.items():
        fields = OWNER_HELD_FIELDS if "owner_adapter_sha256" in spec else FIELDS
        _require(isinstance(key, str) and isinstance(spec, dict) and set(spec) == fields
                 and all(isinstance(spec[field], str) and spec[field] for field in fields)
                 and all(len(spec[field]) == 64 and all(c in "0123456789abcdef" for c in spec[field])
                         for field in fields & {"sha256", "contract_sha256", "owner_adapter_sha256"}),
                 "deferred verifier enrollment schema")
    return value


def _owner_held_descriptor(config, adapter):
    """Read the immutable owner-held contract, if this is such a route.

    RouteBinding deliberately keeps its current native descriptor ABI.  The
    immutable contract already named by that descriptor is the opt-in bit.
    """
    raw = _read_private(Path(config["contract_path"]))
    _require(hashlib.sha256(raw).hexdigest() == config["contract_sha256"],
             "deferred owner-held contract differs")
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict) or value.get("schema") != OWNER_HELD_SCHEMA:
        return None
    _require(raw == json.dumps(value, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False).encode() + b"\n"
             and set(value) == {"schema", "actor", "owner_adapter_sha256"}
             and value["actor"] == adapter["actor"]
             and isinstance(value["owner_adapter_sha256"], str)
             and len(value["owner_adapter_sha256"]) == 64
             and all(c in "0123456789abcdef" for c in value["owner_adapter_sha256"])
             and ("owner_adapter_sha256" not in config
                  or value["owner_adapter_sha256"] == config["owner_adapter_sha256"]),
             "owner-held contract differs")
    return value


def owner_held_descriptor(route):
    """Recognize an enrolled owner handoff without loading owner code."""
    adapter = route.get("deferred_receipt_adapter")
    if adapter is None:
        return None
    config = _config().get(route.get("key"))
    _require(config is not None and _stable_descriptor(adapter)
             and adapter["actor"] == config["actor"]
             and adapter["contract_sha256"] == config["contract_sha256"]
             and adapter["verifier_sha256"] == config["sha256"]
             and route.get("owner_validation_root") == config["receipt_root"],
             "deferred descriptor differs")
    return _owner_held_descriptor(config, adapter)


def _prepare_owner_held(preparer, descriptor, *, binding, item, run, staged, native_root, receipt_root, expected_stage):
    """Invoke only an exact, already-enrolled project owner adapter."""
    _require(preparer is not None and getattr(preparer, "descriptor", None) == descriptor
             and callable(getattr(preparer, "prepare", None)), "owner-held preparer unavailable")
    result = preparer.prepare(binding, item, run, staged, native_root=native_root,
                              receipt_root=receipt_root, expected_stage=expected_stage)
    _require(isinstance(result, dict), "owner-held preparer result")
    return result


def deferred_watch_proof(binding, item, run, staged, *, native_root, prepare=False, owner_held_preparer=None):
    """Require retained, exact-source proof or let the watcher prepare it once."""
    route = binding["route"]
    adapter = route.get("deferred_receipt_adapter")
    if adapter is None:
        return None
    config = _config().get(route.get("key"))
    _require(config is not None, "deferred verifier is not enrolled")
    authority = binding.get("source_authority")
    issue_id = binding.get("issue_id")
    _require(_stable_descriptor(adapter) and isinstance(authority, dict)
             and authority.get("issue_id") == issue_id
             and adapter["actor"] == config["actor"]
             and adapter["contract_sha256"] == config["contract_sha256"]
             and adapter["verifier_sha256"] == config["sha256"], "deferred descriptor differs")
    _require(config["native_root"] == str(native_root)
             and config["receipt_root"] == route.get("owner_validation_root"), "deferred verifier custody differs")
    _require(item.get("ID") == issue_id and run.get("runID") == staged.get("run_id")
             and STAGE_FIELDS <= staged.keys(), "deferred watcher original differs")
    params = dict(native_root=native_root, issue_id=issue_id, receipt_root=Path(config["receipt_root"]),
                  expected_stage={field: staged[field] for field in STAGE_FIELDS})
    owner_held = _owner_held_descriptor(config, adapter)
    existing = read_deferred_receipt(**params)
    if existing is not None:
        return existing
    _require(prepare, "deferred proof unavailable")
    if owner_held is not None:
        result = _prepare_owner_held(owner_held_preparer, owner_held, binding=binding, item=item, run=run,
                                     staged=staged, native_root=native_root,
                                     receipt_root=Path(config["receipt_root"]),
                                     expected_stage=params["expected_stage"])
        retained = read_deferred_receipt(**params)
        _require(retained is not None and retained == result,
                 "owner-held preparer lacks retained proof")
        return retained
    verify_deferred_receipt(**params, verifier={key: config[key] for key in ("path", "sha256", "contract_path", "contract_sha256")})
    result = read_deferred_receipt(**params)
    _require(result is not None, "deferred verification lacks retained proof")
    return result
