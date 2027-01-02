"""Owner-enabled upgrades reusing byte-identical Operations inputs only."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile

from .engine import private, require
from .ops_bundle import verify, manifest_bytes, parse_manifest
from .ops_connector import dependency_digest, verify_pin


def store(path, data):
    """Durable same-directory replacement of an owner record."""
    private(path.parent)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        with staged.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staged, path)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def stage_bundle(root, base, revision, pin):
    """Never relabel a changed payload or share writable inodes with rollback."""
    private(root)
    previous = root / base
    verify(previous, base, pin)
    files = parse_manifest((previous / "manifest.json").read_bytes(), base, pin)
    manifest = manifest_bytes(revision, files)
    expected = sha256(manifest).hexdigest()
    destination = root / revision
    if not destination.exists():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            copy = Path(tmp) / revision
            shutil.copytree(previous, copy, symlinks=True)
            store(copy / "manifest.json", manifest)
            verify(copy, revision, expected)
            for directory, _, names in os.walk(copy, topdown=False):
                for name in names:
                    with (Path(directory) / name).open("rb") as stream:
                        os.fsync(stream.fileno())
                sync(Path(directory))
            os.rename(copy, destination)
            sync(root)
    verify(destination, revision, expected)
    verify(previous, base, pin)
    return expected


def sync(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def enrollment(journal, source):
    from .service import CONFIG, read
    from .route_change import _closed

    private(CONFIG)
    approval = json.loads(read(CONFIG / "paired-release.json"))
    require(approval["enabled"] is True and approval["generation"] == journal.generation
            and approval["configuration"] == journal.key and approval["unit"] == source["uif.service"])
    _closed(CONFIG / "operations-window.json")
    _closed(CONFIG / "operations-retained.json")
    _closed(CONFIG / "paired-rollback.json")
    return approval


def check(journal, source, policy):
    """Require a working predecessor before accepting a paired deployment."""
    from .ops_applicability import verify_running
    from .service import CONFIG, read, deployment_target, service_invocation, opening_health
    from datetime import UTC, datetime

    from .route_change import _closed
    _closed(CONFIG / "paired-inverse.json")
    grant = enrollment(journal, source)
    target = deployment_target(source, policy, service_invocation())
    witness = json.loads(read(CONFIG / "operations-destination.json"))
    require(witness["target"] == target)
    opening_health(CONFIG, witness, datetime.now(UTC))
    pin = json.loads(read(CONFIG / "operations.json"))["manifest"]
    verify_running(CONFIG, target, pin)
    require(sha256(read(CONFIG / "mcp-connector.json", raw=True)).hexdigest() == grant["connector"])
    return pin


def prepare(checkout, source, revision, pin):
    from .build import git
    from .service import CONFIG
    home = Path.home()
    base = source["commit"]
    require(not git(checkout, "diff", "--name-only", base, revision, "--",
                    "web", "tools/operations", "systemd"))
    require(git(checkout, "merge-base", "refs/remotes/origin/develop", revision) == revision)
    bundle = home / ".local/lib/uif-operations"
    desired = stage_bundle(bundle, base, revision, pin)
    files = parse_manifest((bundle / revision / "manifest.json").read_bytes(), revision, desired)
    verify_pin(CONFIG / "mcp-connector.json", home / ".local/lib/uif-mcp", dependency_digest(files))
    dest = home / ".local/share/uif" / ("operations-source-" + revision)
    private(dest.parent)
    remote = git(checkout, "remote", "get-url", "--all", "origin")
    if not dest.exists():
        os.rename(checkout, dest)
        sync(dest.parent)
    private(dest)
    require(git(dest, "rev-parse", "HEAD") == revision and not git(dest, "status", "--porcelain"))
    require(git(dest, "merge-base", "refs/remotes/origin/develop", revision) == revision)
    require(git(dest, "remote", "get-url", "--all", "origin") == remote)
    return desired


def pins(config, before, after, old_pin, new_pin, checkout):
    """Restartable selection. Never overwrite a third release or change rights."""
    from .service import read

    changes = []
    for name in ("operations.json", "operations-remote.json", "sources.json"):
        path = config / name
        raw = read(path, raw=True)
        settings = json.loads(raw)
        current = settings["release"]
        require(current in (before["commit"], after["commit"]))
        if name == "operations.json":
            require(settings["manifest"] == (old_pin if current == before["commit"] else new_pin))
            settings["manifest"] = new_pin
        if name == "sources.json":
            target = settings["acceptance"]["target"]
            require(target["revision"] == current and target["artifact"] ==
                    (before if current == before["commit"] else after)["uif.pyz"])
            require(settings["git"]["checkout"] == str(checkout.parent / ("operations-source-" + current)))
            settings["git"]["checkout"] = str(checkout)
            target.update(revision=after["commit"], artifact=after["uif.pyz"])
        settings["release"] = after["commit"]
        if current != after["commit"]:
            changes.append((path, raw, encode(settings)))
    for path, raw, changed in changes:
        require(read(path, raw=True) == raw)
        store(path, changed)


def resume(journal, source):
    """The original journal owns the switch. A fresh process selects only its matching pair."""
    from .service import CONFIG
    from .rollout import verify_artifacts, release_pointer

    for op in journal.active():
        intent = op.get("rollout", {})
        if not intent.get("automatic") or intent.get("desired") != source:
            continue
        from .route_change import _closed
        enrollment(journal, source)
        _closed(CONFIG / "paired-inverse.json")
        require(op["stage"] in ("destination", "evidence", "done_write"))
        require(intent["operation"] == op["op"] == op["target"]["operation_id"]
                and intent["generation"] == journal.generation == op["owner"])
        before = intent["previous"]
        require(before["commit"] == intent["forward_from"] and op["merged"]["merge_sha"] == source["commit"]
                and source["tree"] == op["target"]["candidate_tree"] == op["merged"]["tree"])
        home = Path.home()
        core = home / ".local/lib/uif"
        for link, release, digest in (("current", source, intent["manifest"]),
                                      ("previous", before, intent["previous_manifest"])):
            require(release_pointer(core, link) == release["commit"])
            verify_artifacts(core, release)
            verify(home / ".local/lib/uif-operations" / release["commit"], release["commit"], digest)
        pins(CONFIG, before, source, intent["previous_manifest"], intent["manifest"],
             home / ".local/share/uif" / ("operations-source-" + source["commit"]))
