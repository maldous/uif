"""Seal an exact protected readback for fresh source review recovery."""
import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _compact(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _read_private(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC), "rb") as proof:
        info = os.fstat(proof.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or info.st_size > 65536):
            raise ValueError("fresh review observation is not private")
        return proof.read(65537)


def _publish(path, raw, *, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".review-observation-", delete=False) as temp:
        temporary = Path(temp.name)
        try:
            temp.write(raw)
            temp.flush()
            os.fsync(temp.fileno())
            if replace:
                os.replace(temporary, path)
            else:
                os.link(temporary, path, follow_symlinks=False)
        finally:
            temporary.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def current_observation(registry, issue_id, old_run, author_run, stage, route_raw):
    """Avoid rereading remote destinations while the exact observation is fresh."""
    key = _digest((issue_id + "\0" + old_run).encode())
    path = Path(registry) / ("review-binding-unqualified-fresh-" + key + ".observed")
    try:
        raw = _read_private(path)
    except FileNotFoundError:
        return None
    body = json.loads(raw)
    when = body.get("observed_at")
    if (type(when) is int and 0 <= int(time.time()) - when <= 300
            and isinstance(body.get("linear_sha256"), str) and re.fullmatch(r"[a-f0-9]{64}", body["linear_sha256"])
            and body == dict(version=1, phase="binding-unqualified-fresh-no-effect", issue_id=issue_id,
                             identifier=stage["identifier"], source_run_id=old_run, author_run_id=author_run,
                             stage_run_id=stage["run_id"], branch=stage["branch"], base=stage["base"],
                             head=stage["head"], tree=stage["tree"], route_sha256=_digest(route_raw),
                             linear_sha256=body["linear_sha256"], observed_at=when, no_effect=True)
            and _compact(body) == raw):
        return body
    return None


def seal_observation(registry, *, issue_id, identifier, old_run, author_run, stage,
                     route_raw, linear, refs, prs, now=None):
    """Record an affirmative readback inside the caller's source observation guard."""
    observed_at = int(time.time()) if now is None else now
    if (type(observed_at) is not int or observed_at <= 0 or refs != b"" or prs != []
            or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", issue_id)
            or not re.fullmatch(r"[A-Z][A-Z0-9]{0,31}-[1-9][0-9]*", identifier)
            or not all(re.fullmatch(r"run-[a-f0-9]+", run) for run in (old_run, author_run))
            or old_run == author_run or not all(re.fullmatch(r"[a-f0-9]{40}", stage[k])
                                                  for k in ("base", "head", "tree"))):
        raise ValueError("fresh review source readback is absent or malformed")
    binding = json.loads(route_raw)
    route, authority = binding["route"], binding["source_authority"]
    branch = stage["branch"]
    if (stage["issue_id"] != issue_id or stage["identifier"] != identifier
            or stage["run_id"] != author_run or binding["issue_id"] != issue_id
            or binding["identifier"] != identifier or binding["branch_name"] != branch
            or not re.fullmatch(r"feature/" + identifier.lower() + r"-[a-z0-9_-]+", branch)
            or stage["repository"] != route["clone_url"] or stage["route_key"] != route["key"]
            or linear != dict(id=issue_id, identifier=identifier, state="In Review", branch=branch,
                              project_id=route["project_id"], description_sha256=authority["description_sha256"],
                              links=linear.get("links"))
            or not isinstance(linear["links"], list)
            or not all(isinstance(link, str) for link in linear["links"])):
        raise ValueError("fresh review source or tracker authority differs")
    directory = Path(registry)
    info = directory.lstat()
    if (directory.resolve() != directory or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise ValueError("fresh review registry is not private")
    body = dict(version=1, phase="binding-unqualified-fresh-no-effect", issue_id=issue_id,
                identifier=identifier, source_run_id=old_run, author_run_id=author_run,
                stage_run_id=stage["run_id"], branch=branch, base=stage["base"], head=stage["head"],
                tree=stage["tree"], route_sha256=_digest(route_raw), linear_sha256=_digest(_compact(linear)),
                observed_at=observed_at, no_effect=True)
    key = _digest((issue_id + "\0" + old_run).encode())
    stem = directory / ("review-binding-unqualified-fresh-" + key)
    with os.fdopen(os.open(stem.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "rb") as lock:
        info = os.fstat(lock.fileno())
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid() or info.st_nlink != 1):
            raise ValueError("fresh review observation lock is not private")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _retain_observation(stem, body)


def _retain_observation(stem, body):
    path = stem.with_suffix(".observed")
    sealed = stem.with_suffix(".no-effect")
    has_reservation = os.path.lexists(stem.with_suffix(".json"))
    try:
        prior_raw = _read_private(sealed if os.path.lexists(sealed) else path)
    except FileNotFoundError:
        if has_reservation:
            raise ValueError("fresh review reservation is missing its observation") from None
        _publish(path, _compact(body))
        return body
    prior = json.loads(prior_raw)
    prior_at = prior.get("observed_at")
    if (type(prior_at) is not int or prior_at > body["observed_at"]
            or prior_raw != _compact({**body, "observed_at": prior_at})):
        raise ValueError("fresh review observation changed")
    if has_reservation or os.path.lexists(sealed) or body["observed_at"] - prior_at <= 300:
        return prior
    archived = stem.with_suffix(".observed-" + _digest(prior_raw))
    try:
        _publish(archived, prior_raw)
    except FileExistsError:
        if _read_private(archived) != prior_raw:
            raise ValueError("archived fresh review observation differs") from None
    _publish(path, _compact(body), replace=True)
    return body
