"""Owner-only offline OffMenu web validation candidate.

No CLI, live enrollment or release authority. Only an authenticated publisher
may supply the fresh native projection and its private operation directory.
The distinct receipt is deliberately unusable as a historical job result.
"""
import json
import os
import stat
from pathlib import Path
import shutil
import tempfile

from offmenu_local_runner import TOOLCHAIN, check_toolchain, run_checks
from offmenu_local_source import export_source, policy_objects
from offmenu_validation import (
    COMMANDS, MAX, _record, fingerprint, hexsha, request_for, require,
)

ACTOR = "foo-local/offmenu-web"
ROUTE = "foo-local"


def _synthetic_web_paths(paths):
    return (isinstance(paths, list) and bool(paths) and paths == sorted(set(paths))
            and all(isinstance(path, str) and path.startswith("tests/web/")
                    and not any(part in ("", ".", "..", ".git")
                                for part in path.split("/"))
                    for path in paths))


def _retained(path):
    """Bind the read to the same private file and exact canonical wire bytes."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid()
                and before.st_nlink == 1 and not before.st_mode & 0o077
                and 0 < before.st_size <= MAX, "private local receipt")
        raw = stream.read(MAX + 1)
        after = path.lstat()
        require(os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns
                and len(raw) == before.st_size, "local receipt changed")
    value = json.loads(raw)
    require(raw == json.dumps(value, sort_keys=True, separators=(",", ":"),
                              allow_nan=False).encode() + b"\n", "canonical local receipt")
    return value


def _verify_result(result, outputs, paths):
    require(set(outputs) == set(paths) and
            all(hexsha(v, 64) for v in outputs.values()), "output scope")
    require(set(result) == {"checks", "versions", "environment_sha256", "dependencies_sha256"}
            and all(hexsha(result[k], 64) for k in
                    ("environment_sha256", "dependencies_sha256")), "environment")
    require(result["versions"] == TOOLCHAIN, "toolchain binding")
    checks = result["checks"]
    require(type(checks) is list and len(checks) == len(COMMANDS), "check count")
    for index, (step, cmd) in enumerate(zip(checks, COMMANDS)):
        require(step["id"] == f"source-{index}" and step["argv"] == cmd
                and step["required"] is True and step["skipped"] is False
                and type(step["exit_code"]) is int and step["exit_code"] == 0
                and step["status"] == "succeeded" and hexsha(step["log_sha256"], 64),
                "fixed validation checks")


def validate(stage, *, repo, cache, root, tools, policy_sha256, capacity_policy_sha256,
             implementation_actors):
    """Run once. Any interrupted or prior operation requires reconciliation."""
    require(os.geteuid() != 0, "unprivileged executor required")
    require(isinstance(stage.get("owner_source_projection"), dict), "missing projection")
    request = request_for(stage)
    require("authority" in request, "current owner projection required")
    require(_synthetic_web_paths(request["identity"].get("paths")),
            "synthetic web paths only")
    require(isinstance(implementation_actors, (list, tuple, set)) and
            implementation_actors and all(isinstance(a, str) and a.strip()
            and a != ACTOR for a in implementation_actors), "independent validator")
    require(all(hexsha(v, 64) for v in (policy_sha256, capacity_policy_sha256)),
            "policy binding")
    root, repo, cache = map(Path, (root, repo, cache))
    for directory in (root, repo, cache):
        require(directory.is_dir() and directory.resolve() == directory
                and directory.stat().st_uid == os.geteuid(), "canonical owner directory")
    require(not root.stat().st_mode & 0o077, "private owner root")
    require(root != cache and cache not in root.parents and
            repo != root and repo not in root.parents, "scratch overlap")
    key = request["operation_key"]
    identity = request["identity"]
    prefix = f"offmenu-validation-{key}"
    reservation = root / (prefix + ".json")
    receipt = root / (prefix + ".foo-local.receipt.json")
    require(not any(root.glob(prefix + "*")), "prior validation requires reconciliation")
    snapshot = {k: stage[k] for k in ("base", "head", "tree", "paths")}
    require(tuple(map(fingerprint, policy_objects(repo, snapshot))) ==
            (policy_sha256, capacity_policy_sha256), "canonical base policies differ")
    check_toolchain(root, tools)
    intent = dict(version="offmenu-local-request/v1", route=ROUTE,
                  executor_actor=ACTOR, operation_key=key, identity=identity,
                  authority_sha256=fingerprint(request["authority"]),
                  policy_sha256=policy_sha256, capacity_policy_sha256=capacity_policy_sha256,
                  implementation_actors=sorted(implementation_actors))
    # Same exclusive reservation name as the incumbent transport. An old
    # publisher will reject this version before contacting a remote service.
    try:
        _record(reservation, intent)
    except FileExistsError as exc:
        raise ValueError("validation already reserved") from exc
    with tempfile.TemporaryDirectory(prefix="web-check-", dir=root) as directory:
        work = Path(directory)
        source = work / "source"
        outputs = export_source(repo, source, snapshot)
        require(set(outputs) == set(stage["paths"]) and all(hexsha(v, 64) for v in outputs.values()),
                "preflight output scope")
        local_cache = work / "cache"
        local_cache.mkdir(mode=0o700)
        require(not (cache / "_cacache").is_symlink(), "cache identity")
        if (cache / "_cacache").is_dir():
            shutil.copytree(cache / "_cacache", local_cache / "_cacache", symlinks=True)
        scratch = work / "scratch"
        scratch.mkdir(mode=0o700)
        result = run_checks(source, local_cache, scratch, tools=tools)
        _verify_result(result, outputs, stage["paths"])
        require(export_source(repo, work / "after", snapshot) == outputs,
                "source changed during validation")
    require(not os.path.lexists(work) and _retained(reservation) == intent,
            "cleanup or reservation mismatch")
    evidence = dict(version="offmenu-local-validation/v1", route=ROUTE,
                    executor_actor=ACTOR, operation_key=key, identity=identity,
                    request_sha256=fingerprint(intent), outputs=outputs,
                    policy_sha256=policy_sha256, capacity_policy_sha256=capacity_policy_sha256,
                    source_clone_after_clean=True, child_tree_gone=True,
                    status="succeeded", independent=True, reconcile_required=False,
                    **result)
    _record(receipt, evidence)
    require(_retained(receipt) == evidence, "validation receipt readback")
    _record(root / (prefix + ".foo-local.complete.json"),
            dict(request_sha256=fingerprint(intent), receipt_sha256=fingerprint(evidence)))
    return observe(stage, root=root, policy_sha256=policy_sha256,
                   capacity_policy_sha256=capacity_policy_sha256,
                   implementation_actors=implementation_actors)


def _observed_triple(stage, *, root, policy_sha256, capacity_policy_sha256, implementation_actors):
    """Read one retained request, receipt and completion without a retry."""
    root = Path(root)
    require(root.resolve() == root and root.is_dir()
            and root.stat().st_uid == os.geteuid()
            and not root.stat().st_mode & 0o077, "private owner root")
    require(isinstance(stage.get("owner_source_projection"), dict), "missing projection")
    request = request_for(stage)
    require("authority" in request and implementation_actors
            and ACTOR not in implementation_actors, "source and actor binding")
    key = request["operation_key"]
    prefix = f"offmenu-validation-{key}"
    intent = _retained(root / (prefix + ".json"))
    require(intent == dict(version="offmenu-local-request/v1", route=ROUTE,
            executor_actor=ACTOR, operation_key=key, identity=request["identity"],
            authority_sha256=fingerprint(request["authority"]),
            policy_sha256=policy_sha256, capacity_policy_sha256=capacity_policy_sha256,
            implementation_actors=sorted(implementation_actors)), "original local intent")
    record = _retained(root / (prefix + ".foo-local.receipt.json"))
    completion = _retained(root / (prefix + ".foo-local.complete.json"))
    require(completion == dict(request_sha256=fingerprint(intent),
                               receipt_sha256=fingerprint(record)), "terminal binding")
    require(set(record) == {"version", "route", "executor_actor", "operation_key", "identity",
                            "request_sha256", "outputs", "policy_sha256", "capacity_policy_sha256",
                            "source_clone_after_clean", "child_tree_gone", "status", "independent",
                            "reconcile_required", "checks", "versions", "environment_sha256",
                            "dependencies_sha256"}, "local receipt schema")
    require(record["version"] == "offmenu-local-validation/v1"
            and record["request_sha256"] == fingerprint(intent)
            and record["route"] == ROUTE and record["executor_actor"] == ACTOR
            and record["identity"] == request["identity"] and record["operation_key"] == key
            and record["policy_sha256"] == policy_sha256
            and record["capacity_policy_sha256"] == capacity_policy_sha256
            and record["source_clone_after_clean"] is True and record["child_tree_gone"] is True
            and record["independent"] is True and record["reconcile_required"] is False
            and record["status"] == "succeeded" and "windmill_job_id" not in record,
            "original local receipt")
    _verify_result({k: record[k] for k in ("checks", "versions", "environment_sha256", "dependencies_sha256")},
                   record["outputs"], stage["paths"])
    return intent, record, completion


def observe(stage, *, root, policy_sha256, capacity_policy_sha256, implementation_actors):
    """Read an existing local result without executing any source or retry."""
    return _observed_triple(
        stage, root=root, policy_sha256=policy_sha256,
        capacity_policy_sha256=capacity_policy_sha256,
        implementation_actors=implementation_actors,
    )[1]


def controller_input(stage, *, root, policy_sha256, capacity_policy_sha256, implementation_actors):
    """Return the exact raw-verified triple required by the adopted reader.

    This is only an offline projection.  It neither observes a remote system
    nor grants any installation, dispatch, merge, or release authority.
    """
    request, receipt, complete = _observed_triple(
        stage, root=root, policy_sha256=policy_sha256,
        capacity_policy_sha256=capacity_policy_sha256,
        implementation_actors=implementation_actors,
    )
    return {
        "validation": receipt,
        "validation_request": request,
        "validation_complete": complete,
    }
