"""Export an exact, clean OffMenu web candidate without checkout metadata."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

_TEST = "node --test tests/web/*.test.mjs"
_OBJECT = re.compile(r"[0-9a-f]{40}")


def _hold(message):
    raise ValueError("OffMenu local source export held: " + message)


def _git(repo, *args):
    env = dict(PATH="/usr/bin:/bin", LANG="C.UTF-8", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL="/dev/null", GIT_OPTIONAL_LOCKS="0",
               GIT_NO_REPLACE_OBJECTS="1", GIT_ALLOW_PROTOCOL="file")
    return subprocess.check_output(
        ["/usr/bin/git", "--no-replace-objects", "-C", str(repo),
         "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args],
        env=env, timeout=20,
    )


def _safe(name):
    return (isinstance(name, str) and bool(name) and "\\" not in name
            and "\0" not in name and all(
                part not in ("", ".", "..", ".git") for part in name.split("/")))


def _stage(stage):
    if (type(stage) is not dict or set(stage) != {"head", "tree", "base", "paths"}
            or not all(isinstance(stage[k], str) and _OBJECT.fullmatch(stage[k])
                       for k in ("head", "tree", "base"))):
        _hold("unsafe stage metadata")
    paths = stage["paths"]
    if (type(paths) is not list or not paths or not all(map(_safe, paths))
            or paths != sorted(set(paths))):
        _hold("unsafe exact source paths")
    return paths


def _tree(repo, rev):
    entries = {}
    for row in _git(repo, "ls-tree", "-r", "-z", "--full-tree", rev).split(b"\0"):
        if not row:
            continue
        try:
            meta, name = row.split(b"\t", 1)
            mode, kind, oid = meta.decode("ascii").split()
            name = name.decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            _hold("unsafe tracked tree metadata")
        if (not _safe(name) or kind != "blob" or name in entries
                or mode not in ("100644", "100755") or not _OBJECT.fullmatch(oid)):
            _hold("non-regular tracked source")
        entries[name] = (mode, oid)
    return entries


def _clean(repo, stage):
    revision = _git(repo, "log", "-1", "--format=%H %T %P").decode().split()
    if revision != [stage["head"], stage["tree"], stage["base"]]:
        _hold("candidate revision differs")
    if _git(repo, "status", "--porcelain", "--untracked-files=all"):
        _hold("candidate checkout is not clean")


def export_source(repo: Path, source: Path, stage: dict) -> dict:
    """Copy regular files only, checking the bytes against the committed blobs."""
    repo, source = Path(repo), Path(source)
    paths = _stage(stage)
    if repo != repo.resolve() or not (repo / ".git").exists():
        _hold("repository unavailable")
    if source != source.resolve() or os.path.lexists(source) or repo in source.parents:
        _hold("destination already exists or overlaps source")
    _clean(repo, stage)
    candidate = _tree(repo, stage["head"])
    base = _tree(repo, stage["base"])
    for name in ("package.json", "package-lock.json"):
        if name not in candidate or candidate[name] != base.get(name):
            _hold("package metadata differs from trusted base")
    changed = sorted(k for k in candidate.keys() | base.keys()
                     if candidate.get(k) != base.get(k))
    if changed != paths or not set(paths) <= candidate.keys():
        _hold("declared paths differ from exact change")
    manifest = json.loads(_git(repo, "cat-file", "blob", candidate["package.json"][1]))
    if manifest.get("scripts", {}).get("test") != _TEST:
        _hold("fixed test command")
    source.mkdir(mode=0o700)
    outputs = {}
    for name, (mode, oid) in candidate.items():
        path = repo / name
        if path.resolve() != path or not stat.S_ISREG(path.lstat().st_mode):
            _hold("non-regular working file")
        data = path.read_bytes()
        # Check Git blob identity without launching a child process per file.
        blob = hashlib.sha1(f"blob {len(data)}\0".encode(), usedforsecurity=False)
        blob.update(data)
        if blob.hexdigest() != oid:
            _hold("working source differs from tracked object")
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
        target.chmod(0o700 if mode == "100755" else 0o600)
        if name in paths:
            outputs[name] = hashlib.sha256(data).hexdigest()
    _clean(repo, stage)
    return outputs

def policy_objects(repo, stage):
    """Read both policy objects from the authenticated base, never the working tree."""
    _stage(stage)
    _clean(repo, stage)

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            _hold("duplicate policy field")
        return result

    values = []
    for name in ("integration-policy.json", "capacity-policy.json"):
        path = "tools/delivery/" + name
        at_base = _git(repo, "ls-tree", stage["base"], "--", path)
        if (not at_base.startswith(b"100644 blob ") or
                at_base != _git(repo, "ls-tree", stage["head"], "--", path)):
            _hold("policy file changed or not regular")
        value = json.loads(_git(repo, "show", stage["base"] + ":" + path),
                           object_pairs_hook=unique)
        if not isinstance(value, dict) or not value:
            _hold("policy object required")
        values.append(value)
    return tuple(values)
