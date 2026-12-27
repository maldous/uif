"""Default-deny dispatcher for native deferred validation capsules.

It may run a pinned verifier only after independently binding an immutable
native marker to one current stage and one protected bare readback.  Its
return value is always a held observation: it has no publication capability.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
from typing import Any, Mapping

from deferred_author_lineage import author_lineage_record_matches
from deferred_verified_nonstart import verify as verified_nonstart


class DeferredReceiptDenied(ValueError):
    """A capsule did not prove that an offline verifier is safe to invoke."""


def _deny(message: str) -> None:
    raise DeferredReceiptDenied(message)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _compact(value: Any) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise DeferredReceiptDenied("non-canonical value") from exc


def _canonical(value: Any) -> bytes:
    """Native marker storage is one canonical compact object plus newline."""
    return _compact(value) + b"\n"


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            _deny("duplicate JSON key")
        value[key] = item
    return value


def _canonical_json(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw, object_pairs_hook=_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, DeferredReceiptDenied) as exc:
        raise DeferredReceiptDenied("invalid JSON") from exc
    if not isinstance(value, dict) or _canonical(value) != raw:
        _deny("non-canonical JSON bytes")
    return value


def _hex(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _ascii(value: object) -> bool:
    """v1 deliberately declines strings whose Go JSON escaping is ambiguous."""
    if isinstance(value, str):
        return value.isascii()
    if isinstance(value, list):
        return all(_ascii(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and key.isascii() and _ascii(item)
                   for key, item in value.items())
    return value is None or isinstance(value, (bool, int, float))


def _ordinary_paths(value: object) -> bool:
    return (isinstance(value, list) and 0 < len(value) <= 128
            and all(isinstance(path, str) and path and len(path) <= 512 and not path.startswith("/")
                    and all(32 <= ord(character) < 127 for character in path)
                    and all(piece not in ("", ".", "..", ".git") for piece in path.split("/"))
                    for path in value)
            and value == sorted(set(value)))


def _private_raw(root: Path, name: str) -> bytes:
    if not isinstance(name, str) or "/" in name or name in ("", ".", ".."):
        _deny("unsafe private filename")
    path = root / name
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise DeferredReceiptDenied("private material unavailable") from exc
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
                or before.st_nlink != 1 or before.st_mode & 0o077
                or not 0 < before.st_size <= 1_000_000):
            _deny("unsafe private material")
        raw = stream.read(before.st_size + 1)
        after = path.lstat()
    if not os.path.samestat(before, after) or len(raw) != before.st_size:
        _deny("private material changed")
    return raw


def _identity(marker: Mapping[str, Any]) -> dict[str, Any]:
    """The native v1 operation projection, excluding its digest and key."""
    return {
        "version": marker["version"],
        "identity_sha256": marker["identity_sha256"],
        "authority_sha256": marker["authority_sha256"],
        "binding_sha256": marker["binding_sha256"],
        "stage_sha256": marker["stage_sha256"],
        "adapter": marker["adapter"],
        "paths": marker["paths"],
    }


def _stage_json(raw: bytes) -> dict[str, Any]:
    """Parse raw Go ``json.Marshal(StageIntent)`` bytes without normalizing them."""
    try:
        value = json.loads(raw, object_pairs_hook=_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, DeferredReceiptDenied) as exc:
        raise DeferredReceiptDenied("invalid native stage JSON") from exc
    required = {"issue_id", "identifier", "route_key", "repository", "stage", "branch", "run_id", "head", "base", "tree", "handoff_sha256"}
    if not isinstance(value, dict) or set(value) != required or not _ascii(value):
        _deny("native stage schema")
    return value


def _stable_descriptor(value):
    return (isinstance(value, dict) and set(value) == {"schema", "actor", "contract_sha256", "verifier_sha256"}
            and value["schema"] == "receipt/deferred-v2"
            and isinstance(value["actor"], str) and re.fullmatch(r"[a-z][a-z0-9]*(?:[-./][a-z0-9]+)*", value["actor"])
            and _hex(value["contract_sha256"]) and _hex(value["verifier_sha256"]))


def _validate_marker(marker: Mapping[str, Any], *, binding_projection: Mapping[str, Any],
                     stage_raw: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    expected = {"version", "operation_key", "identity", "identity_sha256", "authority_sha256",
                "binding_sha256", "stage_sha256", "adapter", "paths"}
    if set(marker) != expected or marker["version"] != 2 or not _hex(marker["operation_key"]):
        _deny("deferred marker schema")
    if not _ascii(marker):
        _deny("non-ASCII v1 marker")
    binding_sha256 = _sha(_compact(binding_projection))
    if marker["binding_sha256"] != binding_sha256 or marker["stage_sha256"] != _sha(stage_raw):
        _deny("marker binding or stage digest")
    if not _ordinary_paths(marker["paths"]) or not _hex(marker["authority_sha256"]):
        _deny("marker authority or paths")
    adapter = marker["adapter"]
    if not _stable_descriptor(adapter):
        _deny("adapter contract")
    identity = marker["identity"]
    if (not isinstance(identity, dict)
            or set(identity) != {"issue_id", "run_id", "repository", "branch", "base", "head", "tree", "paths"}
            or not all(isinstance(identity[key], str) and identity[key] for key in
                       ("issue_id", "run_id", "repository", "branch", "base", "head", "tree"))
            or identity["paths"] != marker["paths"]
            or _sha(_compact(identity)) != marker["identity_sha256"]):
        _deny("identity digest")
    if _sha(_compact(_identity(marker))) != marker["operation_key"]:
        _deny("operation key")
    stage = _stage_json(stage_raw)
    if any(stage.get(key) != identity[key] for key in ("issue_id", "repository", "branch", "run_id", "head", "base", "tree")):
        _deny("stage differs from marker identity")
    # Scope and authority live in the authenticated stable binding projection,
    # never in mutable StageIntent bytes.
    if (binding_projection.get("authority_sha256") != marker["authority_sha256"]
            or binding_projection.get("adapter") != adapter or binding_projection.get("paths") != marker["paths"]):
        _deny("binding projection scope differs")
    return identity, stage


def _route_projection(route_raw: bytes, issue_id: str, stage: Mapping[str, Any],
                      *, registry: Path) -> tuple[dict[str, Any], Path]:
    """Project an actual private Go RouteBinding record without inventing custody."""
    try:
        route = json.loads(route_raw, object_pairs_hook=_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, DeferredReceiptDenied) as exc:
        raise DeferredReceiptDenied("invalid native route record") from exc
    if not isinstance(route, dict) or not _ascii(route):
        _deny("native route record schema")
    project, authority, launch = route.get("route"), route.get("source_authority"), route.get("native_launch")
    if (not isinstance(project, dict) or not isinstance(authority, dict) or not isinstance(launch, dict)
            or route.get("issue_id") != issue_id or route.get("identifier") != stage["identifier"]
            or route.get("branch_name") != stage["branch"]
            or project.get("key") != stage["route_key"] or project.get("clone_url") != stage["repository"]
            or project.get("staging_url") != stage["stage"]):
        _deny("native route superseded or differs")
    # Raw native route/stage records may represent a durable resumed author.
    # Validate its two exact native custody records here, before marker or
    # verifier admission; publisher history/session checks remain with the
    # publisher's separate author-lineage guard.
    def read_lineage(path: Path) -> bytes:
        if path.parent != registry:
            _deny("native lineage path differs")
        return _private_raw(registry, path.name)
    nonstart = verified_nonstart(registry, route, dict(stage), read_lineage)
    if not author_lineage_record_matches(registry, route, dict(stage), read_lineage) and nonstart is None:
        _deny("native deferred author lineage differs")
    adapter = project.get("deferred_receipt_adapter")
    if (not _stable_descriptor(adapter)
            or not _hex(authority.get("description_sha256")) or not _ordinary_paths(authority.get("paths"))
            or authority.get("issue_id") != issue_id or authority.get("owner_id") != project.get("source_owner_id")
            or authority.get("team_id") != project.get("team_id") or authority.get("project_id") != project.get("project_id")
            or authority.get("repository") != project.get("clone_url")
            or authority.get("public") is not True or authority.get("ordinary_source") is not True
            or authority.get("evidence_only") or authority.get("roots")
            or project.get("exact_source_paths") is not True):
        _deny("native route authority differs")
    allowed = project.get("source_paths", [])
    roots = project.get("source_roots", [])
    if (not isinstance(allowed, list) or not isinstance(roots, list)
            or (allowed and not _ordinary_paths(allowed)) or (roots and not _ordinary_paths(roots))
            or not all(path in allowed or any(path.startswith(root + "/") for root in roots)
                       for path in authority["paths"])):
        _deny("native route does not authorize these exact source paths")
    projection = {
        "version": 2, "issue_id": issue_id, "identifier": route["identifier"],
        "branch": route["branch_name"], "route_key": project["key"],
        "team_id": project["team_id"], "project_id": project["project_id"],
        "repository": project["clone_url"], "base_branch": project["base_branch"],
        "source_owner_id": project["source_owner_id"], "authority_owner_id": authority["owner_id"],
        "authority_issue_id": authority["issue_id"], "authority_team_id": authority["team_id"],
        "authority_project_id": authority["project_id"], "authority_repository": authority["repository"],
        "authority_sha256": authority["description_sha256"], "paths": authority["paths"], "adapter": adapter,
    }
    bare = Path(project["staging_url"])
    try:
        info = bare.lstat()
    except OSError as exc:
        raise DeferredReceiptDenied("protected bare unavailable") from exc
    if (not bare.is_absolute() or bare.resolve() != bare or not bare.is_dir()
            or info.st_uid != os.geteuid() or info.st_mode & 0o077):
        _deny("unsafe protected bare")
    return projection, bare


def _named(issue_id: str, kind: str) -> str:
    if not isinstance(issue_id, str) or not issue_id:
        _deny("native issue identity")
    return f"{kind}-{_sha(issue_id.encode('ascii'))}.json"


def _marker_for_stage(root: Path, stage, stage_raw: bytes, binding):
    """Read the single deterministic operation marker, never search for substitutes."""
    paths = binding["paths"]
    identity = {k: stage[k] for k in ("issue_id", "repository", "branch", "run_id", "head", "base", "tree")}
    identity["paths"] = paths
    operation = _sha(_compact({"version": 2, "identity_sha256": _sha(_compact(identity)),
                               "authority_sha256": binding["authority_sha256"], "binding_sha256": _sha(_compact(binding)),
                               "stage_sha256": _sha(stage_raw), "adapter": binding["adapter"], "paths": paths}))
    raw = _private_raw(root, f"deferred-receipt-{operation}.json")
    marker = _canonical_json(raw)
    if marker.get("operation_key") != operation:
        _deny("deferred operation marker differs")
    return raw, marker


def _git_bytes(bare: Path, *args: str) -> bytes:
    try:
        complete = subprocess.run(
            ["/usr/bin/git", "--no-replace-objects", "--literal-pathspecs", f"--git-dir={bare}",
             "-c", "core.hooksPath=/dev/null", *args],
            cwd="/", env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent",
                          "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ALLOW_PROTOCOL": "file"},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=False, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DeferredReceiptDenied("protected bare read failed") from exc
    if complete.returncode != 0:
        _deny("protected bare read refused")
    return complete.stdout


def _git(bare: Path, *args: str) -> str:
    return _git_bytes(bare, *args).decode("ascii").strip()


def _read_scoped_blobs(bare: Path, head: str, paths: list[str]) -> dict[str, bytes]:
    """Supply only authorized regular blobs. No worktree or repository is mounted."""
    result = {}
    remaining = 8 * 1024 * 1024
    for path in paths:
        record = _git_bytes(bare, "ls-tree", "-z", head, "--", path)
        meta, separator, name = record.partition(b"\t")
        parts = meta.split(b" ")
        if (separator != b"\t" or name != path.encode("ascii") + b"\0"
                or len(parts) != 3 or parts[:2] != [b"100644", b"blob"]):
            _deny("deferred source blob scope differs")
        obj = parts[-1].decode("ascii")
        size = _git(bare, "cat-file", "-s", obj)
        if not size.isdecimal() or int(size) > min(remaining, 2 * 1024 * 1024):
            _deny("deferred source blob exceeds bounds")
        raw = _git_bytes(bare, "cat-file", "blob", obj)
        if len(raw) != int(size):
            _deny("deferred source blob size differs")
        result[path] = raw
        remaining -= len(raw)
    return result


def _direct_bare_readback(bare: Path, identity: Mapping[str, Any]) -> dict[str, str]:
    branch = identity["branch"]
    if any(part in ("", ".", "..") for part in branch.split("/")):
        _deny("unsafe branch")
    head = _git(bare, "rev-parse", f"refs/heads/{branch}^{{commit}}")
    tree = _git(bare, "rev-parse", f"{head}^{{tree}}")
    if head != identity["head"] or tree != identity["tree"]:
        _deny("bare branch or tree differs")
    try:
        ancestor = subprocess.run(
            ["/usr/bin/git", "--no-replace-objects", f"--git-dir={bare}", "merge-base", "--is-ancestor", identity["base"], head],
            cwd="/", env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent",
                          "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ALLOW_PROTOCOL": "file"},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=False, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DeferredReceiptDenied("protected bare ancestry failed") from exc
    if ancestor.returncode != 0:
        _deny("bare base is not ancestor")
    parents = _git(bare, "rev-list", "--parents", "-n", "1", head).split()
    if parents != [head, identity["base"]]:
        _deny("bare staged commit is not exact one-parent base")
    return {"branch": branch, "base": identity["base"], "head": head, "tree": tree}


def _installed_verifier(spec: Mapping[str, Any], contract_sha256: str) -> tuple[Path, bytes]:
    expected = {"path", "sha256", "contract_path", "contract_sha256"}
    if (not isinstance(spec, Mapping) or set(spec) != expected or not _hex(spec.get("sha256"))
            or spec.get("contract_sha256") != contract_sha256):
        _deny("installed verifier specification")
    path = Path(spec["path"])
    contract = Path(spec["contract_path"])
    try:
        before = path.lstat()
        raw = path.read_bytes()
        after = path.lstat()
        contract_before = contract.lstat()
        contract_raw = contract.read_bytes()
        contract_after = contract.lstat()
    except (OSError, TypeError) as exc:
        raise DeferredReceiptDenied("installed verifier unavailable") from exc
    if (not path.is_absolute() or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
            or before.st_mode & 0o022 or not os.path.samestat(before, after)
            or _sha(raw) != spec["sha256"] or not contract.is_absolute()
            or not stat.S_ISREG(contract_before.st_mode) or contract_before.st_nlink != 1
            or contract_before.st_mode & 0o022 or not os.path.samestat(contract_before, contract_after)
            or _sha(contract_raw) != contract_sha256):
        _deny("installed verifier changed")
    return path, raw


def _run_offline(verifier: Path, capsule: bytes) -> bytes:
    """Run the installed verifier with an empty environment and no network."""
    completed = subprocess.run(
        ["/usr/bin/bwrap", "--unshare-all", "--cap-drop", "ALL", "--die-with-parent", "--new-session", "--clearenv",
         "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
         "--dir", str(verifier.parent),
         "--ro-bind", str(verifier), str(verifier), str(verifier), "--deferred-capsule"],
        input=capsule, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        env={}, timeout=60,
    )
    if completed.returncode != 0 or len(completed.stdout) > 1_000_000:
        _deny("offline verifier failed")
    return completed.stdout


def _immutable_verifier(raw: bytes) -> tuple[Path, Path]:
    """Materialize verified bytes once; never execute a pathname re-open."""
    directory = Path(tempfile.mkdtemp(prefix="uif-deferred-verifier-"))
    path = directory / "verifier"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o500)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077 or _sha(path.read_bytes()) != _sha(raw):
            _deny("immutable verifier materialization")
        return directory, path
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise


def _record_exclusive(root: Path, name: str, value: Mapping[str, Any]) -> Path:
    if (not root.is_absolute() or root.resolve() != root or not root.is_dir()
            or root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o077):
        _deny("private deferred receipt root")
    raw = _canonical(dict(value))
    path = root / name
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except FileExistsError as exc:
        raise DeferredReceiptDenied("deferred receipt already retained") from exc
    except OSError as exc:
        raise DeferredReceiptDenied("deferred receipt reservation failed") from exc
    if _private_raw(root, name) != raw:
        _deny("deferred receipt readback")
    return path


def _emit_trio(root: Path, marker_raw: bytes, marker: Mapping[str, Any], result: Mapping[str, Any]) -> dict[str, str]:
    """Retain the native deferred v1 wire triple; never an effect receipt."""
    if (set(result) != {"operation_key", "status", "outputs"}
            or result.get("operation_key") != marker["operation_key"] or result.get("status") != "succeeded"
            or not isinstance(result.get("outputs"), dict) or set(result["outputs"]) != set(marker["paths"])
            or not all(_hex(digest) for digest in result["outputs"].values())):
        _deny("verifier deferred result")
    request = {"version": "deferred-receipt/v2", "operation_sha256": marker["operation_key"],
               "intent_sha256": _sha(marker_raw), "schema": marker["adapter"]["schema"],
               "actor": marker["adapter"]["actor"], "contract_sha256": marker["adapter"]["contract_sha256"],
               "verifier_sha256": marker["adapter"]["verifier_sha256"]}
    request_sha256 = _sha(_compact(request))
    receipt = {**request, "request_sha256": request_sha256, "status": "succeeded", "outputs": result["outputs"]}
    receipt_sha256 = _sha(_compact(receipt))
    complete = {"request_sha256": request_sha256, "receipt_sha256": receipt_sha256}
    prefix = "deferred-receipt-" + marker["operation_key"]
    names = {"request": prefix + ".request.json", "receipt": prefix + ".receipt.json", "complete": prefix + ".complete.json"}
    if any(os.path.lexists(root / name) for name in names.values()):
        _deny("deferred receipt prior reservation")
    return {kind: str(_record_exclusive(root, name, value)) for kind, name, value in
            (("request", names["request"], request), ("receipt", names["receipt"], receipt), ("complete", names["complete"], complete))}


def _private_root(root: Path) -> Path:
    if (not root.is_absolute() or root.resolve() != root or not root.is_dir()
            or root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o077):
        _deny("private deferred root unavailable")
    return root


def _trio_names(marker):
    prefix = "deferred-receipt-" + marker["operation_key"]
    return tuple(prefix + f".{kind}.json" for kind in ("request", "receipt", "complete"))


def _reservation_absent(root: Path, marker: Mapping[str, Any]) -> None:
    """Refuse replay before spawning a verifier, including partial trios."""
    if any(os.path.lexists(root / name) for name in _trio_names(marker)):
        _deny("deferred receipt prior reservation")


@dataclass(frozen=True)
class _StageSnapshot:
    stage: dict[str, Any]
    stage_raw: bytes
    marker: dict[str, Any]
    marker_raw: bytes
    route_raw: bytes
    bare: Path
    bare_readback: dict[str, str]


def _read_current_stage(root: Path, issue_id: str) -> _StageSnapshot:
    stage_name = _named(issue_id, "stage")
    stage_raw = _private_raw(root, stage_name)
    stage = _stage_json(stage_raw)
    if stage["issue_id"] != issue_id:
        _deny("stage issue differs")
    route_raw = _private_raw(root, _named(issue_id, "route"))
    binding_projection, bare = _route_projection(route_raw, issue_id, stage, registry=root)
    if not _ascii(binding_projection):
        _deny("non-canonical binding projection")
    marker_raw, marker = _marker_for_stage(root, stage, stage_raw, binding_projection)
    identity, stage = _validate_marker(marker, binding_projection=binding_projection, stage_raw=stage_raw)
    bare_readback = _direct_bare_readback(bare, identity)
    return _StageSnapshot(stage, stage_raw, marker, marker_raw, route_raw, bare, bare_readback)


def read_deferred_receipt(*, native_root: Path, issue_id: str, receipt_root: Path, expected_stage):
    """Return a complete retained proof or None if no reservation exists."""
    root = _private_root(Path(native_root))
    receipts = _private_root(Path(receipt_root))
    capture = _read_current_stage(root, issue_id)
    marker = capture.marker
    if capture.stage != expected_stage:
        _deny("deferred proof stage differs")
    names = _trio_names(marker)
    if not any(os.path.lexists(receipts / name) for name in names):
        return None
    request, receipt, completion = (_canonical_json(_private_raw(receipts, name)) for name in names)
    expected = {"version": "deferred-receipt/v2", "operation_sha256": marker["operation_key"],
                "intent_sha256": _sha(capture.marker_raw), "schema": marker["adapter"]["schema"],
                "actor": marker["adapter"]["actor"], "contract_sha256": marker["adapter"]["contract_sha256"],
               "verifier_sha256": marker["adapter"]["verifier_sha256"]}
    outputs = receipt.get("outputs")
    request_sha = _sha(_compact(expected))
    if (request != expected or receipt != dict(expected, request_sha256=request_sha, status="succeeded", outputs=outputs)
            or outputs != {path: _sha(raw) for path, raw in _read_scoped_blobs(capture.bare, capture.stage["head"], marker["paths"]).items()}
            or completion != {"request_sha256": request_sha, "receipt_sha256": _sha(_compact(receipt))}):
        _deny("retained deferred receipt differs")
    if capture != _read_current_stage(root, issue_id):
        _deny("native receipt custody changed")
    return {"status": "held", "effect_authorized": False, "dispatch": False,
            "operation_key": marker["operation_key"], "retained": True}


@contextmanager
def _operation_lock(receipts: Path, operation: str):
    lock = receipts / ("deferred-receipt-" + operation + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | os.O_RDWR, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
            _deny("deferred operation lock custody differs")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise DeferredReceiptDenied("deferred operation verification already running") from exc
        yield
    finally:
        os.close(fd)


def verify_deferred_receipt(*, native_root: Path, issue_id: str,
                            verifier: Mapping[str, Any], receipt_root: Path,
                            expected_stage=None) -> dict[str, Any]:
    """Validate a native capsule and retain non-authorizing offline evidence."""
    root = _private_root(Path(native_root))
    receipts = _private_root(Path(receipt_root))
    capture = _read_current_stage(root, issue_id)
    marker = capture.marker
    if expected_stage is not None and capture.stage != expected_stage:
        _deny("deferred verifier stage differs")
    with _operation_lock(receipts, marker["operation_key"]):
        if capture != _read_current_stage(root, issue_id):
            _deny("native receipt custody changed")
        return _verify_deferred_capture(root, issue_id, verifier, receipts, capture)


def _verify_deferred_capture(root, issue_id, verifier, receipts, capture):
    marker = capture.marker
    _reservation_absent(receipts, marker)
    if verifier.get("sha256") != marker["adapter"]["verifier_sha256"]:
        _deny("deferred verifier implementation differs from immutable enrollment")
    _, verifier_raw = _installed_verifier(verifier, marker["adapter"]["contract_sha256"])
    sources = _read_scoped_blobs(capture.bare, capture.stage["head"], marker["paths"])
    output_digests = {path: _sha(raw) for path, raw in sources.items()}
    capsule = _canonical({"marker": marker, "marker_sha256": _sha(capture.marker_raw),
                          "stage": capture.stage, "stage_sha256": _sha(capture.stage_raw),
                          "binding_sha256": marker["binding_sha256"], "bare": capture.bare_readback,
                          "source_blobs_base64": {path: base64.b64encode(raw).decode("ascii")
                                                  for path, raw in sources.items()}})
    verifier_dir, verifier_path = _immutable_verifier(verifier_raw)
    try:
        result_raw = _run_offline(verifier_path, capsule)
    finally:
        shutil.rmtree(verifier_dir, ignore_errors=True)
    # A deferred reader is race-sensitive: re-read the private binding/stage
    # and bare ref after the verifier before retaining even held evidence.
    if capture != _read_current_stage(root, issue_id):
        _deny("native receipt custody changed")
    result = _canonical_json(result_raw)
    if result.get("outputs") != output_digests:
        _deny("verifier outputs differ from exact stage")
    # A verifier can only supply evidence.  It cannot confer an effect or dispatch.
    trio = _emit_trio(receipts, capture.marker_raw, marker, result)
    return {"status": "held", "effect_authorized": False, "dispatch": False,
            "operation_key": marker["operation_key"], "verifier_result_sha256": _sha(result_raw),
            "trio": trio, "reason": "offline evidence requires separate protected effect review"}
